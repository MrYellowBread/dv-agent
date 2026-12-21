"""Regression memory. The caller owns transactions and supplies one project database."""
import csv
import hashlib
import json
from pathlib import Path

import environment_diff as versions
import error_matcher as matcher

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
 run_id TEXT PRIMARY KEY, source TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS environment_snapshots(
 run_id TEXT PRIMARY KEY REFERENCES runs, snapshot TEXT NOT NULL, supplied TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS import_progress(
 run_id TEXT REFERENCES runs, origin TEXT, cursor INTEGER, digest TEXT, PRIMARY KEY(run_id,origin));
CREATE TABLE IF NOT EXISTS error_signatures(signature TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS error_cases(
 case_id TEXT PRIMARY KEY, root_cause TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS occurrences(
 occurrence_id TEXT PRIMARY KEY, run_id TEXT REFERENCES runs, group_id TEXT NOT NULL,
 signature TEXT REFERENCES error_signatures, module TEXT, test TEXT, seed TEXT,
 error_id TEXT, assertion_id TEXT, raw TEXT, origin TEXT, source_row INTEGER,
 case_id TEXT REFERENCES error_cases);
CREATE INDEX IF NOT EXISTS occ_signature ON occurrences(signature,module);
CREATE INDEX IF NOT EXISTS occ_module ON occurrences(module);
CREATE INDEX IF NOT EXISTS occ_id ON occurrences(error_id);
CREATE INDEX IF NOT EXISTS occ_assertion ON occurrences(assertion_id);
CREATE INDEX IF NOT EXISTS occ_test ON occurrences(test);
CREATE INDEX IF NOT EXISTS occ_group ON occurrences(group_id);
CREATE INDEX IF NOT EXISTS occ_case ON occurrences(case_id);
CREATE TABLE IF NOT EXISTS analysis_queue(
 group_id TEXT PRIMARY KEY, run_id TEXT REFERENCES runs, occurrence_id TEXT REFERENCES occurrences,
 priority TEXT, status TEXT DEFAULT 'pending', high_risk INTEGER, history TEXT,
 attempts INTEGER DEFAULT 0, rounds INTEGER DEFAULT 0, reason TEXT);
CREATE INDEX IF NOT EXISTS queue_order ON analysis_queue(status,priority);
CREATE TABLE IF NOT EXISTS analysis_reviews(
 group_id TEXT REFERENCES analysis_queue, actor TEXT NOT NULL, reason TEXT NOT NULL,
 prior_state TEXT, prior_case TEXT REFERENCES error_cases, attempts INTEGER, rounds INTEGER,
 created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS review_group ON analysis_reviews(group_id);
CREATE TABLE IF NOT EXISTS investigations(
 investigation_id TEXT PRIMARY KEY, occurrence_id TEXT REFERENCES occurrences,
 case_id TEXT REFERENCES error_cases, status TEXT, report TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS recommendations(
 recommendation_id TEXT PRIMARY KEY, case_id TEXT REFERENCES error_cases,
 occurrence_id TEXT REFERENCES occurrences, suggestion TEXT, target TEXT, expected TEXT,
 conditions TEXT, stage TEXT);
CREATE TABLE IF NOT EXISTS change_checks(
 check_id TEXT PRIMARY KEY, recommendation_id TEXT REFERENCES recommendations,
 run_id TEXT REFERENCES runs, details TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS retests(
 retest_id TEXT PRIMARY KEY, case_id TEXT REFERENCES error_cases, run_id TEXT REFERENCES runs,
 recommendation_id TEXT REFERENCES recommendations, result TEXT, verified INTEGER, report TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS issue_links(
 case_id TEXT REFERENCES error_cases, ticket_id TEXT, status TEXT, fix_version TEXT,
 PRIMARY KEY(case_id,ticket_id));
"""


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def uid(prefix, *items):
    return prefix + "-" + hashlib.sha256(encode(items).encode()).hexdigest()[:24]


def required(data, name):
    value = data.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} required")
    return value


def get(db, table, key, value):
    # Only internal literals are used for table and column names.
    row = db.execute(f"SELECT * FROM {table} WHERE {key}=?", (value,)).fetchone()
    if row is None:
        raise ValueError(f"unknown {key}: {value}")
    return dict(row)


def snapshot(db, data):
    run = required(data, "run_id")
    supplied = data.get("environment", {})
    record = db.execute("SELECT * FROM runs JOIN environment_snapshots USING(run_id) "
                        "WHERE run_id=?", (run,)).fetchone()
    if record:
        if ("environment" in data and encode(supplied) != record["supplied"]) or (
                "source" in data and data["source"] != record["source"]):
            raise ValueError("run snapshot immutable, choose a new run_id")
        return json.loads(record["snapshot"])
    source = data.get("source", "regression")
    if source not in ("regression", "debug"):
        raise ValueError("invalid source")
    env = versions.capture(data["_root"], supplied)
    db.execute("INSERT INTO runs(run_id,source) VALUES(?,?)", (run, source))
    db.execute("INSERT INTO environment_snapshots VALUES(?,?,?)", (run, encode(env), encode(supplied)))
    return env


def observation(db, occurrence_id):
    row = get(db, "occurrences", "occurrence_id", occurrence_id)
    env = get(db, "environment_snapshots", "run_id", row["run_id"])
    return row, json.loads(row["raw"]), json.loads(env["snapshot"])


def priority(event, matches):
    if event.get("high_risk") is True or any(
            m["status"] == "verified" and "signature" in m["reasons"] for m in matches):
        return "P0"
    if event["signature"] == "UNKNOWN":
        return "P4"
    related = [m for m in matches if "signature" in m["reasons"]
               and (not event["module"] or "module" in m["reasons"])]
    if not related:
        return "P1"
    return "P2" if related[0]["differences"] else "P3"


def lookup(group, event, matches):
    return {"group_id": group, "signature": event["signature"], "module": event["module"],
            "ticket_ids": sorted({key for m in matches for key in m["ticket_ids"]})}


def rows(data):
    if data.get("csv"):
        path = versions.project_file(data["_root"], data["csv"])
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if "test" not in (reader.fieldnames or ()):
                raise ValueError("CSV requires test")
            yield from reader
    else:
        if not isinstance(data.get("events"), list):
            raise ValueError("events list or csv required")
        yield from data["events"]


def ingest(db, data):
    env = snapshot(db, data)
    run = data["run_id"]
    batch = int(data.get("batch_size", 1000))
    if not 1 <= batch <= 1000:
        raise ValueError("batch_size must be 1..1000")
    origin = data.get("csv") or data.get("origin") or "events"
    progress = db.execute("SELECT * FROM import_progress WHERE run_id=? AND origin=?",
                          (run, origin)).fetchone()
    offset = progress["cursor"] if progress else 0
    sha = hashlib.sha256()
    cursor = inserted = 0
    done, first = True, None
    lookups = {}
    for index, raw in enumerate(rows(data), 1):
        if index > offset + batch:
            done = False
            break
        cursor = index
        sha.update((encode(raw) + "\n").encode())
        if index <= offset:
            if index == offset and sha.hexdigest() != progress["digest"]:
                raise ValueError("input prefix changed, use a new origin or run_id")
            continue
        if not isinstance(raw, dict):
            raise ValueError("event must be an object")
        if str(raw.get("status", "FAIL")).upper() in ("PASS", "SKIPPED", "SKIP"):
            continue
        event = matcher.extract(Path(data["_root"]), raw)
        # A repeated test and seed can represent another real launch. Only an
        # explicit source id, or replay of the exact source row, is a duplicate.
        event_id = raw.get("event_id")
        identity = ["row", origin, index] if event_id in (None, "") else ["event", str(event_id)]
        oid = uid("OCC", data["_project_id"], run, identity)
        old = db.execute("SELECT raw FROM occurrences WHERE occurrence_id=?", (oid,)).fetchone()
        if old:
            if old["raw"] != encode(event):
                raise ValueError("conflicting event_id")
            continue
        fields = ("signature", "module", "hierarchy", "assertion_id", "error_id",
                  "high_risk", *versions.TRIGGERS)
        group = uid("GRP", data["_project_id"], run, [event.get(k) for k in fields])
        db.execute("INSERT OR IGNORE INTO error_signatures VALUES(?)", (event["signature"],))
        db.execute("INSERT INTO occurrences VALUES(?,?,?,?,?,?,?,?,?,?,?, ?,NULL)",
                   (oid, run, group, event["signature"], event["module"], event["test"],
                    event["seed"], event.get("error_id"), event.get("assertion_id"),
                    encode(event), origin, index))
        inserted += 1
        first = first or oid
        if not db.execute("SELECT 1 FROM analysis_queue WHERE group_id=?", (group,)).fetchone():
            matches = matcher.rank(db, event, env, data["_limits"]["matches"], run)
            db.execute("INSERT INTO analysis_queue(group_id,run_id,occurrence_id,priority,"
                       "high_risk,history) VALUES(?,?,?,?,?,?)",
                       (group, run, oid, priority(event, matches), int(event.get("high_risk") is True),
                        encode(matches)))
            lookups[group] = lookup(group, event, matches)
    if cursor < offset:
        raise ValueError("truncated input")
    db.execute("INSERT OR REPLACE INTO import_progress VALUES(?,?,?,?)",
               (run, origin, cursor, sha.hexdigest()))
    counts = db.execute("SELECT count(*),count(CASE WHEN status='pending' THEN 1 END) "
                        "FROM analysis_queue WHERE run_id=?", (run,)).fetchone()
    return dict(run_id=run, inserted=inserted, occurrence_id=first, groups=counts[0],
                pending=counts[1], cursor=cursor, done=done, lookups=list(lookups.values()))


def queue(db, data):
    where = "WHERE status=?"
    args = [data.get("status", "pending")]
    if data.get("run_id"):
        where += " AND run_id=?"
        args.append(data["run_id"])
    count = db.execute("SELECT count(*) FROM analysis_queue " + where, args).fetchone()[0]
    groups = db.execute("""
        SELECT q.group_id,q.run_id,q.occurrence_id,q.priority,q.status,q.attempts,q.rounds,
               q.reason,q.high_risk,o.signature,o.module,o.test,o.seed,
               (SELECT count(*) FROM occurrences g WHERE g.group_id=q.group_id) AS count
        FROM analysis_queue q JOIN occurrences o USING(occurrence_id,run_id,group_id)
        """ + where + " ORDER BY priority,q.rowid LIMIT ? OFFSET ?",
        [*args, int(data.get("limit", 24)), int(data.get("offset", 0))])
    return {"pending": count, "groups": [dict(r) for r in groups]}


def search(db, data):
    group = data.get("group_id")
    oid = data.get("occurrence_id")
    run = None
    if group or oid:
        if not oid:
            oid = get(db, "analysis_queue", "group_id", group)["occurrence_id"]
        row, event, env = observation(db, oid)
        group, run = row["group_id"], row["run_id"]
    else:
        event = matcher.extract(data["_root"], {k: v for k, v in data.items() if not k.startswith("_")})
        env = data.get("environment", {})
    if data.get("independent"):
        event, env = matcher.blind_observation(event, env)
        return {"occurrence_id": oid, "event": event, "environment": env}
    matches = matcher.rank(db, event, env, data["_limits"]["matches"], run, data.get("query", ""))
    members = [r[0] for r in db.execute("SELECT occurrence_id FROM occurrences "
                                         "WHERE group_id=? ORDER BY rowid", (group,))]
    return {"matches": matches, "lookups": [lookup(group, event, matches)], "members": members,
            "occurrence_id": oid, "group_id": group, "event": event, "environment": env}


def split(db, data):
    oid = required(data, "occurrence_id")
    row, event, env = observation(db, oid)
    old = get(db, "analysis_queue", "group_id", row["group_id"])
    group = uid("GRP", oid)
    if old["group_id"] == group:
        return {"group_id": group, "occurrence_id": oid}
    if old["occurrence_id"] == oid or row["case_id"]:
        raise ValueError("select an unassigned non-representative member")
    matches = matcher.rank(db, event, env, data["_limits"]["matches"], row["run_id"])
    db.execute("UPDATE occurrences SET group_id=? WHERE occurrence_id=?", (group, oid))
    db.execute("INSERT INTO analysis_queue(group_id,run_id,occurrence_id,priority,"
               "high_risk,history) VALUES(?,?,?,?,?,?)",
               (group, row["run_id"], oid, priority(event, matches), old["high_risk"], encode(matches)))
    return {"group_id": group, "occurrence_id": oid, "lookups": [lookup(group, event, matches)]}


def link(db, data):
    cid, ticket = required(data, "case_id"), required(data, "ticket_id")
    get(db, "error_cases", "case_id", cid)
    db.execute("INSERT INTO issue_links VALUES(?,?,?,?) ON CONFLICT(case_id,ticket_id) "
               "DO UPDATE SET status=coalesce(excluded.status,status),"
               "fix_version=coalesce(excluded.fix_version,fix_version)",
               (cid, ticket, data.get("status"), data.get("fix_version")))
    return {"case_id": cid, "ticket_id": ticket}


def report(data):
    return {key: value for key, value in data.items() if not key.startswith("_")}


def validate_review(data, cause, confirmation=False):
    evidence = data.get("evidence")
    if not isinstance(evidence, list) or not evidence or not all(
            isinstance(ref, str) and ref.strip() for ref in evidence):
        raise ValueError("nonempty evidence list required")
    independent = required(data, "independent_review")
    flags = ["triggered", "checker_executed", "assertions_nonvacuous"]
    if confirmation:
        required(data, "spec_ref")
        flags += ["tb_excluded", "reproduced"]
    for flag in flags:
        if data.get(flag) is not True:
            raise ValueError(f"{flag} required")
    return independent.strip() == cause.strip()


def reopen(db, data):
    actor, reason = required(data, "actor"), required(data, "reason")
    group = get(db, "analysis_queue", "group_id", required(data, "group_id"))
    if data.get("confirmed") is not True or group["status"] not in ("blocked", "review"):
        raise ValueError("explicit approval required for a blocked or disputed group")
    oid = group["occurrence_id"]
    cid = get(db, "occurrences", "occurrence_id", oid)["case_id"]
    db.execute("INSERT INTO analysis_reviews(group_id,actor,reason,prior_state,prior_case,"
               "attempts,rounds) VALUES(?,?,?,?,?,?,?)",
               (group["group_id"], actor, reason, group["status"], cid,
                group["attempts"], group["rounds"]))
    # Investigations retain the previous occurrence-to-case association. No
    # disputed conclusion or ticket is inherited by the new investigation.
    if group["status"] == "review":
        db.execute("UPDATE occurrences SET case_id=NULL WHERE occurrence_id=?", (oid,))
    db.execute("UPDATE analysis_queue SET status='pending',attempts=0,rounds=0,reason=? "
               "WHERE group_id=?", (reason, group["group_id"]))
    return {"group_id": group["group_id"], "occurrence_id": oid, "status": "pending"}


def investigate(db, data):
    oid, cause = required(data, "occurrence_id"), required(data, "root_cause")
    row, event, env = observation(db, oid)
    group = get(db, "analysis_queue", "group_id", row["group_id"])
    if group["occurrence_id"] != oid:
        raise ValueError("split this member before independent investigation")
    cycle = db.execute("SELECT count(*) FROM analysis_reviews WHERE group_id=?",
                       (group["group_id"],)).fetchone()[0]
    iid = uid("INV", cycle, report(data))
    cid = data.get("case_id") or row["case_id"] or uid("ERR", oid, cause, cycle)
    case = db.execute("SELECT * FROM error_cases WHERE case_id=?", (cid,)).fetchone()
    if (case and case["root_cause"] != cause) or row["case_id"] not in (None, cid):
        raise ValueError("different root cause, investigate a separate occurrence")
    status = "candidate"
    if data.get("confirmed") is True:
        if not (event.get("first_error") or event.get("first_error_line")
                or event.get("log_path") or event.get("error_id")):
            raise ValueError("first error evidence required")
        status = "confirmed" if validate_review(data, cause, True) else "disputed"
    if case and case["status"] == "disputed":
        status = "disputed"
    rid = uid("REC", iid) if data.get("recommendation") else None
    prior = db.execute("SELECT status FROM investigations WHERE investigation_id=?", (iid,)).fetchone()
    if prior:
        return {"case_id": cid, "recommendation_id": rid, "status": prior["status"],
                "duplicate": True}
    if group["rounds"] >= data["_limits"]["analysis_rounds"]:
        db.execute("UPDATE analysis_queue SET status='review',reason='analysis_rounds' "
                   "WHERE group_id=? AND status='pending'", (group["group_id"],))
        return {"gate": "G6", "verdict": "STOP", "reason": "analysis_rounds",
                "group_id": group["group_id"]}
    if group["status"] in ("blocked", "review"):
        raise ValueError("group requires review")
    if not case:
        db.execute("INSERT INTO error_cases VALUES(?,?,?)", (cid, cause, status))
    elif status != "candidate":
        db.execute("UPDATE error_cases SET status=? WHERE case_id=?", (status, cid))
    db.execute("UPDATE occurrences SET case_id=? WHERE occurrence_id=?", (cid, oid))
    db.execute("INSERT INTO investigations(investigation_id,occurrence_id,case_id,status,report)"
               " VALUES(?,?,?,?,?)", (iid, oid, cid, status, encode(report(data))))
    if rid:
        target = data.get("target", "rtl")
        if target not in ("rtl", "tb"):
            raise ValueError("target must be rtl or tb")
        if not isinstance(data.get("conditions", {}), dict):
            raise ValueError("conditions must be a mapping")
        if "target_files" in data:
            files = data["target_files"]
            if not isinstance(files, list) or not files or not all(
                    isinstance(name, str) and name in env["fingerprints"] for name in files):
                raise ValueError("target_files must name files fingerprinted in the original run")
        if "expected_version" in data:
            required(data, "expected_version")
        db.execute("INSERT INTO recommendations VALUES(?,?,?,?,?,?,?,?)",
                   (rid, cid, oid, required(data, "recommendation"), target,
                    data.get("expected_version"), encode(data.get("conditions", {})), "proposed"))
    state = {"confirmed": "done", "candidate": "pending", "disputed": "review"}[status]
    exhausted = state == "pending" and group["rounds"] + 1 >= data["_limits"]["analysis_rounds"]
    db.execute("UPDATE analysis_queue SET rounds=rounds+1,status=?,reason=? WHERE group_id=?",
               ("review" if exhausted else state, "analysis_rounds" if exhausted else None,
                group["group_id"]))
    result = {"case_id": cid, "status": status, "recommendation_id": rid,
              "gate": "G7", "verdict": "PASS" if status == "confirmed" else "REVIEW"}
    if exhausted:
        result.update(gate="G6", verdict="STOP", reason="analysis_rounds", group_id=group["group_id"])
    if data.get("ticket_id"):
        if status != "confirmed":
            raise ValueError("confirm before linking a ticket in an investigation")
        info = link(db, {**data, "case_id": cid})
        result["_events"] = [{"target": "issue", "action": "link", "data": info}]
    return result


def compare(db, data, retest=False):
    cid = required(data, "case_id")
    case = get(db, "error_cases", "case_id", cid)
    if retest:
        current = snapshot(db, data)
        run, after = data["run_id"], data
        result = required(data, "result").upper()
        if result not in ("PASS", "FAIL"):
            raise ValueError("retest requires PASS or FAIL")
    else:
        row, after, current = observation(db, required(data, "occurrence_id"))
        run, result = row["run_id"], "FAIL"
    rid = data.get("recommendation_id")
    rec = db.execute("SELECT * FROM recommendations WHERE case_id=? AND "
                     "(? IS NULL OR recommendation_id=?) ORDER BY rowid DESC LIMIT 1",
                     (cid, rid, rid)).fetchone()
    if not rec:
        raise ValueError("no matching recommendation")
    rid = rec["recommendation_id"]
    base, before, old = observation(db, rec["occurrence_id"])
    if base["run_id"] == run:
        raise ValueError("compare against another run")
    # A later investigation on this occurrence might have suggested a different fix.
    investigations = db.execute("SELECT investigation_id,status,report FROM investigations "
                                "WHERE case_id=? AND occurrence_id=?", (cid, rec["occurrence_id"]))
    baseline = next((row for row in investigations if uid("REC", row["investigation_id"]) == rid), None)
    if not baseline:
        raise ValueError("missing original recommendation record")
    proposal = json.loads(baseline["report"])
    reference = proposal.get(rec["target"])
    cited_file = reference.split("#")[0].rsplit(":", 1)[0] if isinstance(reference, str) else None
    details = versions.compare(
        old, current, before, after, target=rec["target"], expected=rec["expected"],
        target_files=proposal.get("target_files"), cited_file=cited_file,
        passed=result == "PASS", triggered=after.get("triggered"),
        fixed=case["status"] == "verified")
    conditions = json.loads(rec["conditions"])
    if any(after.get(k, current.get(k)) != v for k, v in conditions.items()):
        details.update(decision="new_candidate", stage="proposed")
    details["confidence"] = ("confirmed" if baseline["status"] == "confirmed" and
                             case["status"] in ("confirmed", "verified") else "candidate")
    check_id = uid("CHK", run, rid, report(data))
    if retest:
        existing = db.execute("SELECT report FROM retests WHERE retest_id=?", (check_id,)).fetchone()
        if existing:
            return json.loads(existing["report"])["assessment"]
        agrees = validate_review(data, case["root_cause"]) if result == "PASS" else True
        if not agrees:
            db.execute("UPDATE error_cases SET status='disputed' WHERE case_id=?", (cid,))
            db.execute("UPDATE analysis_queue SET status='review' WHERE occurrence_id IN "
                       "(SELECT occurrence_id FROM occurrences WHERE case_id=?)", (cid,))
        verified = agrees and details["stage"] == "verified" and details["confidence"] == "confirmed"
        if verified:
            db.execute("UPDATE error_cases SET status='verified' WHERE case_id=?", (cid,))
        elif details["stage"] == "verified":
            details.update(stage="triggered", decision="review")
        details.update(gate="G10", verdict="PASS" if verified else "REVIEW", verified=verified)
        db.execute("INSERT INTO retests(retest_id,case_id,run_id,recommendation_id,result,"
                   "verified,report) VALUES(?,?,?,?,?,?,?)",
                   (check_id, cid, run, rid, result, int(verified),
                    encode({"input": report(data), "assessment": details})))
    saved = db.execute("INSERT OR IGNORE INTO change_checks(check_id,recommendation_id,"
                       "run_id,details) VALUES(?,?,?,?)", (check_id, rid, run, encode(details)))
    if saved.rowcount:
        db.execute("UPDATE recommendations SET stage=? WHERE recommendation_id=?",
                   (details["stage"], rid))
    return details


def trace(db, data):
    cid = required(data, "case_id")
    history = {"case": get(db, "error_cases", "case_id", cid)}
    for table in ("investigations", "recommendations", "retests", "issue_links"):
        history[table] = [dict(r) for r in db.execute(
            f"SELECT * FROM {table} WHERE case_id=? ORDER BY rowid", (cid,))]
    history["occurrences"] = [dict(r) for r in db.execute(
        "SELECT * FROM occurrences WHERE occurrence_id IN "
        "(SELECT occurrence_id FROM investigations WHERE case_id=?) ORDER BY rowid", (cid,))]
    history["reviews"] = [dict(r) for r in db.execute(
        "SELECT * FROM analysis_reviews WHERE group_id IN "
        "(SELECT o.group_id FROM occurrences o JOIN investigations i USING(occurrence_id) "
        "WHERE i.case_id=?) ORDER BY rowid", (cid,))]
    history["change_checks"] = [dict(r) for r in db.execute(
        "SELECT c.* FROM change_checks c JOIN recommendations USING(recommendation_id) "
        "WHERE case_id=? ORDER BY c.rowid", (cid,))]
    return history


def retry(db, data):
    group = get(db, "analysis_queue", "group_id", required(data, "group_id"))
    if group["status"] != "pending":
        raise ValueError("retry only pending groups")
    count = group["attempts"] + 1
    state = "blocked" if count > data["_limits"].get("infra_retries", 1) else "pending"
    db.execute("UPDATE analysis_queue SET attempts=?,status=?,reason=? WHERE group_id=?",
               (count, state, required(data, "reason"), group["group_id"]))
    return {"attempts": count, "status": state}


def handle(db, action, data):
    if action == "snapshot":
        return {"run_id": required(data, "run_id"), "environment": snapshot(db, data)}
    if action == "retest":
        return compare(db, data, True)
    actions = {"ingest": ingest, "queue": queue, "search": search,
               "compare": compare, "investigate": investigate, "link": link,
               "retry": retry, "trace": trace, "split": split, "review": reopen}
    if action not in actions:
        raise ValueError(f"unknown error action {action}")
    return actions[action](db, data)
