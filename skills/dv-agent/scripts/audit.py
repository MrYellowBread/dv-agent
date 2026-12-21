"""Project event log, session budget accounting and evidence-based progress."""
from __future__ import annotations

import json
import math
import time

from project_store import DEFAULTS, encode, require, uid
from resource_manager import checked_path

ACTIVE = ("running", "canceling", "uncertain")


def event(c, action, subject="", gate="", verdict="PASS", details=None, actor="controller"):
    key = uid()
    c.db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)",
                 (key, c.project()["session"], time.time(), actor, subject or c.id,
                  action, gate, verdict, encode(details or {})))
    return key


def decision(c, subject, data):
    require(data.get("confirmed") is True and data.get("actor") and data.get("reason"),
            "requires explicit confirmation, actor and reason")
    c.db.execute("INSERT INTO decisions VALUES(?,?,?,?,?)",
                 (uid(), subject, data["actor"], data["reason"], time.time()))


def amount(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0, "bad cost")
    return value


def set_budget(c, data):
    limits = c.limits()
    for k, v in data.items():
        require(k in DEFAULTS, "unknown limit: " + k)
        if k.endswith("_usd"):
            amount(v)
            require(k != "reserve_usd" or v > 0, "reserve_usd must be positive")
        else:
            require(type(v) is int and v >= (0 if k in ("retries", "runs", "simulations") else 1),
                    "invalid limit: " + k)
        limits[k] = v
    if "max_usd" in data and "warning_usd" not in data:
        limits["warning_usd"] = min(limits["warning_usd"], limits["max_usd"])
    require(limits["warning_usd"] <= limits["max_usd"], "warning above budget")
    c.db.execute("UPDATE projects SET limits=?", (encode(limits),))
    return budget(c)


def budget(c):
    p, limits = c.project(), c.limits()
    row = c.db.execute("""
        SELECT count(*) tasks, coalesce(sum(simulation),0) runs,
            coalesce(sum(actual),0) spent_usd,
            coalesce(sum(CASE WHEN actual IS NULL THEN reserved ELSE 0 END),0) reserved_usd,
            coalesce(sum(tokens),0) reported_tokens, coalesce(sum(estimated),0) estimates
        FROM resource_usage WHERE session=?""", (p["session"],)).fetchone()
    usage = dict(row)
    usage.update(seconds=int(time.time() - p["started"]), no_progress=p["stagnant"])
    active = c.db.execute("SELECT id,spec FROM tasks WHERE state IN (?,?,?)", ACTIVE).fetchall()
    usage["agents"] = len(active)
    usage["simulations"] = sum(json.loads(r["spec"])["simulation"] for r in active)
    total = usage["spent_usd"] + usage["reserved_usd"]
    reason = p["stopped"] or next((k for k in ("seconds", "tasks", "no_progress")
                                   if usage[k] >= limits[k]), "")
    if total >= limits["max_usd"]:
        reason = reason or "max_usd"
    return dict(session=p["session"], limits=limits, usage=usage, stop=reason,
                warning=total >= limits["warning_usd"], available_usd=limits["max_usd"] - total)


def checkpoint(c, reason):
    key = uid()
    tasks = [dict(r) for r in c.db.execute("SELECT id,state,lease,job,reason FROM tasks WHERE state!='done'")]
    c.db.execute("INSERT INTO checkpoints VALUES(?,?,?,?,?)", (
        key, c.project()["session"], time.time(), reason, encode(dict(tasks=tasks, budget=budget(c)))))
    return key


def tally(db, table, field="status"):
    return dict(db.execute(f"SELECT {field},count(*) FROM {table} GROUP BY {field}"))


def summary(c):
    p = c.project()
    errors, issues = c.stores["error"], c.stores["issue"]
    tasks = []
    for r in c.db.execute("SELECT * FROM tasks WHERE state!='done' ORDER BY priority,created"):
        spec = json.loads(r["spec"])
        tasks.append(dict(id=r["id"], skill=spec["skill"], state=r["state"], reason=r["reason"],
                          priority=r["priority"], deps=spec["deps"], job=r["job"], lease=r["lease"]))
    last = c.db.execute("SELECT id,created,reason FROM checkpoints ORDER BY rowid DESC LIMIT 1").fetchone()
    static = []
    for row in c.db.execute("SELECT id,spec,result FROM tasks WHERE state='done' ORDER BY rowid DESC"):
        spec, result = json.loads(row["spec"]), json.loads(row["result"])
        if spec.get("static_only") or result.get("hypothesis"):
            static.append(dict(id=row["id"], module=spec["module"], summary=result["summary"],
                               hypothesis=result.get("hypothesis"), evidence=result["evidence"],
                               unverified=result.get("unverified", "no simulation proof for this finding")))
    return dict(project=c.id, directory=str(c.directory), goal=p["goal"], mode=p["mode"],
                budget=budget(c), tasks=tally(c.db, "tasks", "state"), remaining=tasks,
                static_findings=static,
                verification=tally(c.db, "verification_items", "state"),
                hypotheses=tally(c.db, "hypotheses", "state"), memory=tally(c.db, "memories", "state"),
                regression=dict(runs=errors.execute("SELECT count(*) FROM runs").fetchone()[0],
                                failures=errors.execute("SELECT count(*) FROM occurrences").fetchone()[0],
                                groups=tally(errors, "analysis_queue"), priorities=tally(errors, "analysis_queue", "priority"),
                                causes=tally(errors, "error_cases")),
                issues=tally(issues, "tickets"), drafts=tally(issues, "ticket_drafts", "state"),
                checkpoint=dict(last) if last else None,
                undelivered={k: db.execute("SELECT count(*) FROM outbox WHERE delivered IS NULL").fetchone()[0]
                             for k, db in c.stores.items()})


def save_summary(c, data):
    result = summary(c)
    if data.get("save") is True:
        name = ".dv-agent/reports/summary-" + uid() + ".json"
        path = checked_path(c.root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
        result["report"] = name
    return result


def trace(c, data):
    subject = data.get("id", "")
    limit = min(1000, max(1, int(data.get("limit", 100))))
    events = []
    for row in c.db.execute("""SELECT * FROM events WHERE (?='' OR subject=? OR id=? OR session=?
                               OR instr(details,?)>0) ORDER BY rowid DESC LIMIT ?""",
                            (subject, subject, subject, subject, encode(subject), limit)):
        item = dict(row)
        item["details"] = json.loads(item["details"])
        events.append(item)
    results = {"events": events, "decisions": [dict(r) for r in c.db.execute(
        "SELECT * FROM decisions WHERE (?='' OR subject=?) ORDER BY rowid DESC LIMIT ?",
        (subject, subject, limit))]}
    if subject:
        for table in ("tasks", "hypotheses", "verification_items", "checkpoints"):
            row = c.db.execute(f"SELECT * FROM {table} WHERE id=?", (subject,)).fetchone()
            if row:
                results[table] = dict(row)
        results["attempts"] = [dict(r) for r in c.db.execute(
            "SELECT * FROM resource_usage WHERE task_id=? OR lease=?", (subject, subject))]
    return results
