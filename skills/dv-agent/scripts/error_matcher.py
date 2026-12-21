"""Deterministic first-error extraction and evidence-ranked historical candidates."""
import json
import re

from environment_diff import TRIGGERS, project_file

NOISE = re.compile(r"0x[\da-f_]+|\b\d*'[hbd][\da-fxz_]+|\b\d+(?:\.\d+)?(?:[fpnum]?s)?\b", re.I)
FAILURE = re.compile(r"UVM_(?:FATAL|ERROR)\b(?!\s*:)|\b(?:fatal|error|timeout)\b|assert.*fail", re.I)
WEIGHTS = {"error_id": 30, "assertion_id": 30, "signature": 36, "module": 12,
           "hierarchy": 8, "signal": 10, "checkpoint": 10, "test": 5, "sequence": 6,
           "scenario": 10, "rtl": 3, "tb": 3, "spec": 3, "plusargs": 4,
           "runtime_artifact": 2, "simulator": 2, "fingerprints": 3, "filelist": 2}


def blind_observation(event, environment):
    """Imported rows can include a previous investigator's answer and ticket notes."""
    def fields(record, names):
        return {k: record[k] for k in names if isinstance(record.get(k), (str, int, float))}

    symptoms = fields(event, (*TRIGGERS, "module", "seed", "signature", "hierarchy",
                              "error_id", "assertion_id", "first_error", "first_error_line",
                              "log_path", "wave_path", "time", "triggered", "checker_executed",
                              "assertions_nonvacuous", "status"))
    versions = fields(environment, ("rtl", "tb", "spec", "built_rtl", "built_tb", "artifact",
                                    "runtime_artifact", "simulator", "filelist"))
    if isinstance(event.get("plusargs"), list):
        symptoms["plusargs"] = [arg for arg in event["plusargs"] if isinstance(arg, str)]
    versions["fingerprints"] = {k: v for k, v in environment.get("fingerprints", {}).items()
                                if isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)}
    return symptoms, versions


def normalize(text):
    return " ".join(NOISE.sub("#", str(text)).upper().split())[:320]


def extract(root, row):
    event = dict(row)
    line = event.get("first_error") or event.get("first_error_msg") or ""
    if isinstance(line, dict):
        event.setdefault("error_id", line.get("id"))
        event.setdefault("hierarchy", line.get("path"))
        event.setdefault("first_error_line", line.get("line"))
        line = line.get("msg", "")
    if not line and event.get("log_path"):
        for base in [".dv-agent/", ""]:
            path = project_file(root, base + event["log_path"])
            if path.is_file():
                with path.open(encoding="utf-8", errors="replace") as stream:
                    for number, text in enumerate(stream, 1):
                        if FAILURE.search(text):
                            event["first_error_line"] = number
                            line = text.strip()[:2048]
                            break
                break
    event["first_error"] = line
    if "UVM_" in line:
        match = re.search(r"\[([^\]]+)\](?:\s+([A-Z][A-Z0-9_]+)\b)?", line)
        if match:
            token = match[2] or match[1]
            if re.fullmatch("[A-Z][A-Z0-9_]+", token):
                event.setdefault("error_id", token)
    event.setdefault("hierarchy", event.get("signature_object"))
    event["signature"] = normalize(event.get("signature") or event.get("assertion_id")
                                   or event.get("error_id") or line or "UNKNOWN")
    for key in ("test", "module", "seed"):
        event[key] = str(event.get(key) if event.get(key) is not None else "")
    return event


def rank(db, event, env, limit, run_id=None, query=""):
    """Use indexed candidate keys and optional literal text, then rank per independent case."""
    params = {key: str(event.get(key) or "") for key in
              ("error_id", "assertion_id", "signature", "module", "test")}
    params.update(run_id=run_id or "", query=str(query).lower())
    rows = db.execute("""
        SELECT o.*, e.snapshot, c.status, c.root_cause
        FROM occurrences o JOIN environment_snapshots e USING(run_id)
        LEFT JOIN error_cases c USING(case_id)
        WHERE o.run_id<>:run_id AND (
          (:signature<>'' AND o.signature=:signature) OR
          (:error_id<>'' AND o.error_id=:error_id) OR
          (:assertion_id<>'' AND o.assertion_id=:assertion_id) OR
          (:module<>'' AND o.module=:module) OR (:test<>'' AND o.test=:test) OR
          (:query<>'' AND instr(lower(o.raw || coalesce(c.root_cause,'')),:query)>0))
        ORDER BY o.rowid DESC""", params)
    current = {**env, **event}
    best = {}
    for row in rows:
        past = {**json.loads(row["snapshot"]), **json.loads(row["raw"])}
        keys = [k for k in WEIGHTS if current.get(k) and past.get(k)]
        reasons = [k for k in keys if current[k] == past[k]]
        differences = [k for k in keys if current[k] != past[k]]
        if query and query.lower() in (row["raw"] + (row["root_cause"] or "")).lower():
            reasons.append("text")
        if not set(reasons).intersection({"error_id", "assertion_id", "signature", "text",
                                          "module", "test"}):
            continue
        score = sum(WEIGHTS.get(k, 25) for k in reasons)
        score -= sum(6 for k in differences if k in TRIGGERS)
        if row["status"] in ("confirmed", "verified"):
            reasons.append("confirmed_cause")
            score += 6
        elif row["status"] == "disputed":
            score -= 12
        key = row["case_id"] or row["group_id"]
        links = [dict(ticket) for ticket in db.execute(
            "SELECT * FROM issue_links WHERE case_id=?", (row["case_id"],))]
        if links:
            reasons.append("ticket")
            score += 2
        if any(link["fix_version"] for link in links):
            reasons.append("fix_version")
            score += 2
        if key in best and best[key]["score"] >= score:
            continue
        best[key] = {k: row[k] for k in ("case_id", "occurrence_id", "run_id", "signature",
                                         "module", "test", "seed", "status", "root_cause")}
        best[key].update(score=score, reasons=reasons, differences=differences,
                         ticket_ids=[t["ticket_id"] for t in links], links=links)
    result = sorted(best.values(), key=lambda item: -item["score"])[:limit]
    for item in result:
        item["recommendations"] = [dict(r) for r in db.execute(
            "SELECT * FROM recommendations WHERE case_id=? ORDER BY rowid DESC",
            (item["case_id"],))]
    return result
