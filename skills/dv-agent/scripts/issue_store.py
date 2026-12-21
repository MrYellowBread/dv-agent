"""Project-local ticket ledger. The orchestrator owns transactions and connectors."""
from __future__ import annotations

import hashlib
import heapq
import importlib.util
import json
import re
from functools import lru_cache
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets(
 ticket_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, source TEXT NOT NULL,
 external_id TEXT NOT NULL, title TEXT, platform_status TEXT, status TEXT,
 fix_version TEXT, raw TEXT NOT NULL, origin TEXT,
 UNIQUE(project_id,source,external_id));
CREATE TABLE IF NOT EXISTS ticket_analysis(
 ticket_id TEXT PRIMARY KEY REFERENCES tickets, analysis TEXT NOT NULL,
 confirmed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ticket_reviews(
 id INTEGER PRIMARY KEY, ticket_id TEXT REFERENCES tickets, reviewer TEXT,
 analysis TEXT, confirmed INTEGER, at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS ticket_links(
 ticket_id TEXT REFERENCES tickets, kind TEXT, target TEXT,
 PRIMARY KEY(ticket_id,kind,target));
CREATE INDEX IF NOT EXISTS links_by_target ON ticket_links(kind,target);
CREATE TABLE IF NOT EXISTS ticket_drafts(
 draft_id TEXT PRIMARY KEY, case_id TEXT, payload TEXT NOT NULL,
 state TEXT DEFAULT 'draft', request_id TEXT UNIQUE, connector TEXT,
 ticket_id TEXT REFERENCES tickets);
CREATE TABLE IF NOT EXISTS submission_events(
 id INTEGER PRIMARY KEY, draft_id TEXT REFERENCES ticket_drafts,
 request_id TEXT, event TEXT, detail TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS ticket_history(
 id INTEGER PRIMARY KEY, ticket_id TEXT REFERENCES tickets,
 event TEXT, detail TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS ticket_timeline ON ticket_history(ticket_id,id);
"""

FIELDS = "title module severity impact spec steps expected actual root_cause rtl evidence".split()
LABELS = "module error_type root_cause responsibility phase".split()
SELECT = """SELECT t.*, a.analysis, a.confirmed FROM tickets t
            LEFT JOIN ticket_analysis a USING(ticket_id)"""


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()[:32]


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _require(data, key):
    value = _text(data.get(key))
    if not value:
        raise ValueError("missing " + key)
    return value


def _refs(value):
    return isinstance(value, list) and bool(value) and all(_text(x) for x in value)


def _one(db, query, key):
    row = db.execute(query, (key,)).fetchone()
    if row is None:
        raise ValueError("unknown ticket or draft: " + str(key))
    return row


def _ticket(db, key):
    return _one(db, SELECT + " WHERE t.ticket_id=?", key)


def _record(db, tid, event, detail):
    db.execute("INSERT INTO ticket_history(ticket_id,event,detail) VALUES(?,?,?)",
               (tid, event, _json(detail)))


def _event(db, draft, event, detail):
    db.execute("""INSERT INTO submission_events(draft_id,request_id,event,detail)
                  VALUES(?,?,?,?)""", (draft["draft_id"], draft["request_id"], event, _json(detail)))


def _links(db, tid):
    return [dict(row) for row in db.execute(
        "SELECT kind,target FROM ticket_links WHERE ticket_id=?", (tid,))]


def _notify(db, tid):
    ticket = _ticket(db, tid)
    return [{"target": "error", "action": "link",
             "data": dict(case_id=link["target"], ticket_id=tid, status=ticket["status"],
                          fix_version=ticket["fix_version"])}
            for link in _links(db, tid) if link["kind"] == "case"]


def _link(db, data):
    tid = _ticket(db, _require(data, "ticket_id"))["ticket_id"]
    kind = "case" if "case_id" in data else data.get("kind")
    if kind not in ("case", "duplicate", "related"):
        raise ValueError("invalid link kind")
    target = _require(data, "case_id" if kind == "case" else "target")
    if kind != "case":
        if target == tid:
            raise ValueError("self link")
        _ticket(db, target)
    added = db.execute("INSERT OR IGNORE INTO ticket_links VALUES(?,?,?)",
                       (tid, kind, target)).rowcount
    if added:
        _record(db, tid, "link", dict(kind=kind, target=target))
    return {"ticket_id": tid, "added": added}


@lru_cache(maxsize=1)
def _tool():
    # Only load the co-installed distribution's converter, never project code.
    path = Path(__file__).resolve().parents[2] / "dv-issue-analysis" / "scripts" / "issue_tool.py"
    spec = importlib.util.spec_from_file_location("dv_issue_tool", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def _key(source, number):
    if ":" in source:
        raise ValueError("source must be a provider name")
    prefix = source + ":"
    if number.startswith(prefix):
        number = number[len(prefix):].strip()
    if not number or (source == "local" and ":" in number):
        raise ValueError("provide source for prefixed ticket_id")
    return (number if source == "local" else prefix + number), number


def _review(db, data):
    current = _ticket(db, _require(data, "ticket_id"))
    tid = current["ticket_id"]
    confirmed = data.get("confirmed") is True
    reviewer = _require(data, "reviewer") if confirmed else "model"
    labels = data.get("analysis")
    if not isinstance(labels, dict) or not any(labels.get(k) for k in LABELS):
        raise ValueError("missing analysis labels")
    payload = _json(labels)
    previous = db.execute("""SELECT analysis,confirmed,reviewer FROM ticket_reviews
                             WHERE ticket_id=? ORDER BY id DESC LIMIT 1""", (tid,)).fetchone()
    if (previous and tuple(previous) == (payload, confirmed, reviewer)
            and (not confirmed or current["confirmed"])):
        return dict(ticket_id=tid, skipped=True)
    db.execute("INSERT INTO ticket_reviews(ticket_id,reviewer,analysis,confirmed) VALUES(?,?,?,?)",
               (tid, reviewer, payload, confirmed))
    db.execute("""INSERT INTO ticket_analysis VALUES(?,?,?) ON CONFLICT(ticket_id)
                  DO UPDATE SET analysis=excluded.analysis,confirmed=excluded.confirmed
                  WHERE excluded.confirmed OR NOT ticket_analysis.confirmed""",
               (tid, payload, confirmed))
    return dict(ticket_id=tid, confirmed=confirmed)


def _is_closed(platform):
    return platform.casefold() in ("closed", "done", "关闭", "已关闭")


def _ingest(db, data):
    tool = _tool()
    root = Path(data["_root"])
    config = root / ".dv-agent/issues/config.json"
    settings = json.loads(config.read_text("utf-8-sig")) if config.exists() else {}
    origin = "records"
    rows = data.get("records")
    if "path" in data:
        path = root / _require(data, "path")
        if path.suffix.lower() not in (".json", ".jsonl", ".ndjson", ".csv", ".tsv"):
            raise ValueError("convert spreadsheet to CSV or JSONL first")
        origin = str(path)
        rows, _ = tool._read_rows(path)
    if not isinstance(rows, list):
        raise ValueError("expected records array or path")
    result = dict(inserted=0, updated=0, skipped=0, missing_id=0, _events=[])
    # Collapse repeated snapshots in one file before updating the ledger.
    batch = {}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError("invalid record " + str(i))
        source = _text(data.get("source")) or _text(row.get("source")) or "local"
        if source == "local" and ":" in _text(row.get("ticket_id")):
            source = row["ticket_id"].split(":", 1)[0]
        mapping = tool._field_map_from_config(settings, source)
        for name in tool.FIELDS:
            mapping.setdefault(name, []).append(name)
        mapping["ticket_id"] = ["ticket_id", "external_id", "key"] + mapping["ticket_id"]
        ref = row.get("raw_ref") or f"{origin}#{i}"
        record = tool.normalize_record(row, "local", mapping, ref)
        if not record:
            result["missing_id"] += 1
            continue
        tid, number = _key(source, record["ticket_id"])
        if tid in batch:
            result["skipped"] += 1
        batch[tid] = (source, number, row, record, ref)

    for tid, (source, number, row, record, ref) in batch.items():
        old = db.execute("SELECT * FROM tickets WHERE ticket_id=?", (tid,)).fetchone()
        if data.get("labels") is True:
            labels = row.get("review") or row.get("model")
            review = _review(db, dict(ticket_id=tid, analysis=labels))
            result["skipped" if review.get("skipped") else "updated"] += 1
            continue
        raw = _json(row)
        if old:
            prior = json.loads(old["raw"])
            date = tool.parse_date(prior.get("updated_at"))
            if old["raw"] == raw or (date and record["updated_at"] and date > record["updated_at"]):
                result["skipped"] += 1
                continue
        platform = record["status"] or (old["platform_status"] if old else "open")
        fix = _text(row.get("fix_version")) or (old["fix_version"] if old else "")
        status = "open"
        if _is_closed(platform):
            status = "closed" if old and old["status"] == "closed" and old["fix_version"] == fix else "pending_retest"
        db.execute("""INSERT INTO tickets VALUES(?,?,?,?,?,?,?,?,?,?)
                      ON CONFLICT(ticket_id) DO UPDATE SET title=excluded.title,
                      platform_status=excluded.platform_status,status=excluded.status,
                      fix_version=excluded.fix_version,raw=excluded.raw,origin=excluded.origin""",
                   (tid, data["_project_id"], source, number, record["title"], platform,
                    status, fix, raw, ref))
        _record(db, tid, "import", dict(raw=row, origin=ref, platform_status=platform, status=status))
        # A changed issue must be checked again before publishing any labels.
        if old:
            db.execute("UPDATE ticket_analysis SET confirmed=0 WHERE ticket_id=?", (tid,))
        labels = {k: row[k] for k in LABELS if row.get(k)}
        if record["module_raw"]:
            labels.setdefault("module", record["module_raw"])
        if labels:
            _review(db, dict(ticket_id=tid, analysis=labels))
        result["updated" if old else "inserted"] += 1
        result["_events"].extend(_notify(db, tid))
    return result


def _view(row):
    item = dict(row)
    item["analysis"] = json.loads(item["analysis"] or "{}")
    item["raw"] = json.loads(item["raw"])
    return item


def _limit(data):
    budget = data.get("_limits", {}).get("matches", 5)
    return max(0, min(data.get("limit", budget), budget))


def _search(db, data):
    if "draft_id" in data:
        draft = dict(_one(db, "SELECT * FROM ticket_drafts WHERE draft_id=?", data["draft_id"]))
        draft["payload"] = json.loads(draft["payload"])
        return draft
    if "shared_path" in data:
        path = Path(data["_root"]) / _require(data, "shared_path")
        package = json.loads(path.read_text("utf-8"))
        if package.get("format") != "dv-reviewed-tickets-v1" or package.get("shared") is not True:
            raise ValueError("expected approved ticket export")
        rows = (_public(item) for item in package["tickets"])
    else:
        params = ()
        sql = SELECT
        if "case_id" in data:
            sql += " WHERE t.ticket_id IN (SELECT ticket_id FROM ticket_links WHERE kind='case' AND target=?)"
            params = (_require(data, "case_id"),)
        rows = (_view(row) for row in db.execute(sql, params))

    terms = set(_text(data.get("query")).casefold().split())

    def hits():
        for item in rows:
            if any(item.get(k) != data[k] for k in ("ticket_id", "status", "source", "external_id") if k in data):
                continue
            text = _json(list(item.values())).casefold()
            score = sum(term in text for term in terms)
            if score or not terms:
                yield dict(item, score=score)

    tickets = heapq.nlargest(_limit(data), hits(), key=lambda item: item["score"])
    if "shared_path" not in data:
        for item in tickets:
            item["links"] = _links(db, item["ticket_id"])
    return dict(tickets=tickets, shared="shared_path" in data)


def _public(item):
    if not item["confirmed"]:
        raise ValueError("unreviewed ticket")
    labels = {k: _tool()._label_value(item["analysis"], k) for k in LABELS}
    return dict(ticket_id=item["ticket_id"], analysis=labels, confirmed=True)


def _export(data, folder, body):
    root = Path(data["_root"]).resolve()
    directory = (root / ".dv-agent" / "issues" / folder).resolve()
    directory.relative_to(root)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (_hash(body) + ".json")
    payload = _json(body).encode("utf-8")
    try:
        with path.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != payload:
            raise ValueError("conflicting export " + str(path))
    return str(path)


def _share(db, data):
    ids = data.get("ticket_ids")
    if data.get("confirmed") is not True or not isinstance(ids, list) or not ids:
        raise ValueError("explicit approval and ticket_ids required")
    rows = [_public(_view(_ticket(db, tid))) for tid in ids]
    path = _export(data, "shared", dict(format="dv-reviewed-tickets-v1", shared=True, tickets=rows))
    for tid in ids:
        _record(db, tid, "share", dict(path=path))
    return dict(path=path, count=len(rows))


def _norm(value):
    return re.sub(r"\W+", "", _text(value).casefold())


def _duplicates(db, payload):
    def match(other):
        same = [key for key in ("title", "root_cause", "signature", "case_id")
                if _norm(payload.get(key)) and _norm(payload[key]) == _norm(other.get(key))]
        return same

    for row in db.execute("SELECT draft_id,payload FROM ticket_drafts WHERE state='pending'"):
        reasons = match(json.loads(row["payload"]))
        if reasons:
            yield dict(draft_id=row["draft_id"], reasons=reasons)
    for row in db.execute(SELECT):
        item = _view(row)
        reasons = match({**item["raw"], **item["analysis"], "title": item["title"]})
        if payload.get("case_id") and any(link["kind"] == "case" and link["target"] == payload["case_id"]
                                          for link in _links(db, item["ticket_id"])):
            reasons.append("linked")
        if reasons:
            yield dict(ticket_id=item["ticket_id"], reasons=reasons)


def _check(db, data, payload):
    missing = [k for k in FIELDS if not (_refs(payload.get(k)) if k == "evidence"
                                         else _text(payload.get(k)) or (k == "steps" and _refs(payload.get(k))))]
    candidates = list(_duplicates(db, payload))
    differences = data.get("differences") or {}
    unresolved = [item for item in candidates if "draft_id" in item or "linked" in item["reasons"]
                  or not _text(differences.get(item["ticket_id"]))]
    return dict(missing=missing, duplicates=unresolved[:_limit(data)], unresolved=len(unresolved))


def _draft(db, data):
    payload = {k: data[k] for k in FIELDS + ["case_id", "signature"] if k in data}
    payload["source"] = _text(data.get("source")) or "local"
    draft_id = _hash([data["_project_id"], payload])
    db.execute("INSERT OR IGNORE INTO ticket_drafts(draft_id,case_id,payload) VALUES(?,?,?)",
               (draft_id, payload.get("case_id"), _json(payload)))
    row = _one(db, "SELECT * FROM ticket_drafts WHERE draft_id=?", draft_id)
    return dict(draft_id=draft_id, state=row["state"], **_check(db, {"_limits": data.get("_limits", {})}, payload))


def _submit(db, data):
    did = _require(data, "draft_id")
    draft = dict(_one(db, "SELECT * FROM ticket_drafts WHERE draft_id=?", did))
    payload = json.loads(draft["payload"])
    result = dict(gate="G9", draft_id=did, state=draft["state"], request_id=draft["request_id"])
    if draft["state"] == "submitted":
        return dict(result, verdict="PASS", ticket_id=draft["ticket_id"])
    if draft["state"] == "pending":
        _event(db, draft, "lookup", {})
        return dict(result, request="lookup", connector=draft["connector"], verdict="REVIEW")
    checks = _check(db, data, payload)
    if checks["missing"] or data.get("_bug_verified") is not True:
        return dict(result, verdict="BLOCKED", bug_verified=data.get("_bug_verified") is True, **checks)
    if checks["unresolved"] or data.get("confirmed") is not True:
        return dict(result, verdict="REVIEW", confirmation_required=True, **checks)

    connector = _text(data.get("connector"))
    if draft["request_id"] and draft["connector"] != connector:
        raise ValueError("cannot change connector during recovery")
    rid = draft["request_id"] or _hash(["submit", did])
    draft["request_id"] = rid
    db.execute("""UPDATE ticket_drafts SET state='pending',request_id=?,connector=?
                  WHERE draft_id=?""", (rid, connector, did))
    _event(db, draft, "confirmed", dict(differences=data.get("differences"), connector=connector))
    result.update(state="pending", request_id=rid, verdict="PASS", connector=connector)
    if connector:
        result.update(request="create", payload=payload)
    else:
        result.update(request="export", path=_export(data, "pending", dict(request_id=rid, payload=payload)))
    _event(db, draft, result["request"], dict(path=result.get("path")))
    return result


def _receipt(db, data):
    rid = _require(data, "request_id")
    draft = _one(db, "SELECT * FROM ticket_drafts WHERE request_id=?", rid)
    if data.get("not_found") is True:
        last = _one(db, "SELECT event FROM submission_events WHERE request_id=? ORDER BY id DESC LIMIT 1", rid)
        if draft["state"] != "pending" or last["event"] != "lookup" or not _refs(data.get("evidence")):
            raise ValueError("lookup and external evidence required before retry")
        _event(db, draft, "not_found", dict(evidence=data["evidence"]))
        db.execute("UPDATE ticket_drafts SET state='retry' WHERE request_id=?", (rid,))
        return dict(state="retry", draft_id=draft["draft_id"])
    payload = json.loads(draft["payload"])
    tid, number = _key(payload["source"], _require(data, "external_id"))
    if draft["state"] == "submitted":
        if draft["ticket_id"] != tid:
            raise ValueError("conflicting receipt")
        return dict(state="submitted", ticket_id=tid)
    if not db.execute("SELECT 1 FROM tickets WHERE ticket_id=?", (tid,)).fetchone():
        _ingest(db, dict(_root=data["_root"], _project_id=data["_project_id"],
                         records=[dict(payload, ticket_id=number, status="open")]))
    db.execute("UPDATE ticket_drafts SET state='submitted',ticket_id=? WHERE request_id=?", (tid, rid))
    _event(db, draft, "submitted", dict(ticket_id=tid))
    _record(db, tid, "submitted", dict(request_id=rid, draft_id=draft["draft_id"]))
    if draft["case_id"]:
        _link(db, dict(case_id=draft["case_id"], ticket_id=tid))
    return dict(state="submitted", ticket_id=tid, _events=_notify(db, tid))


def _sync(db, data):
    if "request_id" in data:
        return _receipt(db, data)
    tid = _require(data, "ticket_id")
    ticket = _ticket(db, tid)
    platform = _require(data, "status")
    version = _text(data.get("fix_version")) or ticket["fix_version"]
    retest = data.get("retest") or {}
    valid = bool(version) and _refs(retest.get("evidence")) and all(
        retest.get(k) is True for k in ("in_build", "original_scenario", "checks_valid", "passed"))
    result = dict(ticket_id=tid, status="open", platform_status=platform, fix_version=version)
    if _is_closed(platform):
        if not retest and ticket["status"] == "closed" and version == ticket["fix_version"]:
            valid = True
        result.update(gate="G10", verdict="PASS" if valid else "BLOCKED",
                      status="closed" if valid else "pending_retest")
    db.execute("UPDATE tickets SET status=?,platform_status=?,fix_version=? WHERE ticket_id=?",
               (result["status"], platform, version, tid))
    _record(db, tid, "sync", dict(result, retest=retest, note=data.get("note")))
    return dict(result, _events=_notify(db, tid))


def _history(db, data):
    if "draft_id" in data:
        return dict(events=[dict(row) for row in db.execute(
            "SELECT * FROM submission_events WHERE draft_id=? ORDER BY id", (data["draft_id"],))])
    tid = _require(data, "ticket_id")
    events = db.execute("SELECT * FROM ticket_history WHERE ticket_id=? ORDER BY id", (tid,))
    reviews = db.execute("SELECT * FROM ticket_reviews WHERE ticket_id=? ORDER BY id", (tid,))
    return dict(events=[dict(row) for row in events], reviews=[dict(row) for row in reviews])


def handle(db, action, data):
    actions = {"import": _ingest, "search": _search, "draft": _draft, "submit": _submit,
               "sync": _sync, "link": _link, "history": _history, "review": _review, "share": _share}
    if action not in actions:
        raise ValueError("unknown issue action " + action)
    return actions[action](db, data)
