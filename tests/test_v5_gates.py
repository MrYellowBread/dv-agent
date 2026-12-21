import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from tests.helpers import temp_dir
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/tdd"))
from framework import evaluation_store as store, gates, runner, metrics, experiment


class GateTests(unittest.TestCase):
    def test_preliminary_cannot_be_released(self):
        with temp_dir() as tmp, store.open_store(tmp) as db:
            profile = runner.record(db, "offline", runner.offline())
            partial = runner.record(db, "integration", [dict(agent="dv-agent", case_id="one", passed=True)])
            result = gates.checkpoint(db, profile, partial, None)
            self.assertEqual(result["gates"]["T2"], "PASS")
            self.assertNotEqual(result["gates"]["T3"], "PASS")
            self.assertEqual(result["gates"]["T4"], "NOT_RUN")
            self.assertFalse(result["release_ready"])
            with patch.object(store, "version", return_value="updated"):
                result = gates.checkpoint(db, profile, partial, None)
            self.assertEqual(result["gates"]["T0"], "STALE")

    def test_improvement_needs_same_scope(self):
        with temp_dir() as tmp, store.open_store(tmp) as db:
            a = runner.record(db, "offline", runner.profile(store.TDD))
            other = runner.record(db, "offline", runner.offline(["dv-debug"]))
            b = runner.record(db, "offline", runner.profile(store.TDD))
            db.execute("INSERT INTO feedback VALUES('f','manual','miss','candidate','{}')")
            link = dict(before=a, after=b, feedback="f", actor="engineer", change="change", test="controller-normal")
            with self.assertRaises(ValueError):
                gates.improvement(db, dict(link, after=other))
            result = gates.improvement(db, link)
            self.assertEqual(result["after"]["passed"], 5)
            self.assertEqual(db.execute("select feedback_id from improvements").fetchone()[0], "f")

    def test_database_version_and_inflight_restore(self):
        with temp_dir() as tmp:
            with store.open_store(tmp) as db:
                key = experiment.create(db, tmp, dict(max_usd=3))["id"]
            backup = store.backup(tmp)
            with store.open_store(tmp) as db:
                experiment.dispatch(db, tmp, key)
            with self.assertRaises(ValueError):
                store.restore(tmp, backup)
            with store.open_store(tmp) as db:
                db.execute("PRAGMA user_version=88")
            with self.assertRaises(ValueError):
                with store.open_store(tmp):
                    self.fail("unknown schema accepted")
