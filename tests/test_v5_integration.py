"""Installed L2 offline checks must exercise the real controller in isolation."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from tests.helpers import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "skills/dv-agent/tdd"))
import integration


class IntegrationTest(unittest.TestCase):
    def test_isolated_controller_runs(self):
        with patch.object(integration.orchestrate, "run", wraps=integration.orchestrate.run) as calls:
            rows = integration.run()
        self.assertEqual(len(rows), 6)
        by_id = {row["case_id"]: row for row in rows}
        self.assertEqual(set(by_id), {"multi-skill-handoff", "budget-reservation", "simulation-slot",
                                      "read-write-conflict", "bad-evidence", "six-round-history"})
        for row in rows:
            with self.subTest(case=row["case_id"]):
                self.assertEqual(row["agent"], "dv-agent")
                self.assertIs(row["passed"], True, row["detail"])
                self.assertIn("offline", row["detail"])
        roots = {Path(call.args[0]) for call in calls.call_args_list}
        self.assertEqual(len(roots), 6)
        self.assertFalse(any(p.exists() for p in roots))
        events = [call.args[3]["run_id"] for call in calls.call_args_list
                  if call.args[1] == "error" and call.args[2] in ("ingest", "retest")]
        self.assertEqual(len(set(events)), 6)
        for decision in ("unchanged", "old_artifact", "reanalyze", "verified", "new_candidate"):
            self.assertIn(decision, by_id["six-round-history"]["detail"])

    def test_controller_failure_cannot_pass_or_suppress_later_rows(self):
        with patch.object(integration.orchestrate, "run", side_effect=ValueError("controller fault")):
            rows = integration.run()
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(not r["passed"] and "controller fault" in r["detail"] for r in rows))
