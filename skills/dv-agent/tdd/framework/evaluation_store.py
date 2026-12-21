"""Project-local evaluation ledger. Never open a production database for testing."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
from uuid import uuid4

TDD = Path(__file__).resolve().parents[1]
SKILLS = TDD.parents[1]
AGENTS = ("dv-agent", "dv-spec-plan", "dv-tb-env", "dv-stimulus", "dv-checker",
          "dv-coverage", "dv-assertion", "dv-sim-regression", "dv-debug", "dv-closure",
          "dv-report", "dv-issue-analysis", "dv-manager", "dv-toolchain", "dv-shared")
SCHEMA = """
CREATE TABLE identity(project TEXT PRIMARY KEY);
CREATE TABLE agent_versions(fingerprint TEXT, agent TEXT, revision TEXT, created REAL,
    PRIMARY KEY(fingerprint,agent,revision));
CREATE TABLE test_cases(fingerprint TEXT PRIMARY KEY, agent TEXT, case_id TEXT, source TEXT);
CREATE TABLE experiments(id TEXT PRIMARY KEY, created REAL, mode TEXT, config TEXT, state TEXT);
CREATE TABLE evaluation_runs(id TEXT PRIMARY KEY, experiment TEXT REFERENCES experiments(id),
    agent TEXT, fingerprint TEXT, case_hash TEXT REFERENCES test_cases(fingerprint),
    arm TEXT, repeat INTEGER, state TEXT, lease TEXT UNIQUE, reserved REAL, started REAL,
    receipt TEXT, UNIQUE(experiment,case_hash,arm,repeat));
CREATE TABLE case_results(run TEXT PRIMARY KEY REFERENCES evaluation_runs(id), data TEXT);
CREATE TABLE metrics(experiment TEXT, arm TEXT, values_json TEXT, PRIMARY KEY(experiment,arm));
CREATE TABLE baselines(name TEXT PRIMARY KEY, experiment TEXT REFERENCES experiments(id), created REAL);
CREATE TABLE feedback(id TEXT PRIMARY KEY, source TEXT, category TEXT, state TEXT, details TEXT);
CREATE TABLE improvements(id TEXT PRIMARY KEY, feedback_id TEXT REFERENCES feedback(id),
    before_id TEXT REFERENCES experiments(id), after_id TEXT REFERENCES experiments(id), details TEXT);
CREATE INDEX run_lookup ON evaluation_runs(experiment,state);
CREATE UNIQUE INDEX unique_receipt ON evaluation_runs(receipt) WHERE receipt IS NOT NULL;
"""


def uid():
    return uuid4().hex


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(encode(obj).encode("utf8")).hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def location(root):
    root = Path(root).resolve(strict=True)
    check(root != SKILLS and SKILLS not in root.parents,
          "use --root to select a project outside the installed skills")
    directory = root / ".dv-agent" / "evaluation"
    check(directory.resolve() == directory and not str(directory).startswith("\\\\"),
          "expected a local project evaluation directory")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _validate(db, root):
    check(db.execute("PRAGMA user_version").fetchone()[0] == 1, "unsupported evaluation schema")
    project = digest(os.path.normcase(str(Path(root).resolve())))
    check([r[0] for r in db.execute("SELECT project FROM identity")] == [project],
          "evaluation belongs to another project")


@contextmanager
def open_store(root, timeout=10):
    path = location(root) / "evaluation.db"
    check(not path.is_symlink(), "unsafe evaluation path")
    with closing(sqlite3.connect(path, timeout=timeout)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        # Apply migrations under the writer lock, including creation and version stamp.
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            check(not db.execute("SELECT 1 FROM sqlite_master").fetchone(), "unrecognized database")
            for sql in SCHEMA.split(";"):
                if sql.strip():
                    db.execute(sql)
            db.execute("INSERT INTO identity VALUES(?)", (digest(os.path.normcase(str(Path(root).resolve()))),))
            db.execute("PRAGMA user_version=1")
        _validate(db, root)
        with db:
            yield db


def backup(root):
    directory = location(root)
    name = "evaluation-" + uid() + ".sqlite"
    source = directory / "evaluation.db"
    check(source.is_file() and not source.is_symlink(), "missing ledger")
    with closing(sqlite3.connect(source)) as db, closing(sqlite3.connect(directory / name)) as dest:
        _validate(db, root)
        db.backup(dest)
        _validate(dest, root)
        check(dest.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "corrupt snapshot")
    return str(directory / name)


def restore(root, snap):
    source = Path(snap).resolve(strict=True)
    target = location(root) / "evaluation.db"
    check(source != target and not target.is_symlink(), "invalid restore target")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        _validate(db, root)
        check(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
              and not db.execute("PRAGMA foreign_key_check").fetchone(), "corrupt snapshot")
        if target.exists():
            with closing(sqlite3.connect(target)) as old:
                _validate(old, root)
                check(not old.execute("SELECT 1 FROM evaluation_runs WHERE state='running'").fetchone(),
                      "finish or reconcile in-flight work before restore")
            backup(root)
        with closing(sqlite3.connect(target)) as dest:
            db.backup(dest)
            _validate(dest, root)
            # Old reservations must be reconciled; restoring cannot authorize a new spend.
            with dest:
                dest.execute("UPDATE experiments SET state='restored' WHERE mode='benchmark' AND state!='complete'")
    return str(target)


def revision():
    if (SKILLS.parent / ".git").exists():
        try:
            return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SKILLS.parent,
                                           stderr=subprocess.DEVNULL, timeout=5, text=True).strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return "installed"


def version(db, agent, rev, skills=SKILLS):
    check(agent in AGENTS, "unknown agent")
    base = skills / agent
    check((base / "SKILL.md").is_file(), "missing skill: " + agent)
    sha = hashlib.sha256()
    for f in sorted(base.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix not in (".pyc", ".pyo"):
            sha.update(f.relative_to(base).as_posix().encode())
            sha.update(hashlib.sha256(f.read_bytes()).digest())
    key = sha.hexdigest()
    db.execute("INSERT OR IGNORE INTO agent_versions VALUES(?,?,?,?)", (key, agent, rev, time.time()))
    return key


def register(db, exp, agent, fingerprint, case, source, arm="offline", repeat=0):
    case_hash = digest([agent, case, source])
    run = uid()
    db.execute("INSERT OR IGNORE INTO test_cases VALUES(?,?,?,?)",
               (case_hash, agent, case["id"], source))
    db.execute("INSERT INTO evaluation_runs VALUES(?,?,?,?,?,?,?,'pending',NULL,0,NULL,NULL)",
               (run, exp, agent, fingerprint, case_hash, arm, repeat))
    return run


def save(db, run, row, receipt=None):
    db.execute("INSERT INTO case_results VALUES(?,?)", (run, encode(row)))
    db.execute("UPDATE evaluation_runs SET state='done',receipt=? WHERE id=?", (receipt, run))


def experiment(db, key):
    row = db.execute("SELECT * FROM experiments WHERE id=?", (key,)).fetchone()
    check(row, "experiment not found")
    return dict(dict(row), config=json.loads(row["config"]))


def results(db, key, arm=None):
    return [dict(json.loads(r["data"]), run=r["id"], arm=r["arm"], repeat=r["repeat"],
                 fingerprint=r["fingerprint"]) for r in db.execute(
        """SELECT r.*,c.data FROM evaluation_runs r JOIN case_results c ON c.run=r.id
           WHERE experiment=? AND (? IS NULL OR arm=?) ORDER BY r.rowid""", (key, arm, arm))]
