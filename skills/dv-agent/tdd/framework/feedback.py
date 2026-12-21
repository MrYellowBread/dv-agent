"""Best-effort V4 observations and explicit project feedback review."""
import json
from pathlib import Path
import sys
import time

from .evaluation_store import check, digest, encode, open_store

SCRIPTS = str(Path(__file__).resolve().parents[2] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import error_store
import memory_manager
from project_store import Controller


def _read(row):
    check(row, "unknown feedback")
    return dict(dict(row), details=json.loads(row["details"]))


def _record(db, project, source, category, key, details):
    uid = digest([project, source, category, key])
    state = "observed" if category == "actual" else "candidate"
    db.execute("INSERT OR IGNORE INTO feedback VALUES(?,?,?,?,?)",
               (uid, source, category, state, encode(dict(details, project=project, created=time.time()))))
    return _read(db.execute("SELECT * FROM feedback WHERE id=?", (uid,)).fetchone())


def _task(c, data, result):
    row = c.db.execute("""
        SELECT spec,resource_usage.started,finished FROM tasks
        JOIN resource_usage ON tasks.id=resource_usage.task_id
        WHERE resource_usage.lease=?""", (data["lease"],)).fetchone()
    spec = json.loads(row["spec"])
    # V4 may charge a reservation or backfill tokens with zero. Neither is reported usage.
    return dict(task_id=result["id"], agent=spec["skill"], module=spec["module"],
                state=result["state"], verdict=result["verdict"], outcome=data.get("outcome"),
                elapsed_seconds=row["finished"] - row["started"], tokens=data.get("tokens"),
                cost_usd=data.get("cost_usd"), run_id=data.get("run_id"))


def _retest(c, data, result):
    # V4 selects the most recent recommendation for the case if the caller omitted its ID.
    errors = c.stores["error"]
    rec = errors.execute("""
        SELECT r.*,o.module FROM recommendations r JOIN occurrences o USING(occurrence_id)
        WHERE r.case_id=? AND (? IS NULL OR r.recommendation_id=?)
        ORDER BY r.rowid DESC LIMIT 1""",
        (data["case_id"], data.get("recommendation_id"), data.get("recommendation_id"))).fetchone()
    rid = rec["recommendation_id"]
    key = error_store.uid("CHK", data["run_id"], rid, error_store.report(data))
    actual = dict(case_id=data["case_id"], run_id=data["run_id"], recommendation_id=rid,
                  result=data["result"].upper(), stage=result["stage"], verified=result["verified"],
                  retest_id=key, decision=result["decision"], same_replay=result["same_replay"],
                  target_evidence=result["target_evidence"])
    candidate = None
    if (actual["result"] == "FAIL" and actual["same_replay"] and actual["stage"] == "triggered"
            and actual["decision"] == "reanalyze"
            and (rec["expected"] or actual["target_evidence"] == "changed")):
        rows = errors.execute("SELECT investigation_id,report FROM investigations "
                              "WHERE occurrence_id=? AND case_id=?", (rec["occurrence_id"], rec["case_id"]))
        original = next(json.loads(row["report"]) for row in rows
                        if error_store.uid("REC", row["investigation_id"]) == rid)
        refs = data.get("evidence", [])
        candidate = dict(actual, actor=original.get("actor") or "controller", kind="regression",
                         module=rec["module"] or "*", retest_actor=data.get("actor"),
                         summary=f"Retest {data['run_id']} still failed after suggestion {rid}: {rec['suggestion']}",
                         evidence=refs, proof=memory_manager.proof(c, refs))
    return key, actual, candidate


def observe(c, source, data, result):
    """Append project facts independently of benchmark scores or reviewer decisions."""
    if data.get("blind") or data.get("benchmark") or data.get("source") in ("blind", "benchmark"):
        return
    category, candidate = None, None
    if source == "task.report":
        if result["state"] in ("running", "pending"):
            return
        key, actual = data["lease"], _task(c, data, result)
    elif source == "error.investigate":
        if not result.get("case_id"):
            return
        actual = dict(case_id=result["case_id"], status=result["status"],
                      recommendation_id=result.get("recommendation_id"),
                      occurrence_id=data["occurrence_id"], task_id=data.get("task_id"),
                      review_task_id=data.get("review_task_id"))
        key = [actual, data["root_cause"]]
        if result["status"] == "confirmed":
            category = "confirmed_finding"
            candidate = dict(actual, actor=data["actor"], reviewer=data["reviewer"],
                             module=data["module"], summary=data["root_cause"], kind="root_cause",
                             evidence=sorted(data["proof"]), proof=data["proof"])
    elif source == "error.retest":
        category = "ineffective_suggestion"
        key, actual, candidate = _retest(c, data, result)
    else:
        return
    with open_store(c.root, timeout=0) as db:
        _record(db, c.id, source, "actual", key, actual)
        if candidate:
            _record(db, c.id, source, category, key, candidate)


def _text(value):
    check(isinstance(value, str) and value.strip(), "nonempty text required")
    return value.strip()


def _proof(c, refs):
    check(isinstance(refs, list) and refs, "project evidence required")
    for ref in refs:
        name = _text(ref).replace("\\", "/").casefold()
        check(not set(name.split("/")).intersection({"blind", "benchmark", "evaluation"}),
              "evaluation material cannot be project evidence")
    proof = memory_manager.proof(c, refs)
    check(set(proof) == set(refs), "unresolved evidence")
    return proof


def _propose(c, db, data):
    check(data.keys() <= {"category", "summary", "actor", "module", "kind", "evidence"},
          "only explicit user feedback fields allowed")
    category = data.get("category")
    check(category in ("success", "negative", "correction", "miss", "false_positive"),
          "unknown feedback category")
    proof = _proof(c, data.get("evidence"))
    details = dict(summary=_text(data.get("summary")), actor=_text(data.get("actor")),
                   module=_text(data.get("module", "*")), kind=_text(data.get("kind", "fact")),
                   evidence=sorted(proof), proof=proof)
    return _record(db, c.id, "user", category, details, details)


def _review(c, db, data):
    check(data.keys() <= {"id", "actor", "reason", "decision", "evidence"}, "unknown review field")
    item = _read(db.execute("SELECT * FROM feedback WHERE id=?", (_text(data.get("id")),)).fetchone())
    details = item["details"]
    check(details.get("project") == c.id, "only real project feedback can enter project memory")
    review = dict(actor=_text(data.get("actor")), reason=_text(data.get("reason")),
                  decision=data.get("decision"), evidence=data.get("evidence", []))
    check(review["decision"] in ("verify", "reject"), "verify or reject required")
    if details.get("review") == review:
        return item
    check(item["state"] == "candidate", "review requires a pending candidate")
    authors = [details["actor"], details.get("retest_actor")]
    check(all(review["actor"].casefold() != _text(a).casefold() for a in authors if a),
          "independent reviewer required")
    state = "rejected"
    if review["decision"] == "verify":
        check(_proof(c, details["evidence"]) == details["proof"], "original evidence changed")
        _proof(c, review["evidence"])
        proposal = dict(actor=details["actor"], source="feedback:" + item["id"],
                        summary=details["summary"], evidence=details["evidence"], kind=details["kind"],
                        task_id=details.get("task_id") or "", module=details.get("module", "*"))
        # The V4 transaction commits first. Its stable proposal signature makes a retry safe.
        with c.db:
            memory = memory_manager.handle(c, "propose", proposal)
            if memory["state"] != "verified":
                memory_manager.handle(c, "verify", dict(review, id=memory["id"]))
            details["memory_id"] = memory["id"]
        state = "verified"
    details.update(review=review, reviewed=time.time())
    db.execute("UPDATE feedback SET state=?,details=? WHERE id=?", (state, encode(details), item["id"]))
    return dict(item, state=state)


def action(root, action, data):
    check(isinstance(data, dict), "JSON object required")
    if action == "list":
        with open_store(root) as db:
            return dict(feedback=[_read(r) for r in db.execute("SELECT * FROM feedback ORDER BY rowid")])
    check(action in ("propose", "review"), "unknown feedback action")
    with Controller(root).open() as c, open_store(root) as db:
        return _propose(c, db, data) if action == "propose" else _review(c, db, data)
