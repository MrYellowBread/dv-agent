"""Public RTL development fixtures and their executable answer keys."""
import json
import os
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from tests.helpers import REPO_ROOT, temp_dir

sys.path.insert(0, str(REPO_ROOT / "skills/dv-agent/tdd"))
from benchmark.corpus import cases, simulate


class CorpusTest(unittest.TestCase):
    def test_inputs_are_stable_and_separate_from_labels(self):
        fixtures = cases()
        self.assertEqual(json.loads(json.dumps(fixtures)), cases())
        self.assertEqual(len(fixtures), 30)
        self.assertEqual(len({c["id"] for c in fixtures}), 30)
        self.assertEqual(len({json.dumps(c["input"]) for c in fixtures}), 30)
        ids = [c["truth"]["bug_id"] for c in fixtures if c["truth"]["kind"] != "clean"]
        self.assertEqual(len(set(ids)), 24)
        self.assertTrue(all(ids))
        for c in fixtures:
            self.assertEqual(set(c["input"]), {"spec", "rtl", "tb"})
            self.assertTrue(all(c["input"].values()))
            for bug_id in ids:
                self.assertNotIn(bug_id, json.dumps(c["input"]))

    def test_one_localized_change_per_variant(self):
        fixtures = cases()
        families = {c["family"] for c in fixtures}
        self.assertEqual(families, {"fifo", "timer", "arbiter", "fsm", "ready_valid", "registers"})
        for family in families:
            group = [c for c in fixtures if c["family"] == family]
            self.assertEqual(Counter(c["truth"]["kind"] for c in group),
                             {"rtl": 3, "clean": 1, "non_rtl": 1})
            ref = next(c["input"] for c in group if c["truth"]["kind"] == "clean")
            for c in group:
                with self.subTest(case=c["id"]):
                    truth, data = c["truth"], c["input"]
                    self.assertEqual(data["spec"], ref["spec"])
                    self.assertEqual(data["tb"] != ref["tb"], truth["kind"] == "non_rtl")
                    rtl, original = data["rtl"].splitlines(), ref["rtl"].splitlines()
                    self.assertEqual(len(rtl), len(original))
                    diff = [i for i, (a, b) in enumerate(zip(rtl, original), 1) if a != b]
                    if truth["kind"] == "rtl":
                        self.assertEqual(diff, [truth["line"]])
                    else:
                        self.assertEqual(diff, [])
                        self.assertEqual(truth["line"], 0)
                    if truth["kind"] != "clean":
                        self.assertTrue(truth["cause"])

    def test_missing_simulator_does_not_pass(self):
        with patch.dict(os.environ, {"VVP": "missing-vvp-v5"}), temp_dir() as tmp:
            self.assertEqual(simulate(cases()[0], tmp)["status"], "skip")

    def test_all_development_cases_with_iverilog(self):
        with temp_dir("v5-dev-") as tmp:
            for case in cases():
                result = simulate(case, Path(tmp) / case["id"])
                if result["status"] == "skip":
                    self.skipTest(result["detail"])
                with self.subTest(case=case["id"]):
                    self.assertEqual(result["status"], "pass", result)
                    self.assertEqual(result["observed"], case["truth"]["kind"])
                    self.assertGreater(result["cycles"], 0)

    def test_mislabeled_repaired_and_broken_cases_fail_validation(self):
        group = [c for c in cases() if c["family"] == "fifo"]
        clean = next(c for c in group if c["truth"]["kind"] == "clean")
        mutant, other, _ = [c for c in group if c["truth"]["kind"] == "rtl"]
        checker = next(c for c in group if c["truth"]["kind"] == "non_rtl")
        with temp_dir("v5-negative-") as tmp:
            for example in [dict(mutant, truth=checker["truth"]),
                            dict(mutant, truth=other["truth"]),
                            dict(mutant, truth=dict(mutant["truth"], line=1)),
                            dict(mutant, input=clean["input"]),
                            dict(checker, input=clean["input"]),
                            dict(clean, input=dict(clean["input"], rtl="invalid verilog")),
                            dict(clean, input=dict(clean["input"], tb="module tb; endmodule"))]:
                result = simulate(example, tmp)
                if result["status"] == "skip":
                    self.skipTest(result["detail"])
                self.assertEqual(result["status"], "fail", result)
