"""Exercise dispatch and recovery across real, short-lived local controllers."""
from __future__ import annotations

import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/scripts"))
from helpers import temp_dir
from orchestrate import run
from project_store import Controller, enqueue, replay


def race(action):
    """Start two independent clients on the same project."""
    start = Barrier(2, timeout=10)

    def client():
        start.wait()
        return action()

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(client) for _ in range(2)]
        return [job.result(timeout=30) for job in jobs]


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        temp = temp_dir()
        self.root = Path(temp.__enter__())
        self.addCleanup(temp.__exit__)
        (self.root / "log.txt").write_text("observed")
        self.call("project", "init", mode="auto", data_dir=str(self.root / "controller"),
                  goal="check DMA", limits={"agents": 2})

    def call(self, group, action, **data):
        return run(self.root, group, action, data)

    def add(self, key, skill="dv-debug", **spec):
        return self.call("task", "add", id=key, skill=skill, goal="inspect " + key, **spec)

    def dispatch(self, **kwargs):
        return self.call("task", "next", **kwargs)["dispatch"]

    def report(self, assignment, **kwargs):
        data = dict(id=assignment["spec"]["id"], lease=assignment["lease"], actor="worker",
                    evidence=["log.txt:1"], summary="inspected")
        data.update(kwargs)
        return self.call("task", "report", **data)

    def test_priority_dag_and_backfill(self):
        with self.assertRaises(ValueError):
            self.add("bad", deps=["bad"])
        self.add("slow", priority=3)
        self.add("root", priority=1)
        self.add("child", priority=0, deps=["root"])
        self.assertTrue(self.add("child", priority=0, deps=["root"])["duplicate"])
        with self.assertRaises(ValueError):
            self.add("child", priority=2)
        first, other = self.dispatch()
        self.assertEqual([x["spec"]["id"] for x in (first, other)], ["root", "slow"])
        self.assertFalse(self.dispatch())
        self.report(first)
        self.assertFalse(self.dispatch(host_slots=1))
        child, = self.dispatch()
        self.assertEqual(child["spec"]["id"], "child")
        self.assertEqual(child["upstream"][0]["evidence"], ["log.txt:1"])
        self.report(child)
        self.report(other)
        end = self.call("task", "next")["exit"]
        self.assertEqual(end["verdict"], "PASS")
        self.assertFalse(end["remaining"])

    def test_independent_analysis_hides_conclusions(self):
        self.add("history")
        self.add("blind", deps=["history"], independent=True)
        job, = self.dispatch()
        self.report(job, summary="history-only hypothesis", kind="root_cause")
        blind, = self.dispatch()
        self.assertFalse(blind["context"]["memories"])
        self.assertNotIn("history-only hypothesis", json.dumps(blind))

    def test_manual_stop_resume_and_job_reconciliation(self):
        self.call("project", "configure", mode="manual")
        self.add("a", priority=0)
        self.add("b")
        with self.assertRaises(ValueError):
            self.dispatch()
        job, = self.dispatch(confirmed=True)
        self.report(job, status="running", job="lsf-1")
        outstanding = self.call("project", "resume")["reconcile"]
        self.assertEqual(outstanding[0]["state"], "uncertain")
        self.assertFalse(self.dispatch(confirmed=True))
        stopped = self.call("project", "stop")
        self.assertEqual(stopped["jobs_to_reconcile"][0]["job"], "lsf-1")
        self.assertFalse(self.dispatch(confirmed=True))
        with self.assertRaises(ValueError):
            self.call("project", "resume", new_round=True)
        self.assertEqual(self.report(job, status="canceled")["state"], "canceled")
        self.assertFalse(self.dispatch(confirmed=True))
        self.assertFalse(self.call("project", "resume")["reconcile"])
        next_job, = self.dispatch(confirmed=True)
        self.assertEqual(next_job["spec"]["id"], "b")

    def test_retry_stale_and_duplicate_reports(self):
        self.add("retry")
        first, = self.dispatch()
        retry = self.report(first, status="infra_error", cost_usd=0.25)
        self.assertEqual(retry["verdict"], "RETRY")
        second, = self.dispatch()
        self.assertNotEqual(first["lease"], second["lease"])
        self.assertNotEqual(first["paths"]["work_dir"], second["paths"]["work_dir"])
        with self.assertRaises(ValueError):
            self.report(first)
        result = self.report(second, status="infra_error", cost_usd=0.5)
        self.assertEqual(result["state"], "blocked")
        with self.assertRaises(ValueError):
            self.report(second)
        end = self.call("task", "next")
        self.assertFalse(end["dispatch"])
        self.assertEqual(end["budget"]["stop"], "no_progress")
        self.assertEqual(end["budget"]["usage"]["spent_usd"], 0.75)
        self.assertEqual(end["budget"]["usage"]["reserved_usd"], 0)
        self.assertTrue(end["exit"]["checkpoint"])

    def test_budget_reservation_and_explicit_new_round(self):
        self.call("project", "configure", limits={"max_usd": 3, "reserve_usd": 2})
        self.add("a")
        self.add("b")
        job, = self.dispatch()
        self.assertFalse(self.dispatch())
        outcome = self.report(job, cost_usd=3)
        self.assertEqual(outcome["budget"]["stop"], "max_usd")
        self.call("project", "resume")
        self.assertFalse(self.dispatch())
        new = self.call("project", "resume", new_round=True)["budget"]
        self.assertNotEqual(new["session"], outcome["budget"]["session"])
        self.assertEqual(new["usage"]["spent_usd"], 0)
        self.assertEqual(len(self.dispatch()), 1)

    def test_runtime_limits_leave_deferred_work_visible(self):
        self.call("budget", "set", runs=0, seconds=60, warning_usd=1)
        self.add("simulation", skill="dv-sim-regression", priority=0)
        self.add("static")
        job, = self.dispatch()
        self.assertEqual(job["spec"]["id"], "static")
        self.assertTrue(self.call("budget", "status")["warning"])
        self.report(job)
        self.assertEqual(self.call("task", "next")["waiting"]["simulation"], "runs")
        with Controller(self.root).open() as controller, controller.db:
            controller.db.execute("UPDATE projects SET started=started-61")
        self.call("budget", "set", runs=1)
        limited = self.call("task", "next")
        self.assertEqual(limited["budget"]["stop"], "seconds")
        self.assertEqual(limited["exit"]["verdict"], "STOP")
        self.assertEqual(limited["exit"]["remaining"][0]["id"], "simulation")
        self.call("project", "resume", new_round=True)
        sim, = self.dispatch()
        self.report(sim, status="running", job="eda-001")
        self.call("project", "resume")
        self.assertFalse(self.dispatch())
        self.assertEqual(self.call("budget", "status")["usage"]["simulations"], 1)

    def test_lowering_cap_does_not_cancel_existing_work(self):
        for key in ("a", "b", "c"):
            self.add(key)
        first, second = self.dispatch()
        self.call("budget", "set", agents=1)
        self.report(first)
        self.assertFalse(self.dispatch())
        self.report(second)
        self.assertEqual(len(self.dispatch()), 1)

    def test_file_conflict_rebases_exclusively(self):
        name = ".dv-agent/plan/a.json"
        self.add("a", writes=[name], priority=0)
        self.add("b", writes=[name], priority=1)
        self.add("c", writes=[name])
        one, two = self.dispatch()
        for job, val in [(one, 1), (two, 2)]:
            Path(job["paths"]["staged"][name]).write_text(json.dumps([dict(id="x", value=val)]))
        self.report(one)
        self.assertEqual(self.report(two)["verdict"], "REPLAN")
        self.assertEqual(json.loads((self.root / name).read_text())[0]["value"], 1)
        fresh, = self.dispatch()
        self.assertEqual(fresh["spec"]["id"], "b")
        self.assertEqual(Path(fresh["paths"]["staged"][name]).read_bytes(),
                         (self.root / name).read_bytes())
        self.report(fresh)
        self.assertEqual(self.dispatch()[0]["spec"]["id"], "c")

    def test_invalid_observation_cannot_publish(self):
        name = ".dv-agent/reports/result.md"
        self.add("draft", writes=[name])
        job, = self.dispatch()
        Path(job["paths"]["staged"][name]).write_text("tentative")
        with self.assertRaises(ValueError):
            self.report(job, kind=[])
        self.assertFalse((self.root / name).exists())
        self.assertEqual(self.report(job)["state"], "done")
        self.assertEqual((self.root / name).read_text(), "tentative")

    def test_document_revision_during_attempt(self):
        self.add("review", needs_spec=True, source_ids=["dma"])
        self.assertFalse(self.dispatch())
        source = dict(id="dma", kind="kb", location="kb:dma", version="v1", sections=["4"])
        self.call("memory", "source", **source)
        job, = self.dispatch()
        self.call("memory", "source", **dict(source, version="v2"))
        self.assertEqual(self.report(job)["verdict"], "REPLAN")
        self.assertFalse(self.call("project", "status")["memory"])

    def test_simulation_gates_and_slot(self):
        for index, key in enumerate(["bad_build", "vacuous", "valid"]):
            self.add(key, skill="dv-sim-regression", priority=index, testpoint=key)
        options = dict(compiled=True, smoke_passed=True, build_id="a", runtime_build_id="a",
                       triggered=True, checker_executed=True, assertions_nonvacuous=True,
                       outcome="PASS")
        for key, gate, change in [("bad_build", "G4", dict(runtime_build_id="b")),
                                  ("vacuous", "G5", dict(assertions_nonvacuous=False))]:
            job, = self.dispatch()
            self.assertEqual(job["spec"]["id"], key)
            result = self.report(job, run_id=key, **dict(options, **change))
            self.assertEqual(result["state"], "review")
            self.assertIn(gate, result["reason"])
        self.assertFalse(self.dispatch())
        self.call("project", "resume", new_round=True)
        job, = self.dispatch()
        with self.assertRaises(ValueError):
            self.report(job, run_id="missing", **dict(options, outcome="FAIL"))
        self.call("error", "snapshot", run_id="valid", environment=dict(
            artifact="a", runtime_artifact="a", rtl="v1", built_rtl="v1"))
        self.assertEqual(self.report(job, run_id="valid", **options)["state"], "done")
        status = self.call("project", "status")
        self.assertEqual(status["verification"], {"planned": 2, "passed": 1})

    def test_concurrent_reservation_and_duplicate_report(self):
        self.add("single")
        jobs = [job for batch in race(self.dispatch) for job in batch]
        self.assertEqual(len(jobs), 1)

        def report_once():
            try:
                return self.report(jobs[0], cost_usd=1)["state"]
            except ValueError:
                return "rejected"

        self.assertCountEqual(race(report_once), ["done", "rejected"])
        status = self.call("project", "status")
        self.assertEqual(status["memory"], {"observed": 1})
        self.assertEqual(status["budget"]["usage"]["spent_usd"], 1)

    def test_unknown_run_and_changed_file_cannot_pass(self):
        for index, key in enumerate(["untracked", "no_evidence"]):
            self.add(key, skill="dv-sim-regression", priority=index, testpoint=key)
        args = dict(compiled=True, smoke_passed=True, build_id="a", runtime_build_id="a",
                    triggered=True, checker_executed=True, assertions_nonvacuous=True, outcome="PASS")
        job, = self.dispatch()
        first = self.report(job, run_id="untracked", **args)
        self.assertIn("G4", first["reason"])
        job, = self.dispatch()
        self.call("error", "snapshot", run_id="known", environment=dict(
            artifact="a", runtime_artifact="a", rtl="v1", built_rtl="v1"))
        second = self.report(job, run_id="known", evidence=["none.log"], **args)
        self.assertIn("G5", second["reason"])
        self.assertEqual(self.call("report", "summary")["verification"], {"planned": 2})

    def test_no_simulator_plan_and_document_resolution(self):
        rtl = self.root / "dma.sv"
        rtl.write_text("module dma; endmodule")
        self.call("project", "plan", id="test", module="dma", source_ids=["dma"], reads=["dma.sv"])
        scan, = self.dispatch()
        self.assertEqual(scan["spec"]["id"], "test-scan")
        self.assertEqual(Path(scan["paths"]["inputs"]["dma.sv"]).read_bytes(), rtl.read_bytes())
        self.report(scan, hypothesis="static only")
        self.call("memory", "source", id="dma", kind="mcp", location="page-2", version="r2", sections=["3"])
        spec, = self.dispatch()
        self.report(spec)
        next_pair = self.dispatch()
        self.assertEqual(len(next_pair), 2)
        for job in next_pair:
            self.report(job)
        last, = self.dispatch()
        self.assertTrue(last["spec"]["static_only"])
        self.report(last, unverified="run full DMA test")
        result = self.call("report", "summary", save=True)
        self.assertEqual(result["static_findings"][0]["unverified"], "run full DMA test")
        self.assertTrue((self.root / result["report"]).is_file())
        self.assertEqual(result["hypotheses"], {"candidate": 1})
        self.assertEqual(result["budget"]["usage"]["runs"], 0)
        self.assertFalse(result["verification"])

    def test_receipt_after_interrupted_acknowledgement(self):
        with Controller(self.root).open() as c, c.db:
            event = enqueue(c.db, "issue", "test", {"task": "a"})
        deliveries = []

        def drain():
            with Controller(self.root).open() as c:
                return replay(c.stores, lambda target, action, data: deliveries.append(data))

        self.assertEqual(drain()["delivered"], 1)
        # Recreate the durable state observed after destination commit but before source ACK.
        with Controller(self.root).open() as c, c.db:
            c.db.execute("UPDATE outbox SET delivered=NULL WHERE id=?", (event,))
        replays = race(drain)
        self.assertEqual(sum(r["delivered"] for r in replays), 1)
        self.assertFalse(any(r["pending"] for r in replays))
        self.assertEqual(deliveries, [{"task": "a"}])
