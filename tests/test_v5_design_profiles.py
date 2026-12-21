"""Offline tests for structured DV design reviews, with no simulator dependency."""
import json
import runpy
import unittest
from copy import deepcopy
from pathlib import Path


SKILLS = Path(__file__).resolve().parents[1] / "skills"
PROFILES = ("dv-spec-plan", "dv-tb-env", "dv-stimulus", "dv-checker",
            "dv-coverage", "dv-assertion", "dv-debug")
KINDS = {"normal", "abnormal", "boundary", "insufficient", "wrong_conclusion"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_example(agent, suffix):
    root = SKILLS / ("dv-" + agent) / "tdd"
    filename = f"{agent}-{suffix}.json"
    evaluate = runpy.run_path(str(root / "evaluator.py"))["evaluate"]
    case = read_json(root / "cases" / filename)
    return evaluate, case, read_json(root / "fixtures" / filename)["good"]


class DesignProfilesTest(unittest.TestCase):
    def test_profile_contracts_and_counterexamples(self):
        ids = set()
        for agent in PROFILES:
            with self.subTest(agent=agent):
                root = SKILLS / agent / "tdd"
                rubric = read_json(root / "rubric.json")
                self.assertEqual(agent, rubric["agent"])
                self.assertTrue(rubric["metrics"])
                self.assertTrue(all(isinstance(m, str) and m.strip() for m in rubric["metrics"]))
                self.assertIsInstance(rubric["output"], dict)
                self.assertTrue(rubric["output"])
                evaluate = runpy.run_path(str(root / "evaluator.py"))["evaluate"]
                kinds = set()
                for path in sorted((root / "cases").glob("*.json")):
                    case = read_json(path)
                    with self.subTest(case=case["id"]):
                        self.assertNotIn(case["id"], ids)
                        ids.add(case["id"])
                        kinds.add(case["kind"])
                        self.assertIsInstance(case["input"], dict)
                        sample = read_json(root / "fixtures" / (case["id"] + ".json"))
                        original = deepcopy((case, sample))
                        self.assertEqual([], evaluate(case, sample["good"]))
                        for candidate in (sample["bad"], None, {}, [], {"status": "pass"}):
                            issues = evaluate(case, candidate)
                            self.assertIsInstance(issues, list)
                            self.assertTrue(issues)
                            self.assertTrue(all(isinstance(i, str) and i.strip() for i in issues))
                            self.assertEqual(issues, evaluate(case, candidate))
                        self.assertEqual(original, (case, sample))
                self.assertEqual(KINDS, kinds)

    def test_alternate_directed_vectors(self):
        evaluate, case, report = load_example("spec-plan", "basic")
        report["tests"][0].update(used=3, next_used=4, id="alternate_write")
        report["tests"].reverse()
        self.assertEqual([], evaluate(case, report))
        report["tests"][0]["used"] = 0
        self.assertTrue(evaluate(case, report))

        evaluate, case, report = load_example("stimulus", "last-byte")
        burst = report["scenarios"][0]["bursts"][0]
        burst.update(addr=8192 - 8, beats=2)
        self.assertEqual([], evaluate(case, report))
        case["input"]["limit"] = 8190
        self.assertTrue(evaluate(case, report))

    def test_direct_monitor_connection(self):
        evaluate, case, report = load_example("tb-env", "loopback")
        report["connections"] = [["req.monitor.ap", "sb.req"],
                                 ["req.driver.seq_item_port", "req.sequencer.seq_item_export"]]
        self.assertEqual([], evaluate(case, report))
        report["connections"].append(["req.monitor.ap", "sb.req"])
        self.assertTrue(evaluate(case, report))

    def test_scoreboard_requires_actual_checks(self):
        evaluate, case, report = load_example("checker", "reorder")
        case["input"]["events"] = [[1, "req", 1, 10], [2, "reset", None, None]]
        report.update(flushed=1, checks=[])
        self.assertTrue(evaluate(case, report))
        report.update(verdict="blocked", blocked="comparisons")
        self.assertEqual([], evaluate(case, report))

    def test_cross_requires_handshakes(self):
        evaluate, case, report = load_example("coverage", "cross")
        case["input"]["monitor"].append([4, 0, 1, 0, "wr", 4])
        self.assertEqual([], evaluate(case, report))
        case["input"]["monitor"][-1][3] = 1
        self.assertTrue(evaluate(case, report))
        report.update(status="violation", illegal_cycles=[4])
        self.assertEqual([], evaluate(case, report))

    def test_equivalent_nonoverlapping_implication(self):
        evaluate, case, report = load_example("assertion", "response")
        report["property"].update(implication="|=>", delay=[0, 1])
        self.assertEqual([], evaluate(case, report))
        report["property"]["delay"] = [False, True]
        self.assertTrue(evaluate(case, report))

    def test_debug_requires_time_alignment_and_reproduction(self):
        evaluate, case, report = load_example("debug", "monitor")
        case["input"]["log"].reverse()
        self.assertEqual([], evaluate(case, report))
        case["input"]["rerun"]["seed"] = report["run"]["seed"]
        self.assertTrue(evaluate(case, report))
        report.update(confidence="confirmed", next_action="handoff")
        self.assertEqual([], evaluate(case, report))
        case["input"]["wave"][1]["ps"] += 1
        self.assertTrue(evaluate(case, report))
