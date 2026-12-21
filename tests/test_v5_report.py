"""Exercise report exports against a temporary evaluation ledger."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.helpers import temp_dir

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/tdd"))
from framework import evaluation_store as store, report


def record(db, mode="offline", private=False):
    key = store.uid()
    config = {"revision": "27b21aa", "private": private, "input": "secret-config"}
    if mode == "benchmark":
        config.update(compare="secret-model", repeat=1, isolated=False)
    db.execute("INSERT INTO experiments VALUES(?,?,?,?,?)",
               (key, 100, mode, store.encode(config), "complete"))
    for arm in (("A", "B") if mode == "benchmark" else ("offline",)):
        case_id = "secret-case" if private else "case|<script>alert(1)</script>"
        run = store.register(db, key, "dv-agent", "fingerprint", {"id": case_id},
                             "/secret-source", arm)
        store.save(db, run, {"agent": "dv-agent", "case_id": case_id,
                             "passed": arm != "A", "secret": "secret-row", "seconds": 5,
                             "kind": "rtl", "reported": True, "detected": arm == "B",
                             "reproduced": True,
                             "detail": "secret-detail" if private else "check <b>details | [link](run)",
                             "evidence": ["C:\\secret-folder\\proof.json"]})
    return key


def read(paths):
    return {kind: Path(path).read_text(encoding="utf8") for kind, path in paths.items()}


class ReportTests(unittest.TestCase):
    def test_history_and_single_run(self):
        with temp_dir() as tmp, store.open_store(tmp) as db:
            key = record(db)
            other = record(db, "integration")
            db.execute("INSERT INTO feedback VALUES(?,?,?,?,?)",
                       ("f1", "secret-source", "quality", "open", "secret-feedback"))
            db.execute("INSERT INTO feedback VALUES(?,?,?,?,?)",
                       ("f2", "task.report", "actual", "observed",
                        store.encode(dict(task_id="secret-task", elapsed_seconds=3.5,
                                          cost_usd=None, tokens=125, state="done"))))
            db.execute("INSERT INTO improvements VALUES(?,?,?,?,?)",
                       ("i1", "f1", key, other, "secret-notes"))
            paths = report.write(db, tmp)
            self.assertEqual(set(paths), {"md", "json", "html"})
            for path in paths.values():
                self.assertEqual(Path(path).parent, store.location(tmp) / "reports")
            files = read(paths)
            history = json.loads(files["json"])
            self.assertEqual([e["id"] for e in history["experiments"]], [other, key])
            self.assertEqual(len(history["experiments"][0]["layers"][0]["agents"]), 15)
            self.assertEqual(history["feedback"][0]["count"], 1)
            self.assertEqual(history["observations"][0]["tokens"], 125)
            self.assertIsNone(history["observations"][0]["cost_usd"])
            self.assertEqual(history["improvements"][0]["before"], key)
            for content in files.values():
                self.assertNotIn("secret-", content)
                self.assertIn("27b21aa", content)
            for kind in ("html", "md"):
                self.assertNotIn("<script>alert", files[kind])
                self.assertIn("&lt;b&gt;details", files[kind])
                self.assertIn("N/A", files[kind])
            self.assertNotIn("[link](run)", files["md"])
            single = read(report.write(db, tmp, key=key))
            self.assertNotIn(other, single["json"])
            latest = read(report.write(db, tmp, history=False))
            self.assertNotIn(key, latest["json"])

    def test_private_benchmark_compares_separate_arms(self):
        with temp_dir() as tmp, store.open_store(tmp) as db:
            key = record(db, "benchmark", private=True)

            real = report.metrics.summary

            def summary(conn, exp, arm=None):
                self.assertEqual(exp, key)
                self.assertIn(arm, ("A", "B"))
                return dict(real(conn, exp, arm), tokens=13 if arm == "B" else 22,
                            notes="secret-metric", raw={"dataset": "secret-input"})

            with patch.object(report.metrics, "summary", summary):
                files = read(report.write(db, tmp))
            for content in files.values():
                self.assertNotIn("secret-", content)
            run = json.loads(files["json"])["experiments"][0]
            self.assertEqual([layer["arm"] for layer in run["layers"]], ["A", "B"])
            self.assertEqual(run["delta"]["recall"], 1)
            self.assertEqual(run["delta"]["tokens"], -9)
            self.assertIsNone(run["delta"]["false_positive_rate"])
            self.assertEqual(run["comparison"]["wins"], 1)
            self.assertEqual(run["comparison"]["gate"], "PRELIMINARY")
            self.assertFalse(run.get("rows"))
            self.assertFalse(run["layers"][0].get("agents"))
            self.assertIn("B − A", files["html"])

    def test_empty_and_unknown_key(self):
        with temp_dir() as tmp, store.open_store(tmp) as db:
            data = read(report.write(db, tmp))
            self.assertEqual(json.loads(data["json"])["experiments"], [])
            with self.assertRaises(ValueError):
                report.write(db, tmp, key="missing")
