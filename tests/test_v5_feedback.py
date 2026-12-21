"""Exercise observation and review on disposable V4 projects only."""
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from tests import test_v4_workflow as workflow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/tdd"))
from framework import evaluation_store, feedback


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, DV_AGENT_EVAL_DISABLED="0")
        env.start()
        self.addCleanup(env.stop)
        project = workflow.WorkflowTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        self.project = project
        self.root = project.root
        self.claim = dict(category="correction", summary="Replay full read/write with the same seed",
                          actor="analyst", module="fifo", evidence=["trace.txt:1"])
        self.review = dict(actor="lead", decision="verify", reason="Reviewed the simulation",
                           evidence=["sim.log:2"])

    def items(self):
        return feedback.action(self.root, "list", {})["feedback"]

    def test_observation_and_replay(self):
        project = self.project
        project.complete(project.history, "analyst")
        project.complete(project.blind, "reviewer")
        result = project.investigate(target_files=["fifo.sv"])
        project.investigate(target_files=["fifo.sv"])
        tasks = [r for r in self.items() if r["source"] == "task.report"]
        self.assertEqual(len(tasks), 2)
        self.assertIsNone(tasks[0]["details"]["cost_usd"])
        self.assertIsNone(tasks[0]["details"]["tokens"])
        self.assertNotIn("accuracy", tasks[0]["details"])
        candidates = [r for r in self.items() if r["state"] == "candidate"]
        self.assertEqual([r["category"] for r in candidates], ["confirmed_finding"])
        self.assertEqual(candidates[0]["details"]["actor"], "analyst")
        self.assertEqual(candidates[0]["details"]["case_id"], result["case_id"])
        self.assertNotIn("memory_id", candidates[0]["details"])
        with self.assertRaises(ValueError):
            feedback.action(self.root, "review", dict(self.review, id=tasks[0]["id"]))
        approved = feedback.action(self.root, "review", dict(self.review, id=candidates[0]["id"]))
        self.assertEqual(approved["state"], "verified")
        (self.root / "fifo.sv").write_text("assign wr_en = wr && !empty;", encoding="utf8")
        args = dict(case_id=result["case_id"], test=project.event["test"], seed=1007,
                    scenario="full", result="FAIL", evidence=["sim.log:2"],
                    environment=dict(rtl="b", built_rtl="b", artifact="sim-b",
                                     runtime_artifact="sim-b", files=["fifo.sv"]))
        project.call("error", "retest", run_id="no-trigger", triggered=False, **args)
        self.assertFalse(any(r["category"] == "ineffective_suggestion" for r in self.items()))
        for _ in range(2):
            project.call("error", "retest", run_id="replayed", triggered=True, **args)
        failures = [r for r in self.items() if r["category"] == "ineffective_suggestion"]
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["details"]["recommendation_id"], result["recommendation_id"])
        self.assertEqual(failures[0]["details"]["actor"], "analyst")
        self.assertEqual(failures[0]["details"]["module"], "fifo")
        with self.assertRaises(ValueError):
            feedback.action(self.root, "review", dict(self.review, id=failures[0]["id"], actor="analyst"))
        with evaluation_store.open_store(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM evaluation_runs").fetchone()[0], 0)

    def test_manual_review_and_memory_trace(self):
        item = feedback.action(self.root, "propose", self.claim)
        self.assertEqual(feedback.action(self.root, "propose", self.claim)["id"], item["id"])
        self.assertEqual(item["state"], "candidate")
        review = dict(self.review, id=item["id"])
        for change in (dict(actor=" ANALYST "), dict(evidence=["sim.log:9"]), dict(reason="")):
            with self.assertRaises(ValueError):
                feedback.action(self.root, "review", dict(review, **change))
        row = feedback.action(self.root, "review", review)
        self.assertEqual(row["state"], "verified")
        self.assertEqual(feedback.action(self.root, "review", review), row)
        memory = self.project.call("memory", "history", id=row["details"]["memory_id"])["history"]
        self.assertEqual([m["action"] for m in memory], ["propose", "verify"])
        self.assertEqual(memory[0]["actor"], "analyst")
        self.assertEqual(memory[1]["actor"], "lead")
        self.assertIn(item["id"], memory[0]["snapshot"]["source"])

    def test_failed_attempt_reports_only_supplied_usage(self):
        task = self.project.history
        self.project.call("task", "report", id=task["spec"]["id"], lease=task["lease"],
                          status="failed", reason="incomplete run", cost_usd=0.14, tokens=102)
        row, = self.items()
        self.assertEqual(row["state"], "observed")
        self.assertEqual(row["details"]["state"], "blocked")
        self.assertEqual(row["details"]["tokens"], 102)
        self.assertEqual(row["details"]["cost_usd"], 0.14)
        self.assertIsNone(row["details"]["outcome"])

    def test_blind_stale_and_rejected(self):
        for change in (dict(source="blind"), dict(blind=True), dict(category="benchmark"),
                       dict(evidence=["missing"]), dict(evidence=[])):
            with self.assertRaises(ValueError):
                feedback.action(self.root, "propose", dict(self.claim, **change))
        item = feedback.action(self.root, "propose", self.claim)
        (self.root / "trace.txt").write_text("trace changed", encoding="utf8")
        with self.assertRaises(ValueError):
            feedback.action(self.root, "review", dict(self.review, id=item["id"]))
        row = feedback.action(self.root, "review", dict(id=item["id"], decision="reject",
                                                      actor="lead", reason="Replaced trace"))
        self.assertEqual(row["state"], "rejected")
        self.assertNotIn("memory_id", row["details"])
        with self.assertRaises(ValueError):
            feedback.action(self.root, "review", dict(self.review, id=item["id"]))

    def test_disabled_or_busy_observer_never_blocks_controller(self):
        with patch.dict(os.environ, DV_AGENT_EVAL_DISABLED="1"):
            self.project.complete(self.project.history, "analyst")
        self.assertFalse((self.root / ".dv-agent/evaluation").exists())
        with evaluation_store.open_store(self.root), patch("sys.stderr", new_callable=io.StringIO) as stream:
            self.project.complete(self.project.blind, "reviewer")
            self.assertIn("OperationalError", stream.getvalue())
        self.assertEqual(self.items(), [])
