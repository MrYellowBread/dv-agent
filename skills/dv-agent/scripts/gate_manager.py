"""G0–G11. A review can reopen work, never mark a failed check as successful."""
from __future__ import annotations

import json
import time

import audit
import memory_manager
from project_store import encode, require

VALIDITY = ("triggered", "checker_executed", "assertions_nonvacuous")
STAGES = {
    "G0": ("identity", "databases"),
    "G1": ("sources",),
    "G2": ("goal", "skill", "acceptance", "budget"),
    "G3": ("slot", "files", "tools"),
    "G4": ("compiled", "smoke_passed", "build_id", "runtime_build_id"),
    "G5": (*VALIDITY, "evidence"),
    "G6": ("first_error", "history_checked", "environment_checked", "evidence"),
    "G7": ("spec_ref", "root_cause", "rtl", "tb_excluded", "reproduced", "independent_review",
           "reviewer", "actor", "evidence", *VALIDITY),
    "G8": ("source", "evidence", "versions", "reviewer", "actor"),
    "G9": ("deduplicated", "complete", "confirmed", "bug_verified"),
    "G10": ("in_build", "original_scenario", "passed", "checks_valid", "evidence"),
    "G11": ("scope_complete", "resources_released", "checkpoint"),
}
FLAGS = {"identity", "databases", "sources", "slot", "files", "tools", "compiled", "smoke_passed",
         *VALIDITY, "history_checked", "environment_checked", "tb_excluded", "reproduced",
         "deduplicated", "complete", "confirmed", "bug_verified", "in_build", "original_scenario",
         "passed", "checks_valid", "scope_complete", "resources_released"}
FAILURE = dict(G0="BLOCKED", G1="BLOCKED", G2="REPLAN", G3="BLOCKED", G4="REPLAN",
               G5="REPLAN", G6="REVIEW", G7="REVIEW", G8="REVIEW", G9="REVIEW",
               G10="BLOCKED", G11="STOP")


def evidence(value):
    return isinstance(value, list) and bool(value) and all(isinstance(ref, str) and ref.strip() for ref in value)


def check(gate, data):
    require(gate in STAGES, "unknown gate")
    missing = []
    for key in STAGES[gate]:
        value = data.get(key)
        if key == "evidence":
            ok = evidence(value)
        elif key in FLAGS:
            ok = value is True
        else:
            ok = bool(value.strip()) if isinstance(value, str) else bool(value)
        if not ok:
            missing.append(key)
    if gate == "G4" and data.get("build_id") != data.get("runtime_build_id"):
        missing.append("running the compiled build")
    if gate in ("G7", "G8") and data.get("actor") == data.get("reviewer"):
        missing.append("distinct reviewer")
    if gate == "G7" and data.get("independent_review") != data.get("root_cause"):
        missing.append("agreement")
    return dict(gate=gate, missing=missing, verdict=FAILURE[gate] if missing else "PASS")


def record(c, gate, subject, data):
    result = check(gate, data)
    audit.event(c, "gate", subject, gate, result["verdict"], result)
    return result


def resolved(c, case_id, cause=None):
    row = c.stores["error"].execute(
        "SELECT * FROM error_cases WHERE case_id=?", (case_id,)).fetchone()
    if row is None or row["status"] != "confirmed" or (cause and row["root_cause"] != cause):
        return False
    hyp = c.db.execute("SELECT details FROM hypotheses WHERE case_id=? AND state='confirmed' "
                       "ORDER BY rowid DESC LIMIT 1", (case_id,)).fetchone()
    if not hyp:
        return False
    details = json.loads(hyp[0])
    return (details["root_cause"] == row["root_cause"]
            and memory_manager.ready(c, details["source_ids"])
            and details["source_versions"] == versions(c, details["source_ids"])
            and memory_manager.current(c, details.get("proof")))


def versions(c, ids):
    return {r["id"]: [r["version"], r["revision"]] for r in c.db.execute("SELECT * FROM document_sources")
            if not ids or r["id"] in ids}


def review_case(c, data):
    """Bind a confirmation to *two* completed attempts on the same occurrence."""
    row = c.stores["error"].execute("SELECT * FROM occurrences WHERE occurrence_id=?",
                                    (data["occurrence_id"],)).fetchone()
    require(row, "unknown occurrence")
    observations = []
    for key in ("task_id", "review_task_id"):
        task = c.db.execute("SELECT * FROM tasks WHERE id=? AND state='done'", (data.get(key),)).fetchone()
        require(task, "G7 requires completed " + key)
        spec, result = json.loads(task["spec"]), json.loads(task["result"])
        require(spec.get("group_id") == row["group_id"], "different failure group")
        require(bool(spec.get("independent")) == (key == "review_task_id"), "review must be independent")
        require(result.get("root_cause") and evidence(result.get("evidence")), "missing task analysis")
        require(memory_manager.current(c, result.get("proof"))
                and set(result["proof"]) == set(result["evidence"]), "unresolved or changed task evidence")
        require(result.get("source_versions") == versions(c, spec["source_ids"]), "source version changed")
        observations.append((spec, result))
    (spec, first), (_, second) = observations
    ids = spec["source_ids"]
    require(memory_manager.ready(c, ids), "missing or conflicting current specification")
    require(first["root_cause"] == data["root_cause"], "root cause changed since analysis")
    require(first["actor"].strip().casefold() != second["actor"].strip().casefold(), "reviewer cannot be author")
    data.update(actor=first["actor"], reviewer=second["actor"], independent_review=second["root_cause"],
                source_ids=ids, source_versions=versions(c, ids))
    checks = check("G7", data)
    require(not set(checks["missing"]).difference({"agreement"}), "G7 missing: " + str(checks["missing"]))
    sources = memory_manager._sources(c)
    source, _, section = data["spec_ref"].partition("#")
    require(source in sources and (not ids or source in ids)
            and sources[source]["ready"] and section in sources[source]["sections"], "G1 unknown section")
    refs = {data["spec_ref"], data["rtl"], *data["evidence"], *first["evidence"], *second["evidence"]}
    proof = memory_manager.proof(c, list(refs))
    require(refs == set(proof) and (":" in data["rtl"] or "#" in data["rtl"])
            and data["rtl"] in first["evidence"] + second["evidence"], "G7 unresolved RTL or evidence reference")
    data["proof"] = proof
    event = json.loads(row["raw"])
    data["first_error"] = event.get("first_error") or event.get("first_error_line") or event.get("error_id")
    require(not check("G6", data)["missing"], "G6 first error, history and environment checks required")
    db = c.stores["error"]
    env = json.loads(db.execute("SELECT snapshot FROM environment_snapshots WHERE run_id=?",
                                (row["run_id"],)).fetchone()[0])
    require(env.get("artifact") and env["artifact"] == env.get("runtime_artifact")
            and env.get("rtl") and env["rtl"] == env.get("built_rtl"), "G4 actual build unproven")
    for name, fingerprint in env.get("fingerprints", {}).items():
        if data["rtl"].split(":")[0].split("#")[0] == name:
            require(proof[data["rtl"]] == fingerprint, "G7 RTL differs from simulated source")
    history = db.execute("SELECT history FROM analysis_queue WHERE group_id=?", (row["group_id"],)).fetchone()
    for match in json.loads(history[0]):
        if "signature" not in match["reasons"]:
            continue
        for rec in match["recommendations"]:
            require(db.execute("SELECT 1 FROM change_checks WHERE recommendation_id=? AND run_id=?",
                               (rec["recommendation_id"], row["run_id"])).fetchone(),
                    "G6 compare historical recommendations first")
    require(data.get("run_id", row["run_id"]) == row["run_id"], "wrong run")
    data["run_id"] = row["run_id"]
    data["module"] = row["module"]


def remember_case(c, data):
    key = data["investigation_key"]
    c.db.execute("INSERT OR IGNORE INTO hypotheses VALUES(?,?,?,?,?,?,?)",
                 (key, data.get("module", ""), data["case_id"], data["status"], encode(data),
                  data.get("task_id"), time.time()))
    audit.event(c, "investigation", data["case_id"], "G7",
                "PASS" if data["status"] == "confirmed" else "REVIEW", data)


def review(c, data):
    """Record a human decision. Requeued work still goes through all evidence gates."""
    task_id = data.get("id", "")
    audit.decision(c, task_id, data)
    row = c.db.execute("SELECT state FROM tasks WHERE id=?", (task_id,)).fetchone()
    require(row and row[0] in ("blocked", "review"), "only blocked/review tasks can be requeued")
    c.db.execute("UPDATE tasks SET state='pending', reason=NULL WHERE id=?", (task_id,))
    return dict(id=task_id, state="pending", verdict="REPLAN", gate="G2")
