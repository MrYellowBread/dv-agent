"""Local controller storage. One short-lived process owns a project at a time."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager, ExitStack, closing
from pathlib import Path

from resource_manager import checked_path


FILES = {"project": "project.db", "issue": "issues.db", "error": "regression_errors.db"}
VERSION = 1
DEFAULTS = dict(agents=3, simulations=1, tasks=24, runs=12, analysis_rounds=3,
                matches=5, context_tokens=4000, retries=1, no_progress=2,
                seconds=7200, warning_usd=60, max_usd=100, reserve_usd=2)
SCHEMA = """
CREATE TABLE projects(id TEXT PRIMARY KEY, root TEXT, goal TEXT, mode TEXT, limits TEXT,
    session TEXT, started REAL, stopped TEXT, stagnant INTEGER DEFAULT 0);
CREATE TABLE modules(id TEXT PRIMARY KEY, details TEXT);
CREATE TABLE verification_items(id TEXT PRIMARY KEY, module TEXT, details TEXT, state TEXT, evidence TEXT);
CREATE TABLE tasks(id TEXT PRIMARY KEY, spec TEXT, state TEXT, priority INTEGER, created REAL,
    attempt INTEGER DEFAULT 0, lease TEXT, session TEXT, started REAL, result TEXT, reason TEXT,
    job TEXT, serial INTEGER DEFAULT 0);
CREATE TABLE checkpoints(id TEXT PRIMARY KEY, session TEXT, created REAL, reason TEXT, snapshot TEXT);
CREATE TABLE hypotheses(id TEXT PRIMARY KEY, module TEXT, case_id TEXT, state TEXT, details TEXT,
    task_id TEXT, created REAL);
CREATE TABLE decisions(id TEXT PRIMARY KEY, subject TEXT, actor TEXT, reason TEXT, created REAL);
CREATE TABLE resource_usage(lease TEXT PRIMARY KEY, session TEXT, task_id TEXT, reserved REAL,
    actual REAL, estimated INTEGER, tokens INTEGER, simulation INTEGER, started REAL, finished REAL);
CREATE TABLE events(id TEXT PRIMARY KEY, session TEXT, created REAL, actor TEXT, subject TEXT,
    action TEXT, gate TEXT, verdict TEXT, details TEXT);
CREATE INDEX event_subject ON events(subject,created);
"""
COMMON = """
CREATE TABLE identity(project TEXT, kind TEXT);
CREATE TABLE outbox(id TEXT PRIMARY KEY, target TEXT, action TEXT, payload TEXT,
                    created REAL, delivered REAL);
CREATE TABLE receipts(id TEXT PRIMARY KEY, consumed REAL);
"""


def uid():
    return uuid.uuid4().hex


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


@contextmanager
def exclusive(path):
    """Advisory local lock also covers backup/restore and artifact publication."""
    with path.open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        yield  # closing releases locks even on exceptions


def validate(db, project, kind):
    require(db.execute("PRAGMA user_version").fetchone()[0] == VERSION, "unsupported database version")
    rows = db.execute("SELECT project,kind FROM identity").fetchall()
    require(len(rows) == 1 and tuple(rows[0]) == (project, kind), "wrong database or project")


def check_backup(db, project, kind):
    validate(db, project, kind)
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and
            db.execute("PRAGMA foreign_key_check").fetchone() is None, "bad backup")


def migrate(db, project, kind):
    import memory_manager
    import issue_store
    import error_store
    # Each migration and its version stamp commit together, including initial creation.
    schemas = dict(project=SCHEMA + memory_manager.SCHEMA,
                   issue=issue_store.SCHEMA, error=error_store.SCHEMA)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        db.executescript("BEGIN IMMEDIATE;\n" + COMMON + schemas[kind])
        db.execute("INSERT INTO identity VALUES (?,?)", (project, kind))
        db.execute("PRAGMA user_version=1")
        db.commit()
    validate(db, project, kind)


def enqueue(db, target, action, data):
    event_id = uid()
    db.execute("INSERT INTO outbox VALUES (?,?,?,?,?,NULL)",
               (event_id, target, action, encode(data), time.time()))
    return event_id


def replay(stores, deliver):
    """Destination commits before acknowledgement. A crash here only repeats the receipt check."""
    count, pending = 0, []
    for source, src in stores.items():
        for row in src.execute("SELECT * FROM outbox WHERE delivered IS NULL ORDER BY rowid").fetchall():
            dst = stores[row["target"]]
            try:
                with dst:
                    if dst.execute("INSERT OR IGNORE INTO receipts VALUES (?,?)",
                                   (row["id"], time.time())).rowcount:
                        deliver(row["target"], row["action"], json.loads(row["payload"]))
                with src:
                    src.execute("UPDATE outbox SET delivered=? WHERE id=?", (time.time(), row["id"]))
                count += 1
            except (sqlite3.Error, ValueError, OSError, KeyError) as exc:
                pending.append(dict(source=source, id=row["id"], error=str(exc)))
    return {"delivered": count, "pending": pending}


def local_home():
    home = os.getenv("DV_AGENT_HOME") or os.getenv("LOCALAPPDATA") or os.getenv("XDG_STATE_HOME")
    return (Path(home) if home else Path.home() / ".local" / "state") / "dv-agent"


class Controller:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        require(self.root.is_dir(), "expected project root")
        self.pointer = checked_path(self.root, ".dv-agent/controller.json")

    @contextmanager
    def open(self, init=None, restore=None):
        if init is not None:
            self.pointer.parent.mkdir(exist_ok=True)
        require(self.pointer.parent.is_dir(), "run project init first")
        # Atomic creation avoids concurrent initializers selecting different identities.
        creating = not self.pointer.exists()
        if creating:
            require(init is not None, "run project init first")
            project = uid()
            directory = (Path(init.get("data_dir") or local_home()).expanduser() / project).resolve()
            require(not str(directory).startswith("\\\\"), "use local disk for SQLite")
            with self.pointer.open("x", encoding="utf8") as f:
                f.write(encode(dict(project=project, root=str(self.root), directory=str(directory))))
        info = json.loads(self.pointer.read_text(encoding="utf8"))
        self.id = info["project"]
        self.directory = Path(info["directory"])
        require(Path(info["root"]) == self.root and self.directory.name == self.id
                and uuid.UUID(hex=self.id).hex == self.id and self.directory.is_absolute(),
                "workspace identity mismatch; do not reuse a copied project pointer")
        if creating:
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with exclusive(self.directory / "controller.lock"), ExitStack() as stack:
            fresh = creating and not (self.directory / "initialized").exists()
            if restore is not None:
                self.restore(restore)
            self.stores = {}
            for kind, name in FILES.items():
                path = self.directory / name
                require(fresh or path.is_file(), "missing " + name + "; restore from backup")
                db = stack.enter_context(closing(sqlite3.connect(path, timeout=5)))
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                if fresh or db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                    require(fresh or db.execute("PRAGMA user_version").fetchone()[0] > 0,
                            "empty database; restore from backup")
                    migrate(db, self.id, kind)
                validate(db, self.id, kind)
                self.stores[kind] = db
            self.db = self.stores["project"]
            if fresh:
                with self.db:
                    self.db.execute("INSERT OR IGNORE INTO projects VALUES (?,?,?,?,?,?,?,?,0)",
                                    (self.id, str(self.root), init.get("goal", ""), "auto",
                                     encode(DEFAULTS), uid(), time.time(), ""))
                (self.directory / "initialized").touch()
            require(self.project()["root"] == str(self.root), "project root mismatch")
            if restore is not None:
                for source in self.stores.values():
                    with source:
                        source.execute("UPDATE outbox SET delivered=NULL WHERE target=?", (restore["kind"],))
            yield self

    def project(self):
        return dict(self.db.execute("SELECT * FROM projects WHERE id=?", (self.id,)).fetchone())

    def limits(self):
        return {**DEFAULTS, **json.loads(self.project()["limits"])}

    def _submission(self, row):
        # Outside the three rewindable ledgers. Never copy evidence or draft text here.
        key = hashlib.sha256(encode([self.id, row["case_id"] or row["draft_id"]]).encode()).hexdigest()
        path = self.directory / "submissions" / (key + ".json")
        saved = json.loads(path.read_text("utf8")) if path.exists() else None
        if saved is not None:
            require(saved["draft_id"] == row["draft_id"], "another draft already sent for this case")
            require(not row["request_id"] or saved["request_id"] == row["request_id"],
                    "conflicting submission request")
        return path, saved

    def prepare_issue(self, action, data):
        """An older draft must look up any request already released to the host."""
        if action != "submit":
            return
        db = self.stores["issue"]
        row = db.execute("SELECT * FROM ticket_drafts WHERE draft_id=?",
                         (str(data["draft_id"]).strip(),)).fetchone()
        if row:
            _, saved = self._submission(row)
            if saved and row["state"] in ("draft", "retry"):
                db.execute("UPDATE ticket_drafts SET state='pending',request_id=?,connector=? WHERE draft_id=?",
                           (saved["request_id"], saved["connector"], row["draft_id"]))

    def protect_issue(self, action, data, result):
        """Persist before returning create/export. An interrupted commit forces lookup."""
        if action not in ("submit", "sync"):
            return
        rid = data.get("request_id") if action == "sync" else result.get("request_id")
        if not rid:
            return
        row = self.stores["issue"].execute("SELECT * FROM ticket_drafts WHERE request_id=?",
                                           (rid.strip(),)).fetchone()
        self._remember_request(row)

    def _remember_request(self, row):
        path, saved = self._submission(row)
        if saved and saved["ticket_id"]:
            require(row["state"] != "retry" and row["ticket_id"] in (None, saved["ticket_id"]),
                    "conflicting receipt for previously submitted request")
            return
        if row["state"] == "retry":
            # The ledger accepted a lookup with explicit external not-found evidence.
            path.unlink(missing_ok=True)
            return
        record = {key: row[key] for key in ("draft_id", "request_id", "connector", "ticket_id")}
        if saved == record:
            return
        path.parent.mkdir(exist_ok=True, mode=0o700)
        temp = path.with_suffix("." + uid() + ".tmp")
        with temp.open("x", encoding="utf8") as stream:
            stream.write(encode(record))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)

    def _retain_sent_drafts(self, target, dest):
        # Older backups can predate the draft itself. Retain just the originating
        # payload for lookup, without merging unrelated issue history or labels.
        try:
            with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as live:
                live.row_factory = sqlite3.Row
                validate(live, self.id, "issue")
                rows = live.execute("SELECT * FROM ticket_drafts WHERE state IN ('pending','submitted')").fetchall()
        except (sqlite3.DatabaseError, ValueError):
            return  # Never import drafts from a damaged or foreign live ledger.
        for row in rows:
            self._remember_request(row)
            dest.execute("""INSERT OR IGNORE INTO ticket_drafts
                (draft_id,case_id,payload,state,request_id,connector) VALUES(?,?,?,'pending',?,?)""",
                tuple(row[k] for k in ("draft_id", "case_id", "payload", "request_id", "connector")))

    def work(self, lease):
        require(uid_valid(lease), "invalid attempt")
        return checked_path(self.root, ".dv-agent/work/" + lease, directory=True)

    def integrity(self):
        return {kind: [r[0] for r in db.execute("PRAGMA integrity_check")] +
                [list(r) for r in db.execute("PRAGMA foreign_key_check")] for kind, db in self.stores.items()}

    def backup(self, kind=None):
        folder = self.directory / "backups" / uid()
        folder.mkdir(parents=True)
        files = {}
        for key in ([kind] if kind else FILES):
            path = folder / FILES[key]
            with closing(sqlite3.connect(path)) as dest:
                self.stores[key].backup(dest)
                check_backup(dest, self.id, key)
            files[key] = digest(path)
        (folder / "hashes.json").write_text(encode(files), encoding="utf8")
        return dict(backup_id=folder.name, directory=str(folder), files=files)

    def restore(self, data):
        kind, backup = data["kind"], data["backup_id"]
        require(uid_valid(backup) and data.get("confirmed") is True, "confirm restore and name a backup")
        if (self.directory / FILES["project"]).is_file():
            with closing(sqlite3.connect(self.directory / FILES["project"])) as db:
                try:
                    active = db.execute("SELECT 1 FROM tasks WHERE state IN ('running','uncertain','canceling')").fetchone()
                except sqlite3.DatabaseError:
                    require(kind == "project" and data.get("jobs_reconciled") is True, "reconcile jobs first")
                else:
                    require(not active, "reconcile active jobs first")
        folder = self.directory / "backups" / backup
        source = folder / FILES[kind]
        hashes = json.loads((folder / "hashes.json").read_text(encoding="utf8"))
        require(digest(source) == hashes[kind], "backup checksum mismatch")
        target = self.directory / FILES[kind]
        require(not any(Path(str(target) + suffix).exists() for suffix in ("-wal", "-journal", "-shm")),
                "recover live database journal before restoring")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
            check_backup(db, self.id, kind)
            if kind == "project":
                project = db.execute("SELECT root FROM projects WHERE id=?", (self.id,)).fetchone()
                require(project and project[0] == str(self.root), "backup project root mismatch")
            temp = self.directory / (uid() + ".tmp")
            with closing(sqlite3.connect(temp)) as dest:
                db.backup(dest)
                if kind == "issue" and target.is_file():
                    self._retain_sent_drafts(target, dest)
                    dest.commit()
                if kind == "project":
                    dest.execute("UPDATE tasks SET state='uncertain' WHERE state IN ('running','canceling')")
                    dest.execute("UPDATE projects SET stopped='restored'")
                    dest.commit()
        if target.exists():
            import shutil
            shutil.copy2(target, target.with_suffix(".pre-restore-" + uid()))
        os.replace(temp, target)


def uid_valid(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)
