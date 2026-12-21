"""Project-scoped source registry, evidence review and bounded context.

The caller owns the controller lock, transaction and general audit trail.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from project_store import digest, encode, require, uid
from resource_manager import checked_path, normalize


SCHEMA = """
CREATE TABLE document_sources(
    id TEXT PRIMARY KEY, kind TEXT, location TEXT, version TEXT, sections TEXT,
    digest TEXT, revision TEXT, conflict INTEGER, available INTEGER);
CREATE TABLE document_versions(
    source_id TEXT REFERENCES document_sources(id), revision TEXT, registered REAL,
    actor TEXT, reason TEXT, snapshot TEXT);
CREATE TABLE memories(
    id TEXT PRIMARY KEY, project TEXT, module TEXT, kind TEXT, state TEXT, summary TEXT,
    task_id TEXT, source TEXT, actor TEXT, versions TEXT, evidence TEXT, created REAL,
    claim TEXT, scope TEXT, revisions TEXT, fingerprints TEXT, signature TEXT UNIQUE,
    replacement TEXT REFERENCES memories(id));
CREATE INDEX memory_lookup ON memories(module,state,created);
CREATE INDEX memory_claim ON memories(module,claim);
CREATE TABLE memory_history(
    memory_id TEXT REFERENCES memories(id), created REAL, action TEXT, actor TEXT,
    reason TEXT, evidence TEXT, snapshot TEXT);
CREATE INDEX memory_timeline ON memory_history(memory_id,created);
CREATE TABLE memory_shares(
    id TEXT PRIMARY KEY, memory_id TEXT REFERENCES memories(id), approved_by TEXT,
    created REAL, snapshot TEXT);
"""


def _hash(data):
    return hashlib.sha256(encode(data).encode("utf8")).hexdigest()


def _text(value):
    require(isinstance(value, str) and value.strip(), "expected nonempty text")
    return value.strip()


def _strings(values):
    require(isinstance(values, list), "expected a list of strings")
    return list(dict.fromkeys(_text(item) for item in values))


def _versions(data):
    versions = data.get("versions", {})
    require(isinstance(versions, dict), "expected versions by component")
    return {_text(k): _text(v) for k, v in versions.items()}


def _file(c, location):
    path = checked_path(c.root, location.replace("\\", "/"))
    require(path.is_file() and path.stat().st_size, "missing or empty file: " + location)
    return path


def _sources(c):
    result = {}
    for row in c.db.execute("SELECT * FROM document_sources ORDER BY id"):
        src = dict(row)
        src.update(sections=json.loads(src["sections"]), available=bool(src["available"]),
                   conflict=bool(src["conflict"]), stale=False)
        if src["kind"] in ("local", "attachment"):
            try:
                src["stale"] = digest(_file(c, src["location"])) != src["digest"]
            except (OSError, ValueError):
                src["available"] = False
        src["ready"] = src["available"] and not src["stale"] and not src["conflict"]
        result[src["id"]] = src
    return result


def _register(c, data):
    key, kind, location, version = (_text(data.get(k)) for k in ("id", "kind", "location", "version"))
    require(kind in ("local", "attachment", "kb", "mcp"), "unsupported document kind")
    sections = _strings(data.get("sections"))
    require(sections, "provide section references")
    available, conflict = data.get("available", True), data.get("conflict", False)
    require(type(available) is bool and type(conflict) is bool, "expected availability/conflict flags")
    checksum = ""
    if kind in ("local", "attachment") and available:
        checksum = digest(_file(c, location))
    revision = _hash([kind, location, version, sections, checksum])
    old = c.db.execute("SELECT * FROM document_sources WHERE id=?", (key,)).fetchone()
    if old:
        # Never silently accept a rewritten document under an unchanged version.
        changed = (old["version"] == version and old["available"] and available
                   and old["revision"] != revision)
        if old["conflict"] or changed:
            if data.get("confirmed") is True and not conflict:
                _text(data.get("actor"))
                _text(data.get("reason"))
            else:
                conflict = True
    fields = (key, kind, location, version, encode(sections), checksum, revision, conflict, available)
    if not old or tuple(old) != fields:
        c.db.execute("""INSERT INTO document_sources VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET kind=excluded.kind,location=excluded.location,
            version=excluded.version,sections=excluded.sections,digest=excluded.digest,
            revision=excluded.revision,conflict=excluded.conflict,available=excluded.available""", fields)
        snapshot = _sources(c)[key]
        c.db.execute("INSERT INTO document_versions VALUES (?,?,?,?,?,?)",
                     (key, revision, time.time(), data.get("actor", "controller"),
                      data.get("reason", ""), encode(snapshot)))
        return snapshot
    return _sources(c)[key]


def ready(c, source_ids: list) -> bool:
    if not isinstance(source_ids, list) or not all(isinstance(i, str) for i in source_ids):
        return False
    sources = _sources(c)
    if source_ids:
        return all(sources.get(k, {}).get("ready") for k in source_ids)
    return (any(s["ready"] for s in sources.values()) and
            not any(s["conflict"] for s in sources.values()))


def _fingerprints(c, refs, sources):
    """Weak locators may be retained for investigation but cannot certify a claim."""
    result = {}
    for ref in refs:
        key, _, section = ref.partition("#")
        src = sources.get(key)
        if src and src["ready"] and section in src["sections"]:
            result[ref] = src["revision"]
            continue
        try:
            name, _, line = key.partition(":")
            path = _file(c, name)
            if line or section:
                anchor = re.fullmatch(r"L?([1-9]\d*)", line or section)
                if not anchor:
                    continue
                with path.open("rb") as stream:
                    if not any(n == int(anchor[1]) for n, _ in enumerate(stream, 1)):
                        continue
            result[ref] = digest(path)
        except (ValueError, OSError):
            continue
    return result


def proof(c, refs):
    """Resolve references at the moment of observation, before independent review."""
    return _fingerprints(c, _strings(refs), _sources(c))


def current(c, saved):
    return bool(saved) and _fingerprints(c, saved, _sources(c)) == saved


def _decode(row):
    require(row is not None, "unknown memory")
    item = dict(row)
    for key in ("versions", "evidence", "revisions", "fingerprints"):
        item[key] = json.loads(item[key])
    item.pop("signature")
    return item


def _get(c, key):
    return _decode(c.db.execute("SELECT * FROM memories WHERE id=?", (key,)).fetchone())


def _stale(c, item, sources, versions):
    for key, revision in item["revisions"].items():
        src = sources.get(key)
        if not src or not src["ready"] or src["revision"] != revision:
            return True
    if any(key in versions and versions[key] != value for key, value in item["versions"].items()):
        return True
    saved = item["fingerprints"]
    return _fingerprints(c, saved, sources) != saved


def _history(c, item, action, actor, reason, evidence):
    c.db.execute("INSERT INTO memory_history VALUES (?,?,?,?,?,?,?)",
                 (item["id"], time.time(), action, actor, reason, encode(evidence), encode(item)))
    return item


def _peers(c, item):
    if not item["claim"]:
        return []
    return [_decode(row) for row in c.db.execute("""
        SELECT * FROM memories WHERE module=? AND claim=? AND id!=? AND summary!=?
        AND state NOT IN ('superseded','invalidated')""",
        (item["module"], item["claim"], item["id"], item["summary"]))]


def _propose(c, data):
    state = data.get("state", "candidate")
    require(state in ("observed", "candidate"), "only observed or candidate may be proposed")
    summary = _text(data.get("summary"))
    module = _text(data.get("module", "*"))
    actor, source = _text(data.get("actor")), _text(data.get("source"))
    kind = _text(data.get("kind", "fact"))
    refs = _strings(data.get("evidence", []))
    versions = _versions(data)
    sources = _sources(c)
    ids = _strings(data.get("source_ids", []))
    if source in sources:
        ids.append(source)
    for ref in refs:
        name = ref.partition("#")[0]
        if name in sources:
            ids.append(name)
    require(all(i in sources for i in ids), "unknown document source")
    revisions = {i: sources[i]["revision"] for i in ids}
    fingerprints = _fingerprints(c, refs, sources)
    task, claim, scope = (data.get(k, "") for k in ("task_id", "claim", "scope"))
    require(all(isinstance(v, str) for v in (task, claim, scope)), "expected task, claim, scope text")
    signature = _hash([state, kind, module, summary, source, versions, sorted(refs), revisions,
                       fingerprints, claim, scope, task])
    old = c.db.execute("SELECT * FROM memories WHERE signature=?", (signature,)).fetchone()
    if old:
        return dict(_decode(old), duplicate=True)

    key = uid()
    c.db.execute("INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
                 (key, c.id, module, kind, state, summary, task, source, actor, encode(versions),
                  encode(refs), time.time(), claim, scope, encode(revisions), encode(fingerprints), signature))
    item = _history(c, _get(c, key), "propose", actor, "", refs)
    peers = _peers(c, item)
    if peers or data.get("conflict") is True:
        for peer in peers + [item]:
            if peer["state"] != "disputed":
                c.db.execute("UPDATE memories SET state='disputed' WHERE id=?", (peer["id"],))
                _history(c, _get(c, peer["id"]), "dispute", actor, "conflicting claim", refs)
        return _get(c, key)
    return item


def _review(c, action, data):
    item = _get(c, data["id"])
    actor, reason = _text(data.get("actor")), _text(data.get("reason"))
    refs = _strings(data.get("evidence", []))
    require(item["state"] not in ("superseded", "invalidated"), "terminal record; propose anew")
    if item["state"] == "disputed":
        require(data.get("confirmed") is True, "manual arbitration required")
    replacement = None
    if action == "verify":
        require(item["state"] != "verified", "already verified")
        require(actor.casefold() != item["actor"].casefold(), "independent reviewer required")
        require(not _peers(c, item), "resolve competing claims first")
        sources = _sources(c)
        require(not _stale(c, item, sources, _versions(data)), "stale or conflicting evidence")
        fresh = _fingerprints(c, refs, sources)
        require(item["fingerprints"] and fresh, "resolvable original and review evidence required")
        fingerprints = {**item["fingerprints"], **fresh}
        c.db.execute("UPDATE memories SET fingerprints=? WHERE id=?",
                     (encode(fingerprints), item["id"]))
        state = "verified"
    else:
        state = data.get("state", "invalidated")
        require(state in ("disputed", "superseded", "invalidated"), "invalid transition")
        if state == "superseded":
            replacement = _text(data.get("replacement"))
            other = _get(c, replacement)
            require(other["module"] == item["module"] and other["state"] == "verified"
                    and other["id"] != item["id"] and not _stale(c, other, _sources(c), _versions(data)),
                    "current verified replacement in same module required")
    c.db.execute("UPDATE memories SET state=?,replacement=? WHERE id=?",
                 (state, replacement, item["id"]))
    return _history(c, _get(c, item["id"]), action, actor, reason, refs)


ROLES = {
    "dv-spec-plan": {"spec", "bug", "risk"},
    "dv-tb-env": {"environment", "build"},
    "dv-stimulus": {"failure", "coverage", "scenario"},
    "dv-checker": {"spec", "false_positive"},
    "dv-assertion": {"spec", "protocol", "timing"},
    "dv-coverage": {"testpoint", "coverage"},
    "dv-sim-regression": {"regression", "seed", "environment", "build"},
    "dv-debug": {"failure", "root_cause", "bug", "fix", "environment", "regression"},
    "dv-closure": {"stability", "risk", "bug", "coverage"},
    "dv-issue-analysis": {"issue", "label", "bug"},
    "dv-manager": {"status", "risk", "task"},
}


def _visible(item, spec):
    if spec.get("independent"):
        return False
    if spec.get("module") and item["module"] not in ("*", spec["module"]):
        return False
    if spec.get("kind") and item["kind"] != spec["kind"]:
        return False
    if spec.get("query", "").casefold() not in item["summary"].casefold():
        return False
    role = spec.get("skill")
    if role == "dv-report":
        return item["state"] == "verified"
    if not role or role == "dv-agent":
        return True
    return item["kind"] in ROLES.get(role, set()) or item["kind"] == "fact"


def _search(c, spec, sources):
    versions = _versions(spec)
    rows = c.db.execute("""SELECT * FROM memories
        ORDER BY CASE state WHEN 'verified' THEN 0 WHEN 'observed' THEN 1 ELSE 2 END,
        created DESC""")
    for row in rows:
        if not _visible(row, spec) or (spec.get("state") and spec["state"] != row["state"]):
            continue
        item = _decode(row)
        item["stale"] = _stale(c, item, sources, versions)
        if not (spec.get("include_history") or spec.get("state")):
            if item["stale"] or item["state"] not in ("observed", "candidate", "verified"):
                continue
        yield item


def context(c, spec: dict) -> dict:
    """Never include historical conclusions on the independent analysis branch."""
    sources = _sources(c)
    ids = _strings(spec.get("source_ids", [])) or sorted(sources)
    budget = int(c.limits()["context_tokens"])
    result = dict(sources=[], memories=[], estimated_tokens=0, truncated=False)

    def append(field, item):
        # Conservative UTF-8 byte upper bound on the dynamic references.
        size = len(encode(item).encode("utf8")) + 1
        if result["estimated_tokens"] + size > budget:
            result["truncated"] = True
            return False
        result[field].append(item)
        result["estimated_tokens"] += size
        return True

    for key in ids:
        source = sources.get(key)
        if source and source["ready"]:
            append("sources", {k: source[k] for k in
                               ("id", "location", "kind", "sections", "version", "revision")})
    if not spec.get("independent"):
        filters = {k: spec[k] for k in ("module", "skill", "versions") if k in spec}
        for item in _search(c, filters, sources):
            if spec.get("source_ids") and not set(item["revisions"]).issubset(ids):
                continue
            if not append("memories", {k: item[k] for k in
                                       ("id", "state", "module", "kind", "summary", "source",
                                        "versions", "evidence", "scope")}):
                break
    return result


def _share(c, data):
    actor = _text(data.get("actor"))
    require(data.get("confirmed") is True, "manual sharing approval required")
    item = _get(c, data["id"])
    require(item["state"] == "verified" and not _stale(c, item, _sources(c), _versions(data)),
            "only current verified knowledge may be shared")
    snapshot = {k: item[k] for k in ("id", "project", "module", "kind", "summary",
                                     "scope", "versions", "state")}
    snapshot.update(approved_by=actor, created=time.time(), share_id=uid())
    snapshot["checksum"] = _hash(snapshot)
    c.db.execute("INSERT INTO memory_shares VALUES (?,?,?,?,?)",
                 (snapshot["share_id"], item["id"], actor, snapshot["created"], encode(snapshot)))
    _history(c, item, "share", actor, snapshot["share_id"], [])
    return {"snapshot": snapshot}


def _import(c, data):
    names = normalize(c.root, data.get("paths"))
    require(names, "expected Markdown evidence files")
    imported, duplicates = [], []
    for name in names:
        require(name.lower().endswith(".md"), "expected Markdown evidence file")
        with _file(c, name).open(encoding="utf-8-sig") as stream:
            summary = stream.read(512).strip()
        item = _propose(c, dict(state="observed", summary=summary, source=name, evidence=[name],
                                actor=data.get("actor", "import"), module=data.get("module", "*"),
                                kind=data.get("kind", "fact"), versions=data.get("versions", {})))
        (duplicates if item.get("duplicate") else imported).append(item["id"])
    return dict(imported=imported, duplicates=duplicates)


def handle(c, action, data):
    if action == "source":
        return _register(c, data)
    if action == "sources":
        result = dict(sources=list(_sources(c).values()))
        if data.get("id"):
            result["versions"] = [json.loads(r[0]) for r in c.db.execute(
                "SELECT snapshot FROM document_versions WHERE source_id=? ORDER BY rowid", (data["id"],))]
        return result
    if action == "propose":
        return _propose(c, data)
    if action in ("verify", "invalidate"):
        return _review(c, action, data)
    if action == "history":
        _get(c, data["id"])
        entries = [dict(row) for row in c.db.execute(
            "SELECT * FROM memory_history WHERE memory_id=? ORDER BY rowid", (data["id"],))]
        for entry in entries:
            for key in ("evidence", "snapshot"):
                entry[key] = json.loads(entry[key])
        return dict(history=entries)
    if action == "share":
        return _share(c, data)
    if action == "import":
        return _import(c, data)
    if action == "search":
        if "snapshot" in data:
            snapshot = dict(data["snapshot"])
            checksum = snapshot.pop("checksum", None)
            require(_hash(snapshot) == checksum and snapshot["state"] == "verified",
                    "invalid shared snapshot")
            # This digest detects editing, not authenticity. Never elevate external data.
            snapshot.update(state="external_hint", read_only=True)
            return dict(memories=[snapshot] if _visible(snapshot, data) else [])
        return dict(memories=list(_search(c, data, _sources(c))))
    raise ValueError("unknown memory action")
