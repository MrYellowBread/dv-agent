"""Exercise the public local controller across process-sized calls. No EDA or ticket service."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/scripts"))
import orchestrate


CAUSE = "write enable suppressed during simultaneous read at full"
EVIDENCE = ["sim.log:2", "trace.txt:1", "fifo.sv:1"]
APPROVAL = dict(confirmed=True, actor="lead", reason="verified against FIFO section 3")


class WorkflowTests(unittest.TestCase):
    def call(self, group, action, **fields):
        return orchestrate.run(self.root, group, action, fields)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "fifo"
        self.root.mkdir()
        files = {
            "spec.md": "# 3\nFull FIFO accepts a write when a read succeeds on the same cycle.",
            "fifo.sv": "assign wr_en = wr && !full;",
            "sim.log": "fifo_full_rw seed=1007 sim-a\nUVM_ERROR @ 10ns [scb] DATA_LOSS expected=7",
            "trace.txt": "10ns full=1 rd=1 wr=1 wr_en=0 checker=1 assertion_attempts=1",
        }
        for path, text in files.items():
            (self.root / path).write_text(text, encoding="utf8")
        self.call("project", "init", mode="autonomous", goal="verify full + read/write",
                  data_dir=str(Path(temp.name) / "state"))
        self.call("memory", "source", id="fifo", kind="local", version="1",
                  location="spec.md", sections=["3"])
        self.event = dict(test="fifo_full_rw", seed=1007, high_risk=True, module="fifo",
                          scenario="full", log_path="sim.log", signature="DATA_LOSS")
        run = self.call("error", "ingest", run_id="nightly-1", events=[self.event],
                        environment=dict(rtl="a", tb="t1", built_rtl="a", artifact="sim-a",
                                         runtime_artifact="sim-a", files=["fifo.sv"]))
        self.oid = run["occurrence_id"]
        self.assertEqual(run["inserted"], 1)
        self.assertEqual(self.call("error", "queue")["groups"][0]["priority"], "P0")
        tasks = self.call("task", "next", host_slots=3)["dispatch"]
        self.assertEqual(len(tasks), 2)
        pair = {item["spec"]["independent"]: item for item in tasks}
        self.history, self.blind = pair[False], pair[True]
        self.assertNotEqual(self.history["lease"], self.blind["lease"])
        for item in tasks:
            self.assertEqual(item["spec"]["skill"], "dv-debug")
            self.assertEqual(item["context"]["occurrence_id"], self.oid)
            self.assertEqual(item["context"]["event"]["first_error_line"], 2)
        self.assertIn("matches", self.history["context"])
        self.assertNotIn("matches", self.blind["context"])
        self.assertFalse(self.blind["context"]["memories"])

    def complete(self, item, actor, cause=CAUSE):
        result = self.call("task", "report", id=item["spec"]["id"], lease=item["lease"],
                           status="done", actor=actor, summary=actor + " found " + cause,
                           root_cause=cause, evidence=EVIDENCE)
        self.assertEqual(result["state"], "done")

    def investigate(self, **overrides):
        fields = dict(occurrence_id=self.oid, task_id=self.history["spec"]["id"],
                      review_task_id=self.blind["spec"]["id"], root_cause=CAUSE,
                      spec_ref="fifo#3", rtl="fifo.sv:1", evidence=EVIDENCE, confirmed=True,
                      recommendation="allow full write on simultaneous successful read",
                      tb_excluded=True, reproduced=True, triggered=True, checker_executed=True,
                      assertions_nonvacuous=True, history_checked=True, environment_checked=True)
        return self.call("error", "investigate", **dict(fields, **overrides))

    def draft(self, cid):
        result = self.call("issue", "draft", case_id=cid, root_cause=CAUSE,
                           title="FIFO drops simultaneous full write", module="fifo",
                           severity="high", impact="data loss", spec="fifo#3",
                           steps=["fifo_full_rw seed=1007"], actual="wr_en=0",
                           expected="wr_en=1", rtl="fifo.sv:1", evidence=EVIDENCE,
                           signature="DATA_LOSS")
        self.assertFalse(result["missing"])
        return result["draft_id"]

    def test_confirm_export_receipt_and_restore_replay(self):
        self.complete(self.history, "analyst")
        self.complete(self.blind, "reviewer")
        confirmed = self.investigate()
        self.assertEqual(confirmed["status"], "confirmed")
        cid = confirmed["case_id"]
        did = self.draft(cid)
        self.assertEqual(self.call("issue", "submit", draft_id=did)["verdict"], "REVIEW")
        request = self.call("issue", "submit", draft_id=did, **APPROVAL)
        self.assertEqual(request["request"], "export")
        written = json.loads(Path(request["path"]).read_text(encoding="utf8"))
        self.assertEqual(written["request_id"], request["request_id"])
        self.assertEqual(written["payload"]["case_id"], cid)
        retry = self.call("issue", "submit", draft_id=did, **APPROVAL)
        self.assertEqual(retry["request"], "lookup")
        backup = self.call("project", "backup", kind="error")
        self.assertFalse(self.call("error", "trace", case_id=cid)["issue_links"])
        ack = dict(request_id=request["request_id"], external_id="BUG-1024")
        self.assertEqual(self.call("issue", "sync", **ack)["state"], "submitted")
        self.assertEqual(self.call("issue", "sync", **ack)["ticket_id"], "BUG-1024")
        # A claimed fix on the issue alone cannot substitute for a recorded G10 retest.
        blocked = self.call("issue", "sync", ticket_id="BUG-1024", status="closed", fix_version="b",
                            retest=dict(in_build=True, original_scenario=True, passed=True,
                                        checks_valid=True, evidence=EVIDENCE))
        self.assertEqual(blocked["status"], "pending_retest")
        # The restored error ledger predates the receipt. The issue ledger must
        # replay both the link and the later fix status in the original order.
        self.call("project", "restore", kind="error", backup_id=backup["backup_id"], **APPROVAL)
        for _ in range(2):
            self.call("project", "resume")
            links = self.call("error", "trace", case_id=cid)["issue_links"]
            self.assertEqual(len(links), 1)
            self.assertEqual(links[0]["ticket_id"], "BUG-1024")
            self.assertEqual(links[0]["fix_version"], "b")
            self.assertEqual(links[0]["status"], "pending_retest")
        self.assertEqual(len(self.call("issue", "search", case_id=cid)["tickets"]), 1)
        self.assertNotIn("request", self.call("issue", "submit", draft_id=did, **APPROVAL))
        self.assertEqual(self.call("project", "replay")["outbox"], dict(delivered=0, pending=[]))
        fresh = self.call("error", "ingest", run_id="nightly-2", events=[self.event])
        hits = list(fresh["related_tickets"].values())
        self.assertEqual(hits[0][0]["ticket_id"], "BUG-1024")
        rerun = self.call("task", "next", host_slots=3)["dispatch"]
        contexts = {item["spec"]["independent"]: item["context"] for item in rerun}
        self.assertEqual(contexts[False]["matches"][0]["root_cause"], CAUSE)
        self.assertNotIn(CAUSE, json.dumps(contexts[True]))

    def test_reject_unfinished_or_invalid_proof(self):
        self.complete(self.history, "analyst")
        with self.assertRaises(ValueError):
            self.investigate(independent_review=CAUSE, reviewer="reviewer")
        self.complete(self.blind, "reviewer")
        for invalid in [dict(review_task_id=self.history["spec"]["id"]),
                        dict(root_cause="different cause"), dict(checker_executed=False),
                        dict(assertions_nonvacuous=False), dict(evidence=[]),
                        dict(spec_ref="fifo#missing"), dict(rtl="fifo.sv:999")]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.investigate(**invalid)
        self.assertEqual(self.call("error", "queue")["pending"], 1)
        (self.root / "spec.md").write_text("changed after review", encoding="utf8")
        with self.assertRaises(ValueError):
            self.investigate()

    def test_disagreement_cannot_submit(self):
        self.complete(self.history, "analyst")
        self.complete(self.blind, "reviewer", cause="checker sampled the wrong clock edge")
        disputed = self.investigate(independent_review=CAUSE)
        self.assertEqual(disputed["status"], "disputed")
        draft = self.draft(disputed["case_id"])
        result = self.call("issue", "submit", draft_id=draft, **APPROVAL)
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertNotIn("request", result)
        self.assertFalse(self.call("issue", "search", case_id=disputed["case_id"])["tickets"])

    def test_reject_replaced_evidence_before_confirmation(self):
        self.complete(self.history, "analyst")
        self.complete(self.blind, "reviewer")
        (self.root / "sim.log").write_text("replacement\nmisleadingly similar failure\n", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "changed task evidence"):
            self.investigate()

    def test_later_run_automatically_compares_advice_and_requests_review(self):
        self.complete(self.history, "analyst")
        self.complete(self.blind, "reviewer")
        self.investigate(target_files=["fifo.sv"])
        (self.root / "fifo.sv").write_text("assign wr_en = wr && (!full || rd);", encoding="utf8")
        fresh = self.call("error", "ingest", run_id="next",
                          events=[dict(self.event, high_risk=False, recommendation="historical-advice")],
                          environment=dict(rtl="b", built_rtl="b", artifact="sim-b",
                                           runtime_artifact="sim-a", files=["fifo.sv"]))
        checks, = fresh["change_checks"].values()
        self.assertEqual(checks[0]["decision"], "old_artifact")
        first, = self.call("task", "next")["dispatch"]
        self.assertFalse(first["spec"]["independent"])
        self.complete(first, "analyst")
        second, = self.call("task", "next")["dispatch"]
        self.assertTrue(second["spec"]["independent"])
        self.assertNotIn("historical-advice", json.dumps(second))

    def test_retest_is_specific_to_the_version_that_ran(self):
        self.complete(self.history, "analyst")
        self.complete(self.blind, "reviewer")
        cid = self.investigate(target_files=["fifo.sv"])["case_id"]
        did = self.draft(cid)
        request = self.call("issue", "submit", draft_id=did, connector="local-mock", **APPROVAL)
        self.call("issue", "sync", request_id=request["request_id"], external_id="BUG-7")
        (self.root / "fifo.sv").write_text("assign wr_en = wr && (!full || rd);", encoding="utf8")
        (self.root / "pass.log").write_text("1007: checker PASS", encoding="utf8")
        args = dict(case_id=cid, run_id="fixed-b", test=self.event["test"], seed=1007,
                    scenario="full", result="PASS", independent_review=CAUSE, triggered=True,
                    checker_executed=True, assertions_nonvacuous=True,
                    environment=dict(rtl="b", built_rtl="b", artifact="sim-b",
                                     runtime_artifact="sim-b", files=["fifo.sv"]))
        with self.assertRaises(ValueError):
            self.call("error", "retest", **args, evidence=["missing.log"])
        verified = self.call("error", "retest", **args, evidence=["pass.log:1"])
        self.assertTrue(verified["verified"])
        close = dict(ticket_id="BUG-7", status="closed", retest=dict(in_build=True, original_scenario=True,
                     passed=True, checks_valid=True, evidence=["pass.log:1"]))
        self.assertEqual(self.call("issue", "sync", **close, fix_version="c")["status"], "pending_retest")
        self.assertEqual(self.call("issue", "sync", **close, fix_version="b")["status"], "closed")

    def test_spec_changed_after_confirmation(self):
        self.complete(self.history, "analyst")
        self.complete(self.blind, "reviewer")
        did = self.draft(self.investigate()["case_id"])
        (self.root / "spec.md").write_text("section 3 withdrawn", encoding="utf8")
        self.assertEqual(self.call("issue", "submit", draft_id=did, **APPROVAL)["verdict"], "BLOCKED")
