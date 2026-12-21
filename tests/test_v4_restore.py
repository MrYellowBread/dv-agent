"""Exercise restore with local SQLite ledgers. Connector requests are only inspected."""
import json
import hashlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/scripts"))
import gate_manager
import memory_manager
import orchestrate
from project_store import Controller


class RestoreTests(unittest.TestCase):
    def call(self, group, action, **data):
        return orchestrate.run(self.root, group, action, data)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = Path(self.call("project", "init", data_dir=temp.name)["directory"])
        (self.root / "rtl.sv").write_text("assign valid = 0;")
        self.call("memory", "source", id="spec", kind="kb", version="1", location="kb:io", sections=["1"])
        self.payload = dict(case_id="case", root_cause="constant", title="valid always low",
                            severity="high", module="io", impact="stall", expected="1", actual="0",
                            steps=["run"], spec="spec#1", rtl="rtl.sv:1", evidence=["rtl.sv:1"])
        with Controller(self.root).open() as c, c.db, c.stores["error"]:
            # Minimal confirmed case, so an unprotected rollback would authorize another create.
            c.stores["error"].execute("INSERT INTO error_cases VALUES ('case','constant','confirmed')")
            gate_manager.remember_case(c, dict(investigation_key="i", case_id="case", status="confirmed",
                root_cause="constant", source_ids=["spec"], source_versions=gate_manager.versions(c, ["spec"]),
                proof=memory_manager.proof(c, ["spec#1", "rtl.sv:1"])))

    def submit(self, draft):
        return self.call("issue", "submit", draft_id=draft, confirmed=True, connector="mcp")

    def restore(self, backup, kind="issue"):
        self.call("project", "restore", backup_id=backup["backup_id"], kind=kind, confirmed=True)

    def test_known_receipt_survives_all_ledgers_rewinding(self):
        did = self.call("issue", "draft", **self.payload)["draft_id"]
        backup = self.call("project", "backup")
        request = self.submit(did)
        self.assertEqual(request["request"], "create")
        rid = request["request_id"]
        self.call("issue", "sync", request_id=rid, external_id="BUG-1")
        for kind in ("project", "error", "issue"):
            self.restore(backup, kind)
        recovered = self.submit(did)
        self.assertEqual((recovered["request"], recovered["request_id"]), ("lookup", rid))
        with self.assertRaises(ValueError):
            self.call("issue", "sync", request_id=rid, not_found=True, evidence=["lookup"])
        with self.assertRaises(ValueError):
            self.call("issue", "sync", request_id=rid, external_id="BUG-2")
        self.call("issue", "sync", request_id=rid, external_id="BUG-1")
        self.assertEqual(self.submit(did)["ticket_id"], "BUG-1")
        self.assertEqual(self.call("project", "check")["verdict"], "PASS")
        marker, = (self.directory / "submissions").glob("*.json")
        self.assertEqual(set(json.loads(marker.read_text("utf8"))),
                         {"request_id", "draft_id", "connector", "ticket_id"})

    def test_backup_predates_pending_draft(self):
        backup = self.call("project", "backup", kind="issue")
        did = self.call("issue", "draft", **self.payload)["draft_id"]
        rid = self.submit(did)["request_id"]
        self.restore(backup)
        self.assertEqual(self.call("issue", "search", draft_id=did)["payload"]["title"], self.payload["title"])
        self.assertEqual(self.submit(did)["request"], "lookup")
        self.call("issue", "sync", request_id=rid, not_found=True, evidence=["lookup"])
        retry = self.submit(did)
        self.assertEqual((retry["request"], retry["request_id"]), ("create", rid))

    def test_missing_live_issue_database(self):
        did = self.call("issue", "draft", **self.payload)["draft_id"]
        backup = self.call("project", "backup", kind="issue")
        self.submit(did)
        (self.directory / "initialized").unlink()
        (self.directory / "issues.db").unlink()
        with self.assertRaises(ValueError):
            self.call("project", "init")
        self.restore(backup)
        changed = self.call("issue", "draft", **dict(self.payload, title="another title"))["draft_id"]
        with self.assertRaises(ValueError):
            self.submit(changed)
        self.assertEqual(self.submit(did)["request"], "lookup")

    def test_empty_issue_ledger_requires_restore(self):
        backup = self.call("project", "backup", kind="issue")
        (self.directory / "issues.db").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "empty database"):
            self.call("project", "init")
        self.restore(backup)
        self.assertEqual(self.call("project", "check")["verdict"], "PASS")

    def test_backup_identity_checked_before_replacement(self):
        backup = self.call("project", "backup", kind="issue")
        folder = Path(backup["directory"])
        path = folder / "issues.db"
        db = sqlite3.connect(path)
        try:
            with db:
                db.execute("UPDATE identity SET project='foreign'")
        finally:
            db.close()
        hashes = {"issue": hashlib.sha256(path.read_bytes()).hexdigest()}
        (folder / "hashes.json").write_text(json.dumps(hashes))
        with self.assertRaisesRegex(ValueError, "wrong database or project"):
            self.restore(backup)
        self.assertEqual(self.call("project", "check")["verdict"], "PASS")

    def test_bad_backup_keeps_live_database(self):
        backup = self.call("project", "backup", kind="issue")
        did = self.call("issue", "draft", **self.payload)["draft_id"]
        (Path(backup["directory"]) / "issues.db").write_bytes(b"truncated")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.restore(backup)
        self.assertEqual(self.call("issue", "search", draft_id=did)["state"], "draft")
