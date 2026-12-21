"""Contract and negative controls for the operations profiles."""
import copy
import json
import runpy
import unittest
from pathlib import Path


SKILLS = Path(__file__).resolve().parents[1] / "skills"
PROFILES = ("dv-sim-regression", "dv-closure", "dv-report", "dv-issue-analysis",
            "dv-manager", "dv-toolchain", "dv-shared")
KINDS = {"normal", "abnormal", "boundary", "insufficient", "wrong_conclusion"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class OpsProfiles(unittest.TestCase):
    def test_changed_evidence_invalidates_stale_outputs(self):
        # Keep case IDs intact while changing the facts behind each decision.
        variants = [
            ("dv-sim-regression", "sim-clean", {"log": None},
             {"status": "insufficient", "blocker": "missing_log_data", "next_stage": "smoke",
              "rerun": "cd /dv/fifo/sim && make run_uvm TEST=fifo_smoke SEED=1000"}),
            ("dv-closure", "closure-ready", {"assertions": None},
             {"assertion_pct": None, "blockers": ["assertions"], "recommendation": "hold"}),
            ("dv-report", "report-rollup", {"primary_status": ["PASS", "TIMEOUT"]},
             {"executed": 2, "passed": 1, "pass_pct": 50}),
            ("dv-issue-analysis", "issue-first-hit", {"failures": []},
             {"occurred_at": None, "relative_day": 9}),
            ("dv-manager", "manager-on-track", {"slack_days": [-5, 0]},
             {"min_slack": -5, "triggers": ["slack"], "health": "red"}),
            ("dv-toolchain", "tool-project", {"makefile": False, "available": []},
             {"backend": "iverilog", "kind": "unavailable", "available": False,
              "command": None, "fallback": "read_log"}),
            ("dv-shared", "shared-corroborated", {"time_ns": 101},
             {"status": "unverified", "value": None, "refs": [], "paths": [],
              "followup": "wave.value"}),
        ]
        for name, stem, changed, corrected in variants:
            with self.subTest(agent=name):
                root = SKILLS / name / "tdd"
                case = read(root / "cases" / (stem + ".json"))
                stale = read(root / "fixtures" / (stem + ".json"))["good"]
                case["input"].update(changed)
                evaluate = runpy.run_path(str(root / "evaluator.py"))["evaluate"]
                self.assertTrue(evaluate(case, stale))
                self.assertEqual(evaluate(case, {**stale, **corrected}), [])

    def test_contract_and_fixtures(self):
        ids = set()
        for name in PROFILES:
            with self.subTest(agent=name):
                root = SKILLS / name / "tdd"
                rubric = read(root / "rubric.json")
                self.assertEqual(rubric["agent"], name)
                self.assertTrue(rubric["metrics"])
                self.assertTrue(all(isinstance(m, str) and m for m in rubric["metrics"]))
                self.assertIsInstance(rubric["output"], dict)
                evaluate = runpy.run_path(str(root / "evaluator.py"))["evaluate"]
                cases = sorted((root / "cases").glob("*.json"))
                self.assertEqual({p.name for p in cases},
                                 {p.name for p in (root / "fixtures").glob("*.json")})
                self.assertTrue(KINDS <= {read(p)["kind"] for p in cases})
                for path in cases:
                    with self.subTest(case=path.stem):
                        case = read(path)
                        self.assertEqual(case["id"], path.stem)
                        self.assertNotIn(case["id"], ids)
                        ids.add(case["id"])
                        self.assertIsInstance(case["input"], dict)
                        fixture = read(root / "fixtures" / path.name)
                        good = fixture["good"]
                        self.assertEqual(set(good), set(rubric["output"]))
                        before = copy.deepcopy((case, good))
                        self.assertEqual(evaluate(case, good), [])
                        self.assertEqual((case, good), before)
                        for invalid in (fixture["bad"], {}, None, [], "PASS"):
                            errors = evaluate(case, invalid)
                            self.assertIsInstance(errors, list)
                            self.assertTrue(errors)
                            self.assertTrue(all(isinstance(e, str) and e for e in errors))
                        for key in good:
                            partial = dict(good)
                            del partial[key]
                            self.assertTrue(evaluate(case, partial), key)


if __name__ == "__main__":
    unittest.main()
