"""Installed entry points must work away from the source tree."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

from tests.helpers import temp_dir

TDD = Path(__file__).resolve().parents[1] / "skills" / "dv-agent" / "tdd"


class PublicCommands(unittest.TestCase):
    def setUp(self):
        tmp = temp_dir("test-cli-v5-")
        self.addCleanup(tmp.__exit__)
        self.root = Path(tmp.__enter__()).resolve()

    def cli(self, *args, code=0):
        r = subprocess.run([sys.executable, "-B", str(TDD / "run.py"), *args], cwd=self.root,
                           text=True, encoding="utf8", capture_output=True, timeout=60)
        self.assertEqual(r.returncode, code, r.stderr + r.stdout[:500])
        return json.loads(r.stdout if code != 2 else r.stderr)

    def test_all_profiles_and_baseline(self):
        result = self.cli("test", "--all")
        self.assertGreaterEqual(result["total"], 75)
        self.assertEqual(result["gate"], "PASS")
        self.assertIsNone(result["recall"])
        self.cli("freeze", result["id"], "--name", "v5-dev")
        self.cli("freeze", result["id"], "--name", "v5-dev", code=2)
        report = self.cli("report", "--history")
        self.assertTrue(Path(report["html"]).is_file())
        key = self.cli("benchmark", "--compare", "version", "--baseline", "v5-dev", "--max-usd", "9")["id"]
        self.assertEqual(self.cli("status", key)["pending"], 180)
        self.assertFalse(self.cli("status", key)["running"])
        self.assertIn("dispatch", self.cli("next", key))

    def test_no_implicit_budget_and_single_profile(self):
        self.cli("benchmark", "--compare", "generic", code=2)
        self.assertEqual(self.cli("test", "--agent", "dv-checker")["total"], 5)
        self.assertEqual(len(self.cli("inputs", "--agent", "dv-debug")["cases"]), 5)
        src = TDD.parents[1] / "dv-debug/tdd/fixtures/debug-rtl.json"
        pair = json.loads(src.read_text(encoding="utf8"))
        for kind, code in [("good", 0), ("bad", 1)]:
            r = self.cli("replay", "--agent", "dv-debug", "--case", "debug-rtl",
                         "--data", json.dumps(pair[kind]), code=code)
            self.assertEqual(r["passed"], int(code == 0))

    def test_standalone_specialists(self):
        skills = [d for d in TDD.parents[1].glob("dv-*") if d.name != "dv-agent"]
        self.assertEqual(len(skills), 14)
        for path in skills:
            run = subprocess.run([sys.executable, "-B", str(path / "tdd/run.py")], cwd=self.root,
                                 timeout=30, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout)["agent"], path.name)
