"""Exercise the regression store with transactions on real temporary databases."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "dv-agent" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import error_store
import environment_diff
sys.path.pop(0)

EVENT = dict(test="fifo", seed=1007, module="fifo", signature="SCB_DATA_MISMATCH",
             first_error="mismatch addr=0xf2", scenario="full", triggered=True)
PROOF = dict(triggered=True, checker_executed=True, assertions_nonvacuous=True,
             independent_review="pointer", evidence=["wave@10ns", "log:8"])
CONFIRM = dict(**PROOF, confirmed=True, spec_ref="fifo#3", tb_excluded=True,
               reproduced=True, root_cause="pointer")


def build(rtl, built=None, running=None):
    return dict(rtl=rtl, built_rtl=built or rtl, artifact="sim-" + (built or rtl),
                runtime_artifact="sim-" + (running or built or rtl), tb="checker1")


class Regression(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.open_db()

    def open_db(self):
        self.db = sqlite3.connect(self.root / "regression_errors.db")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(error_store.SCHEMA)

    def call(self, action, **data):
        with self.db:
            return error_store.handle(self.db, action, dict(
                data, _root=str(self.root), _project_id="fifo",
                _limits={"matches": 5, "analysis_rounds": 3}))

    def fail_run(self, run_id, env, **data):
        return self.call("ingest", run_id=run_id, environment=env,
                         events=[dict(EVENT, **data)])["occurrence_id"]

    def test_six_rounds(self):
        def snapshot(rtl, **options):
            logic = {"a": "!full", "b": "!full || (rd && empty)", "c": "!full || (rd && !empty)"}
            (self.root / "fifo.sv").write_text("assign wren = wr && (" + logic[rtl] + ");")
            return dict(build(rtl, **options), files=["fifo.sv"])

        oid = self.fail_run("r1", snapshot("a"))
        info = dict(CONFIRM, occurrence_id=oid, recommendation="check wren", ticket_id="BUG-1024",
                    target_files=["fifo.sv"])
        first = self.call("investigate", **info)
        cid = first["case_id"]
        self.assertEqual(len(first["_events"]), 1)
        self.assertTrue(self.call("investigate", **info)["duplicate"])
        self.db.close()
        self.open_db()
        for i, (rtl, running, decision) in enumerate([("a", "a", "unchanged"),
                ("b", "a", "old_artifact"), ("b", "b", "reanalyze")], 2):
            oid = self.fail_run("r" + str(i), snapshot(rtl, running=running))
            match = self.call("search", occurrence_id=oid)["matches"][0]
            self.assertEqual(match["ticket_ids"], ["BUG-1024"])
            self.assertEqual(match["recommendations"][0]["suggestion"], "check wren")
            check = self.call("compare", case_id=cid, occurrence_id=oid)
            self.assertEqual(check["decision"], decision)
        retest = dict(PROOF, case_id=cid, run_id="r5", environment=snapshot("c"),
                      test="fifo", scenario="full", seed=1007, result="PASS")
        with self.assertRaises(ValueError):
            self.call("retest", **dict(retest, checker_executed=False))
        self.assertFalse(self.call("retest", **dict(retest, run_id="other", seed=2))["verified"])
        self.assertTrue(self.call("retest", **retest)["verified"])
        oid = self.fail_run("r6", snapshot("c"), scenario="empty")
        self.assertEqual(self.call("queue")["groups"][0]["priority"], "P0")
        check = self.call("compare", case_id=cid, occurrence_id=oid)
        self.assertEqual(check["decision"], "new_candidate")
        other = self.call("investigate", **dict(CONFIRM, occurrence_id=oid, root_cause="reset",
                                                  independent_review="reset"))
        self.assertNotEqual(cid, other["case_id"])
        history = self.call("trace", case_id=cid)
        self.assertEqual(history["case"]["status"], "verified")
        self.assertEqual(len(history["change_checks"]), 6)
        self.assertEqual(len(history["issue_links"]), 1)

    def test_retest_needs_recommendation_and_consistent_source_evidence(self):
        oid = self.fail_run("base", build("a"))
        case = self.call("investigate", **CONFIRM, occurrence_id=oid, recommendation="fix wren")
        retest = dict(PROOF, case_id=case["case_id"], run_id="unrelated", environment=build("b"),
                      test="fifo", scenario="full", seed=1007, result="PASS")
        result = self.call("retest", **retest)
        self.assertFalse(result["verified"])
        self.assertEqual(result["decision"], "unknown")
        self.call("investigate", **CONFIRM, occurrence_id=oid, recommendation="fix wren",
                  expected_version="c")
        self.assertFalse(self.call("retest", **retest)["verified"])
        self.assertTrue(self.call("retest", **dict(retest, run_id="expected",
                                                   environment=build("c")))["verified"])

        rtl = self.root / "fifo.sv"
        rtl.write_text("assign push = !full;")
        bench = self.root / "tb.sv"
        bench.write_text("module tb; endmodule")
        old = dict(build("a"), files=["fifo.sv", "tb.sv"])
        oid = self.fail_run("original", old)
        with self.assertRaises(ValueError):
            self.call("investigate", **CONFIRM, occurrence_id=oid, recommendation="fix wren",
                      target_files=["unknown.v"])
        fix = self.call("investigate", **CONFIRM, occurrence_id=oid, recommendation="fix wren",
                        expected_version="b", rtl="fifo.sv:1")
        bench.write_text("module tb; initial $finish; endmodule")
        data = dict(retest, case_id=fix["case_id"], run_id="relabel",
                    environment=dict(build("b"), files=old["files"]))
        unchanged = self.call("retest", **data)
        self.assertEqual(unchanged["decision"], "unchanged")
        self.assertFalse(unchanged["verified"])
        missing = self.call("retest", **dict(data, run_id="missing", environment=build("b")))
        self.assertEqual(missing["decision"], "unknown")
        self.assertFalse(missing["verified"])
        rtl.write_text("assign push = !full || pop;")
        self.assertTrue(self.call("retest", **dict(data, run_id="fixed"))["verified"])

    def test_independent_search_filters_imported_conclusions(self):
        (self.root / "import.csv").write_text(
            "test,seed,first_error,root_cause,recommendation,ticket_id\n"
            "fifo,1,overflow,old answer,old advice,old ticket\n")
        run = self.call("ingest", run_id="blind", csv="import.csv",
                        environment=dict(build("a"), notes="old theory", simulator={"answer": "old"}))
        blind = self.call("search", occurrence_id=run["occurrence_id"], independent=True)
        self.assertEqual(blind["event"]["first_error"], "overflow")
        self.assertEqual(blind["environment"]["runtime_artifact"], "sim-a")
        self.assertNotIn("old", repr(blind))
        self.assertNotIn("matches", self.call("search", independent=True, test="fifo"))
        normal = self.call("search", occurrence_id=run["occurrence_id"])
        self.assertEqual(normal["event"]["recommendation"], "old advice")

    def test_batches(self):
        rows = [dict(EVENT, signature=f"S{i % 32}", seed=i) for i in range(800)]
        data = dict(run_id="bulk", events=rows, batch_size=300)
        self.assertEqual(self.call("ingest", **data)["cursor"], 300)
        self.db.close()
        self.open_db()
        self.assertFalse(self.call("ingest", **data)["done"])
        end = self.call("ingest", **data)
        self.assertEqual((end["groups"], end["inserted"], end["pending"]), (32, 200, 32))
        self.assertEqual(self.call("ingest", **data)["inserted"], 0)
        groups = self.call("queue", limit=32)["groups"]
        self.assertEqual(sum(g["count"] for g in groups), 800)
        group = groups[0]["group_id"]
        self.assertNotIn("matches", self.call("search", group_id=group, independent=True))
        for state in ["pending", "blocked"]:
            self.assertEqual(self.call("retry", group_id=group, reason="io")["status"], state)
        self.assertEqual(self.call("queue")["pending"], 31)
        self.call("review", group_id=group, actor="lead", reason="io restored", confirmed=True)
        self.assertEqual(self.call("queue")["pending"], 32)
        self.assertEqual(self.call("retry", group_id=group, reason="io")["attempts"], 1)
        rows[1]["seed"] = 77
        with self.assertRaises(ValueError):
            self.call("ingest", **data)

    def test_duplicate_rows_idempotent_replay_and_grouping(self):
        csv = self.root / "failures.csv"
        csv.write_text("test,seed,signature,scenario\n" + "x,2,A,full\n" * 2 +
                       "x,3,A,full\nx,2,A,empty\n")
        data = dict(run_id="csv", csv="failures.csv", batch_size=2)
        self.assertEqual(self.call("ingest", **data)["inserted"], 2)
        self.assertEqual(self.call("ingest", **data)["inserted"], 2)
        self.assertEqual(self.call("ingest", **data)["inserted"], 0)
        self.assertEqual([g["count"] for g in self.call("queue")["groups"]], [3, 1])
        rows = [dict(EVENT, event_id="id1"), dict(EVENT, event_id="id2")]
        self.assertEqual(self.call("ingest", run_id="json", events=rows)["inserted"], 2)
        replay = dict(run_id="json", origin="other", events=rows)
        self.assertEqual(self.call("ingest", **replay)["inserted"], 0)
        with self.assertRaises(ValueError):
            self.call("ingest", **replay, batch_size=1001)
        with self.assertRaises(ValueError):
            self.call("ingest", run_id="json", origin="conflict",
                      events=[dict(rows[0], seed=99)])

    def test_csv_and_snapshots(self):
        (self.root / "a.sv").write_text("reset")
        (self.root / "a.log").write_text("start\nUVM_ERROR @ 10ns [top] BAD_ADDR 0x12\n")
        (self.root / "summary.csv").write_text("test,seed,status,log_path\nx,1,PASS,x\nx,2,FAIL,a.log\n")
        snap = self.call("snapshot", run_id="test", source="debug", environment={"files": ["a.sv"]})
        self.assertTrue(snap["environment"]["fingerprints"]["a.sv"])
        data = self.call("ingest", run_id="test", csv="summary.csv")
        self.assertEqual(data["inserted"], 1)
        event = self.call("search", occurrence_id=data["occurrence_id"])["event"]
        self.assertEqual((event["signature"], event["first_error_line"]), ("BAD_ADDR", 2))
        self.assertEqual(environment_diff.compare(build("a"), build("b", "a"), EVENT,
                                                   EVENT)["decision"], "not_rebuilt")
        self.assertEqual(environment_diff.compare({}, build("b"), EVENT, EVENT)["decision"], "unknown")

    def test_split_and_git(self):
        import subprocess
        results = [subprocess.CompletedProcess([], 0, text)
                   for text in ("true", " M fifo.sv\n", "abc123", "dev")]
        with patch.object(subprocess, "run", side_effect=results):
            git = environment_diff.capture(self.root, {})["git"]
            self.assertEqual(git, dict(commit="abc123", branch="dev", changes=[" M fifo.sv"]))
        info = self.call("ingest", run_id="split", events=[EVENT, dict(EVENT, seed=2)])
        group = self.call("search", occurrence_id=info["occurrence_id"])
        self.assertEqual(len(group["members"]), 2)
        second = self.call("split", occurrence_id=group["members"][1])
        self.assertEqual(self.call("queue")["pending"], 2)
        a = self.call("investigate", occurrence_id=info["occurrence_id"], **CONFIRM)
        b = self.call("investigate", occurrence_id=second["occurrence_id"],
                      **dict(CONFIRM, root_cause="tb reset", independent_review="tb reset"))
        self.assertNotEqual(a["case_id"], b["case_id"])

    def test_disputed_and_analysis_budget(self):
        oid = self.fail_run("high", build("a"), high_risk=True)
        with self.assertRaises(ValueError):
            self.call("investigate", **dict(CONFIRM, occurrence_id=oid, evidence=[]))
        for i in range(3):
            last = self.call("investigate", occurrence_id=oid, root_cause="candidate", note=i)
        self.assertEqual(last["verdict"], "STOP")
        self.assertEqual(self.call("queue")["pending"], 0)
        group = self.call("queue", status="review")["groups"][0]
        self.assertEqual((group["reason"], group["rounds"]), ("analysis_rounds", 3))
        self.assertEqual(self.call("investigate", occurrence_id=oid,
                                   root_cause="candidate")["verdict"], "STOP")
        self.call("review", group_id=group["group_id"], actor="lead", reason="new trace", confirmed=True)
        self.assertEqual(self.call("queue")["groups"][0]["rounds"], 0)
        oid = self.fail_run("review", build("b"))
        result = self.call("investigate", **dict(CONFIRM, occurrence_id=oid, independent_review="tb"))
        self.assertEqual(result["status"], "disputed")
        group = self.call("queue", status="review")["groups"][0]
        approval = dict(group_id=group["group_id"], actor="lead", reason="reset evidence")
        with self.assertRaises(ValueError):
            self.call("review", **approval)
        with self.assertRaises(ValueError):
            self.call("review", **dict(approval, reason=""), confirmed=True)
        data = dict(occurrence_id=oid, root_cause="reset")
        with self.assertRaises(ValueError):
            self.call("investigate", **data)
        self.assertEqual(self.call("review", **approval, confirmed=True)["status"], "pending")
        candidate = self.call("investigate", **data)
        self.assertEqual(candidate["status"], "candidate")
        new = self.call("investigate", **dict(CONFIRM, **data, independent_review="reset"))
        self.assertEqual(new["status"], "confirmed")
        self.assertNotEqual(new["case_id"], result["case_id"])
        old = self.call("trace", case_id=result["case_id"])
        self.assertEqual(old["case"]["status"], "disputed")
        self.assertEqual(old["reviews"][0]["actor"], "lead")
        self.assertEqual(old["occurrences"][0]["occurrence_id"], oid)
        self.assertEqual(old["investigations"][0]["status"], "disputed")
