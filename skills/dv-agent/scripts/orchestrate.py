#!/usr/bin/env python3
"""Host-facing command adapter. All durable changes are local to the selected project."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

import audit
import error_store
import gate_manager as gates
import issue_store
import memory_manager
import scheduler
from project_store import Controller, encode, enqueue, replay, require


COMMANDS = {
    "project": "init configure plan status resume stop finish check backup restore replay",
    "task": "add next report cancel",
    "memory": "source sources search propose verify invalidate history share import",
    "issue": "import search draft submit sync review share history link",
    "error": "snapshot ingest search compare investigate retest link queue retry trace split review",
    "gate": "check review",
    "budget": "status set",
    "report": "summary trace",
}
SERVICES = dict(issue=issue_store, error=error_store)
GATES = dict(project="G0", task="G2", memory="G8", issue="G9", error="G6", budget="G3", report="G11")
IDS = ("id", "case_id", "task_id", "review_task_id", "run_id", "occurrence_id", "draft_id",
       "ticket_id", "external_id", "request_id", "group_id", "lease", "testpoint", "backup_id")


def _params(c, data):
    limits = c.limits()
    return dict(data, _root=str(c.root), _project_id=c.id,
                _limits=dict(limits, infra_retries=limits["retries"]))


def _audit(c, group, action, data, result):
    ids = {k: source[k] for source in (data, result) for k in IDS if k in source}
    details = dict(ids, input_hash=hashlib.sha256(encode(data).encode()).hexdigest())
    for key in ("reason", "status", "state", "evidence", "decision", "versions", "confirmed", "checkpoint"):
        if key in result or key in data:
            details[key] = result.get(key, data.get(key))
    subject = next(iter(ids.values()), c.id)
    audit.event(c, group + "." + action, subject, result.get("gate", GATES.get(group, "")),
                result.get("verdict", "PASS"), details, data.get("actor", "controller"))


def _drain(c):
    def deliver(target, action, payload):
        if target == "project":
            if action == "hypothesis":
                gates.remember_case(c, payload)
            elif action == "audit":
                audit.event(c, **payload)
            else:
                raise ValueError("unknown project event")
        else:
            require(action == "link", "only idempotent links may be replayed")
            SERVICES[target].handle(c.stores[target], action, _params(c, payload))
    return replay(c.stores, deliver)


def _tickets(c, lookups):
    hits = {}
    for row in lookups:
        candidates = {}
        queries = [dict(ticket_id=key) for key in row["ticket_ids"]]
        terms = " ".join(x for x in (row["signature"], row["module"]) if x)
        if terms:
            queries.append(dict(query=terms))
        for query in queries:
            found = issue_store.handle(c.stores["issue"], "search", _params(c, query))
            for item in found["tickets"]:
                candidates.setdefault(item["ticket_id"], item)
        hits[row["group_id"] or "query"] = list(candidates.values())[:c.limits()["matches"]]
    return hits


def _project(c, action, data):
    if action == "init":
        scheduler.session(c, "configure", data)
        return dict(project=c.id, directory=str(c.directory), mode=c.project()["mode"],
                    document_sources=memory_manager.handle(c, "sources", {})["sources"], budget=audit.budget(c))
    if action == "status":
        return audit.summary(c)
    if action == "backup":
        return c.backup(data.get("kind"))
    if action == "restore":
        return dict(restored=data["kind"], backup_id=data["backup_id"])
    if action == "check":
        result = c.integrity()
        return dict(checks=result, verdict="PASS" if all(v == ["ok"] for v in result.values()) else "STOP")
    if action == "replay":
        return {}
    return scheduler.session(c, action, data)


def _local(c, group, action, data):
    if group == "project":
        return _project(c, action, data)
    if group == "memory":
        result = memory_manager.handle(c, action, data)
        if action == "source":
            result.update(gate="G1", verdict="PASS" if result["ready"] else "BLOCKED")
        if result.get("state") == "disputed":
            result["verdict"] = "REVIEW"
        return result
    if group == "task":
        if action == "cancel":
            return scheduler.cancel(c, data["id"])
        if action == "next":
            return scheduler.dispatch(c, data)
        if action == "report":
            return scheduler.report(c, data)
        return scheduler.add(c, data)
    if group == "report":
        return audit.save_summary(c, data) if action == "summary" else audit.trace(c, data)
    if group == "gate":
        if action == "review":
            return gates.review(c, data)
        if data["gate"] == "G1":
            data["sources"] = memory_manager.ready(c, data.get("source_ids", []))
        return gates.check(data["gate"], data)
    if group == "budget":
        return audit.set_budget(c, data) if action == "set" else audit.budget(c)
    raise ValueError("unknown command")


def _business(c, group, action, data):
    db = c.stores[group]
    params = _params(c, data)
    if group == "issue":
        c.prepare_issue(action, data)
    if group == "error" and action == "retest" and str(data.get("result", "")).upper() == "PASS":
        refs = data.get("evidence", [])
        require(gates.evidence(refs), "G10 requires evidence")
        params["proof"] = memory_manager.proof(c, refs)
        require(set(params["proof"]) == set(refs), "G10 unresolved retest evidence")
        require(not db.execute("SELECT 1 FROM occurrences WHERE run_id=? AND test=? AND seed=?",
                               (data["run_id"], data.get("test"), str(data.get("seed")))).fetchone(),
                "G10 observed failure contradicts PASS")
    if group == "error" and action == "investigate" and data.get("confirmed") is True:
        gates.review_case(c, params)
    if group == "issue" and action == "submit":
        draft = issue_store.handle(db, "search", _params(c, {"draft_id": data["draft_id"]}))
        payload = draft["payload"]
        params["_bug_verified"] = bool(gates.resolved(c, draft["case_id"], payload.get("root_cause")))
        if params["_bug_verified"]:
            refs = [payload.get("rtl"), payload.get("spec"), *payload.get("evidence", [])]
            known = c.db.execute("SELECT details FROM hypotheses WHERE case_id=? AND state='confirmed' "
                                 "ORDER BY rowid DESC LIMIT 1", (draft["case_id"],)).fetchone()
            params["_bug_verified"] = all(ref and ref in json.loads(known[0])["proof"] for ref in refs)
    if group == "issue" and action == "sync" and data.get("retest") and data.get("ticket_id"):
        linked = db.execute("SELECT target FROM ticket_links WHERE ticket_id=? AND kind='case'",
                            (data["ticket_id"],))
        fix = data.get("fix_version") or issue_store._ticket(db, data["ticket_id"])["fix_version"]
        for link in linked:
            retest = c.stores["error"].execute("""
                SELECT t.verified,t.report,r.target,s.snapshot FROM retests t
                JOIN recommendations r USING(recommendation_id)
                JOIN environment_snapshots s ON t.run_id=s.run_id
                WHERE t.case_id=? ORDER BY t.rowid DESC LIMIT 1""", (link[0],)).fetchone()
            if (not retest or not retest["verified"] or not fix
                    or fix != json.loads(retest["snapshot"]).get("built_" + retest["target"])
                    or not memory_manager.current(c, json.loads(retest["report"])["input"].get("proof"))):
                params["retest"] = {}
                break
    result = SERVICES[group].handle(db, action, params)
    if group == "issue":
        c.protect_issue(action, data, result)
    if group == "error" and action == "investigate" and result.get("case_id") and not result.get("duplicate"):
        payload = {k: v for k, v in params.items() if not k.startswith("_")}
        payload.update(case_id=result["case_id"], status=result["status"])
        payload["investigation_key"] = hashlib.sha256(encode(payload).encode()).hexdigest()
        enqueue(db, "project", "hypothesis", payload)
    for message in result.pop("_events", []):
        enqueue(db, **message)
    if action == "link" and data.get("case_id"):
        other = "issue" if group == "error" else "error"
        enqueue(db, other, "link", dict(case_id=data["case_id"], ticket_id=data["ticket_id"]))
    if "lookups" in result:
        lookups = result.pop("lookups")
        result["related_tickets"] = _tickets(c, lookups)
        if action in ("ingest", "split"):
            result["change_checks"] = _prior_advice(db, lookups, params)
    ids = {k: obj[k] for obj in (data, result) for k in IDS if k in obj}
    if action not in ("search", "trace", "queue", "history"):
        details = dict(ids, input_hash=hashlib.sha256(encode(data).encode()).hexdigest())
        for k in ("actor", "confirmed", "reason", "request", "state", "decision", "evidence", "status"):
            if k in result or k in data:
                details[k] = result.get(k, data.get(k))
        enqueue(db, "project", "audit", dict(action=group + "." + action, subject=next(iter(ids.values()), c.id),
                gate=result.get("gate", GATES[group]), verdict=result.get("verdict", "PASS"), details=details,
                actor=data.get("actor", "controller")))
    return result, params


def _prior_advice(db, lookups, params):
    """Compare the actual representative event against each prior matching recommendation."""
    checks = {}
    for lookup in lookups:
        group = lookup["group_id"]
        saved = db.execute("SELECT occurrence_id,history FROM analysis_queue WHERE group_id=?", (group,)).fetchone()
        for match in json.loads(saved["history"]):
            if not set(match["reasons"]).intersection(("signature", "error_id", "assertion_id")):
                continue
            for recommendation in match["recommendations"]:
                rid = recommendation["recommendation_id"]
                observed = error_store.compare(db, dict(case_id=match["case_id"], recommendation_id=rid,
                                                        occurrence_id=saved["occurrence_id"],
                                                        _limits=params["_limits"]))
                checks.setdefault(group, []).append(dict(recommendation_id=rid, stage=observed["stage"],
                                                         decision=observed["decision"]))
    return checks


def run(root, group, action, data=None):
    """One serialized operation. Accepted commands use the same JSON shape as the CLI."""
    if data is None:
        data = {}
    require(isinstance(data, dict) and not any(k.startswith("_") for k in data), "expected public JSON fields")
    require(group in COMMANDS and action in COMMANDS[group].split(), "unknown command")
    encode(data)  # reject non-finite or non-JSON values before any mutation
    c = Controller(root)
    with c.open(init=data if (group, action) == ("project", "init") else None,
                restore=data if (group, action) == ("project", "restore") else None):
        prior = _drain(c)
        try:
            if group in SERVICES:
                with c.stores[group]:
                    result, data = _business(c, group, action, data)
            else:
                with c.db:
                    result = _local(c, group, action, dict(data))
                    if action not in ("status", "summary", "trace", "history", "sources", "search"):
                        _audit(c, group, action, data, result)
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
            with c.db:
                audit.event(c, group + "." + action, data.get("id") if isinstance(data.get("id"), str) else "",
                            GATES.get(group, ""), "BLOCKED", dict(error=str(exc)))
            raise
        delivery = _drain(c)
        delivery["delivered"] += prior["delivered"]
        if delivery["pending"] or action == "replay":
            result["outbox"] = delivery
        if ((group, action) in (("task", "report"), ("error", "investigate"), ("error", "retest"))
                and os.environ.get("DV_AGENT_EVAL_DISABLED") != "1"):
            # Observe committed events only. An absent or busy ledger must never undo V4 work.
            try:
                tdd = str(Path(__file__).resolve().parents[1] / "tdd")
                if tdd not in sys.path:
                    sys.path.insert(0, tdd)
                from framework.feedback import observe
                observe(c, group + "." + action, data, result)
            except Exception as exc:
                print("Evaluation observation skipped:", type(exc).__name__, file=sys.stderr)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="\n".join(f"{k}  {v}" for k, v in COMMANDS.items()))
    parser.add_argument("--root", default=".", help="DV project root")
    parser.add_argument("group", choices=COMMANDS)
    parser.add_argument("action")
    parser.add_argument("--data", default="{}", help="JSON object, @UTF-8-file or - for stdin")
    args = parser.parse_args(argv)
    try:
        raw = args.data
        if raw.startswith("@"):
            raw = Path(raw[1:]).read_text(encoding="utf-8-sig")
        elif raw == "-":
            raw = sys.stdin.read()
        result = run(args.root, args.group, args.action, json.loads(raw))
        print(encode(dict(ok=True, result=result)))
        return 0
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, AttributeError) as exc:
        print(encode(dict(ok=False, error=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
