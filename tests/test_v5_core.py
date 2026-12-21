"""Offline evidence must not be classified as the result of a model run."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

from tests.helpers import temp_dir
TDD = Path(__file__).resolve().parents[1] / "skills/dv-agent/tdd"
sys.path.insert(0, str(TDD))
from framework import runner, evaluation_store, metrics


class OfflineTests(unittest.TestCase):
    def test_controller_profile(self):
        rows = runner.profile(TDD)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(row["passed"] for row in rows))
        self.assertTrue(all(row["bad_rejected"] for row in rows))
        with self.assertRaises(ValueError):
            runner.replay(TDD, "missing", {})

    def test_evaluation_state_cannot_enter_a_distributed_skill(self):
        with self.assertRaises(ValueError):
            evaluation_store.location(TDD)
        sys.path.insert(0, str(TDD.parents[2] / "scripts"))
        import gen_manifest
        self.assertFalse(gen_manifest.is_resource(Path("skills/dv-checker/.dv-agent/evaluation/evaluation.db")))

    def test_store_backup_identity(self):
        with temp_dir() as tmp, temp_dir() as other:
            with evaluation_store.open_store(tmp) as db:
                key = runner.record(db, "offline", runner.profile(TDD))
                self.assertEqual(db.execute("select count(*) from case_results").fetchone()[0], 5)
                self.assertIsNone(metrics.summary(db, key)["recall"])
            snap = evaluation_store.backup(tmp)
            with evaluation_store.open_store(tmp) as db:
                db.execute("delete from case_results")
            evaluation_store.restore(tmp, snap)
            with evaluation_store.open_store(tmp) as db:
                self.assertEqual(db.execute("select count(*) from case_results").fetchone()[0], 5)
            with self.assertRaises(ValueError):
                evaluation_store.restore(other, snap)

    def test_skip_and_negative_control(self):
        rows = [dict(agent="dv-agent", case_id="a", passed=True),
                dict(agent="dv-agent", case_id="b", passed=False, skipped=True)]
        with temp_dir() as tmp, evaluation_store.open_store(tmp) as db:
            key = runner.record(db, "integration", rows)
            m = metrics.summary(db, key)
            self.assertEqual((m["skipped"], m["passed"]), (1, 1))
            self.assertNotEqual(m["gate"], "PASS")
            self.assertIsNone(m["precision"])

    def test_corpus_describes_fixtures_without_model_results(self):
        rows = [dict(agent="dv-sim-regression", case_id=k, passed=True, kind=k)
                for k in ("clean", "non_rtl", "rtl")]
        with temp_dir() as tmp, evaluation_store.open_store(tmp) as db:
            key = runner.record(db, "corpus", rows)
            m = metrics.summary(db, key)
            self.assertEqual((m["fixture_clean"], m["fixture_non_rtl"], m["fixture_rtl"]), (1, 1, 1))
            self.assertIsNone(m["hits"])
            self.assertIsNone(m["bugs"])
