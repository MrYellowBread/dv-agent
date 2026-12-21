import json
from pathlib import Path
import sys
import unittest

from tests.helpers import temp_dir

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/tdd"))
from framework import evaluation_store as store, experiment, metrics
from benchmark import corpus


class PairedTrials(unittest.TestCase):
    def setUp(self):
        tmp = temp_dir("v5-host-")
        self.addCleanup(tmp.__exit__)
        self.root = Path(tmp.__enter__())
        ctx = store.open_store(self.root)
        self.addCleanup(ctx.__exit__, None, None, None)
        self.db = ctx.__enter__()
        self.case = next(c for c in corpus.cases() if c["truth"]["kind"] == "rtl")

    def start(self, **kw):
        cfg = dict(compare="generic", model="fixture", tools="local", max_usd=6,
                   reserve_usd=1, repeat=1, case_ids=[self.case["id"]], isolated=True)
        cfg.update(kw)
        return experiment.create(self.db, self.root, cfg)["id"]

    def take(self, key):
        return experiment.dispatch(self.db, self.root, key)["dispatch"][0]

    def receipt(self, job, label="rtl"):
        evidence = Path(job["work"]) / "trace.txt"
        evidence.write_text("trace\nindependent replay\n", encoding="utf8")
        (Path(job["work"]) / "review.txt").write_text("replay", encoding="utf8")
        return dict(lease=job["lease"], call_id=store.uid(), model="fixture", tools="local",
                    actor="solver", status="done", tokens=250, seconds=12, cost_usd=0.35,
                    simulations=1, first_seconds=10, policy_hash=job["policy_hash"],
                    output=dict(kind=label, line=self.case["truth"]["line"], cause="explanation"),
                    evidence=["trace.txt:1"], review=dict(actor="independent", evidence=["review.txt:1"],
                    valid=True, cause_correct=True, reproduced=True, isolated=True))

    def test_host_separation_and_dedup(self):
        key = self.start()
        job = self.take(key)
        self.assertNotIn("truth", job["input"])
        self.assertNotIn(self.case["truth"]["bug_id"], json.dumps(job))
        self.assertFalse(experiment.dispatch(self.db, self.root, key)["dispatch"])
        receipt = self.receipt(job)
        experiment.submit(self.db, self.root, key, receipt)
        with self.assertRaises(ValueError):
            experiment.submit(self.db, self.root, key, receipt)
        second = self.take(key)
        self.assertNotEqual(second["work"], job["work"])
        self.assertNotEqual(second["policy"]["dv_agent"], job["policy"]["dv_agent"])
        experiment.submit(self.db, self.root, key, self.receipt(second, "clean"))
        report = metrics.compare(self.db, key)
        self.assertEqual(report["paired"], 1)
        self.assertEqual({report["A"]["recall"], report["B"]["recall"]}, {0, 1})
        self.assertEqual(report["gate"], "PRELIMINARY")

    def test_insufficient_budget_blocks_even_one_pair(self):
        key = self.start(max_usd=1.5)
        state = experiment.dispatch(self.db, self.root, key)
        self.assertFalse(state["dispatch"])
        self.assertEqual(state["state"], "budget")

    def test_evidence_is_checked_and_billed(self):
        key = self.start()
        job = self.take(key)
        data = self.receipt(job)
        data["evidence"] = ["trace.txt:8"]
        experiment.submit(self.db, self.root, key, data)
        result = metrics.compare(self.db, key)
        self.assertEqual(result["gate"], "FAIL")
        self.assertEqual(metrics.summary(self.db, key)["cost_usd"], .35)
        self.assertFalse(experiment.dispatch(self.db, self.root, key)["dispatch"])

    def test_real_timeout_is_not_a_hit(self):
        key = self.start(compare="memory", case_ids=["round-1"])
        job = self.take(key)
        data = self.receipt(job)
        data["status"] = "timeout"
        experiment.submit(self.db, self.root, key, data)
        self.assertEqual(metrics.summary(self.db, key)["hits"], 0)
        self.assertFalse(store.results(self.db, key)[0]["passed"])

    def test_unknown_baseline_and_unsafe_budget(self):
        for kw in (dict(compare="version"), dict(max_usd=-1), dict(agents=0), dict(repeat=True)):
            with self.assertRaises(ValueError):
                self.start(**kw)

    def test_reviewer_cannot_reuse_worker_artifact(self):
        key = self.start()
        job = self.take(key)
        data = self.receipt(job)
        data["review"]["evidence"] = ["./trace.txt:2"]
        experiment.submit(self.db, self.root, key, data)
        self.assertEqual(metrics.compare(self.db, key)["gate"], "FAIL")

    def test_recovery_after_aborted_dispatch(self):
        key = self.start()
        self.db.execute("SAVEPOINT previous")
        job = self.take(key)
        self.db.execute("ROLLBACK TO previous")
        replacement = self.take(key)
        self.assertNotEqual(job["work"], replacement["work"])

    def test_opaque_inputs_and_reset(self):
        with temp_dir() as tmp:
            path = Path(tmp) / "vault.json"
            item = dict(self.case, family="held", input=dict(spec="test", rtl="x\n"*30,
                        extra={"cause":"secret"}), truth=dict(self.case["truth"], bug_id="novel"))
            path.write_text(json.dumps([item]), encoding="utf8")
            with self.assertRaises(ValueError):
                self.start(dataset=str(path), case_ids=None)

    def test_receipt_duplicate_does_not_release_other_reservation(self):
        key = self.start()
        first = self.receipt(self.take(key))
        experiment.submit(self.db, self.root, key, first)
        second = self.receipt(self.take(key))
        with self.assertRaises(ValueError):
            experiment.submit(self.db, self.root, key, dict(second, call_id=" "+first["call_id"]))
        self.assertEqual(experiment.status(self.db, key)["reserved_usd"], 1)
        experiment.submit(self.db, self.root, key, second)

    def test_budget_pause_and_reconcile(self):
        key = self.start(compare="replace", replace="dv-debug")
        first = self.take(key)
        experiment.control(self.db, key, "pause")
        with self.assertRaises(ValueError):
            experiment.control(self.db, key, "resume")
        experiment.submit(self.db, self.root, key, self.receipt(first))
        self.assertFalse(experiment.dispatch(self.db, self.root, key)["dispatch"])
        experiment.control(self.db, key, "resume")
        second = self.take(key)
        self.assertEqual({j["policy"]["replace"] for j in (first, second)}, {"dv-debug", None})
        self.assertEqual(first["policy"]["seed"], second["policy"]["seed"])
        self.assertEqual(first["input"], second["input"])

    def test_single_role_graded_by_evaluator(self):
        key = self.start(agent="dv-debug", case_ids=["debug-rtl"])
        pair = json.loads((store.SKILLS / "dv-debug/tdd/fixtures/debug-rtl.json").read_text(encoding="utf8"))
        jobs = experiment.dispatch(self.db, self.root, key)["dispatch"]
        self.assertEqual(len(jobs), 2)
        for job in jobs:
            self.assertIn("output_contract", job["input"])
            receipt = self.receipt(job)
            receipt["simulations"] = 0
            receipt["output"] = pair["good" if job["policy"]["dv_agent"] else "bad"]
            experiment.submit(self.db, self.root, key, receipt)
        result = metrics.compare(self.db, key)
        self.assertEqual(result["wins"], 1)
        self.assertEqual(result["B"]["passed"], 1)
        self.assertIsNone(result["B"]["recall"])

    def test_sequence_reuses_reviewed_advice_only(self):
        key = self.start(compare="memory", case_ids=None, max_usd=12)
        expected = list(experiment.history())
        for i in range(12):
            job = self.take(key)
            actual = job["input"]
            case = expected[i//2]
            self.assertEqual(actual["round"], i//2+1)
            if job["policy"]["memory"]:
                self.assertEqual(len(actual["verified_history"]), min(5, i//2))
            else:
                self.assertNotIn("verified_history", actual)
            receipt = self.receipt(job)
            receipt["output"] = dict(kind=case["truth"]["kind"], line=case["truth"]["line"],
                                     cause="finding", decision=case["truth"]["decision"], advice="verified")
            receipt["review"]["advice_verified"] = True
            receipt.update(lookups=0, memory_hits=0, reused=0, bad_advice=0, repeated_analyses=0)
            experiment.submit(self.db, self.root, key, receipt)
        result = metrics.compare(self.db, key)
        self.assertEqual(result["A"]["bugs"], 2)
        self.assertEqual(result["B"]["hits"], 2)
        self.assertEqual(result["B"]["passed"], 6)

    def test_private_holdout_freezes_and_hides_answers(self):
        with temp_dir() as tmp:
            path = Path(tmp) / "vault.json"
            item = dict(self.case, family="held", input=dict(spec="test", rtl="x\n"*30),
                        truth=dict(self.case["truth"], bug_id="new-defect"))
            path.write_text(json.dumps([item]), encoding="utf8")
            key = self.start(dataset=str(path), repeat=3, case_ids=None)
            job = self.take(key)
            self.assertNotIn(item["id"], json.dumps(job))
            self.assertNotIn(item["truth"]["bug_id"], json.dumps(job))
            receipt = self.receipt(job)
            path.write_text(json.dumps([dict(item, family="other")]), encoding="utf8")
            with self.assertRaises(ValueError):
                experiment.submit(self.db, self.root, key, receipt)
            path.write_text(json.dumps([item]), encoding="utf8")
            experiment.submit(self.db, self.root, key, receipt)
            self.assertFalse(self.db.execute("SELECT 1 FROM feedback").fetchone())
            self.assertIsNone(metrics.compare(self.db, key)["A"]["hits"])

    def test_no_role_can_claim_an_undetected_bug(self):
        key = self.start()
        job = self.take(key)
        data = self.receipt(job)
        data["output"]["line"] += 1
        experiment.submit(self.db, self.root, key, data)
        row = store.results(self.db, key)[0]
        self.assertFalse(row["detected"])
        self.assertTrue(row["reported"])

    def test_overdraft_stops_all_new_work(self):
        key = self.start()
        data = self.receipt(self.take(key))
        data["cost_usd"] = 2
        state = experiment.submit(self.db, self.root, key, data)
        self.assertEqual(state["state"], "failed")
        self.assertEqual(state["spent_usd"], 2)
        self.assertFalse(experiment.dispatch(self.db, self.root, key)["dispatch"])

    def test_public_unresolved_experiment_is_never_measured_as_a_win(self):
        key = self.start()
        job = self.take(key)
        experiment.submit(self.db, self.root, key, self.receipt(job))
        summary = metrics.compare(self.db, key)
        self.assertEqual(summary["gate"], "INCOMPLETE")
        self.assertEqual(summary["wins"], 0)
        self.assertFalse(summary["delta"])
