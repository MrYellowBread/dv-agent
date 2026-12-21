"""Ticket ledger regressions with real SQLite transactions and a simulated host."""
import sqlite3
import sys
import unittest
from pathlib import Path

from tests.helpers import REPO_ROOT, temp_dir

sys.path.insert(0, str(REPO_ROOT / "skills/dv-agent/scripts"))
import issue_store


class TicketTests(unittest.TestCase):
    def setUp(self):
        tmp = temp_dir("issues-")
        self.root = Path(tmp.__enter__())
        self.addCleanup(tmp.__exit__)
        self.connect()
        self.payload = {k: k for k in issue_store.FIELDS}
        self.payload.update(source="jira", case_id="c1", evidence=["sim.log#1"])

    def connect(self):
        self.db = sqlite3.connect(str(self.root / "issues.db"))
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(issue_store.SCHEMA)

    def call(self, action, **kwargs):
        with self.db:
            return issue_store.handle(self.db, action, dict(kwargs, _project_id="p", _root=str(self.root)))

    def test_import_and_search(self):
        path = self.root / "tickets.csv"
        path.write_text("单号,标题,模块,状态\n12,stall,fifo,已关闭\n", "utf-8-sig")
        self.assertEqual(self.call("import", path=str(path))["inserted"], 1)
        self.assertEqual(self.call("import", path=str(path))["skipped"], 1)
        records = [dict(ticket_id="jira:12", title="other", source="jira")]
        self.assertEqual(self.call("import", records=records)["inserted"], 1)
        hit = self.call("search", query="FIFO stall")["tickets"][0]
        self.assertEqual((hit["ticket_id"], hit["status"]), ("12", "pending_retest"))
        self.assertEqual(self.call("search", external_id="12", source="jira")["tickets"][0]["ticket_id"], "jira:12")
        self.assertEqual(len(self.call("search", _limits={"matches": 1})["tickets"]), 1)

    def test_confirm_and_recheck(self):
        partial = self.call("draft", title="x")
        self.assertIn("evidence", partial["missing"])
        did = self.call("draft", **self.payload)["draft_id"]
        self.assertEqual(self.call("submit", draft_id=did, confirmed=True)["verdict"], "BLOCKED")
        self.assertEqual(self.call("submit", draft_id=did, _bug_verified=True)["verdict"], "REVIEW")
        self.call("import", records=[dict(id="1", title="TITLE!")])
        result = self.call("submit", draft_id=did, _bug_verified=True, confirmed=True)
        self.assertEqual(result["duplicates"][0]["ticket_id"], "1")
        self.assertEqual(result["state"], "draft")

    def test_interrupted_submit(self):
        did = self.call("draft", **self.payload)["draft_id"]
        args = dict(draft_id=did, _bug_verified=True, confirmed=True, connector="mcp")
        first = self.call("submit", **args)
        self.assertEqual(first["request"], "create")
        rid = first["request_id"]
        self.db.close()
        self.connect()
        with self.assertRaises(ValueError):
            self.call("sync", request_id=rid, not_found=True, evidence=["lookup"])
        self.assertEqual(self.call("submit", **args)["request"], "lookup")
        self.call("sync", request_id=rid, not_found=True, evidence=["lookup#1"])
        self.assertEqual(self.call("submit", **args)["request_id"], rid)
        ack = dict(request_id=rid, external_id="BUG-2")
        result = self.call("sync", **ack)
        self.assertEqual(result["_events"][0]["data"]["case_id"], "c1")
        self.assertEqual(self.call("sync", **ack)["ticket_id"], "jira:BUG-2")
        self.assertNotIn("request", self.call("submit", **args))
        self.assertEqual(len(self.call("search", case_id="c1")["tickets"]), 1)
        self.assertEqual(self.call("link", case_id="c1", ticket_id="jira:BUG-2")["added"], 0)
        self.assertEqual(self.call("history", draft_id=did)["events"][-1]["event"], "submitted")

    def test_export_retest_and_reopen(self):
        did = self.call("draft", **self.payload)["draft_id"]
        result = self.call("submit", draft_id=did, confirmed=True, _bug_verified=True)
        self.assertTrue(Path(result["path"]).exists())
        tid = self.call("sync", request_id=result["request_id"], external_id="1")["ticket_id"]
        args = dict(ticket_id=tid, status="closed", fix_version="r1")
        self.assertEqual(self.call("sync", **args)["verdict"], "BLOCKED")
        retest = dict(in_build=True, original_scenario=True, passed=True, evidence=["r1.log"], checks_valid=True)
        self.assertEqual(self.call("sync", **args, retest=retest)["status"], "closed")
        self.assertEqual(self.call("sync", ticket_id=tid, status="reopened")["status"], "open")
        self.assertEqual(self.call("sync", **args)["status"], "pending_retest")

    def test_share(self):
        self.call("import", records=[dict(id="1", description="private")])
        with self.assertRaises(ValueError):
            self.call("share", ticket_ids=["1"], confirmed=True)
        self.call("review", ticket_id="1", reviewer="owner", analysis=dict(module="FIFO"), confirmed=True)
        with self.assertRaises(ValueError):
            self.call("share", ticket_ids=["1"])
        path = self.call("share", ticket_ids=["1"], confirmed=True)["path"]
        self.assertNotIn("private", Path(path).read_text("utf-8"))
        self.assertEqual(len(self.call("search", shared_path=path, query="fifo")["tickets"]), 1)
        self.assertEqual(len(self.call("search")["tickets"]), 1)
        self.call("import", records=[dict(id="1", description="changed")])
        with self.assertRaises(ValueError):
            self.call("share", ticket_ids=["1"], confirmed=True)
        self.call("review", ticket_id="1", reviewer="owner", analysis=dict(module="FIFO"), confirmed=True)
        self.assertEqual(self.call("share", ticket_ids=["1"], confirmed=True)["count"], 1)
