"""File isolation, reservation and three-way publication."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/dv-agent/scripts"))
from helpers import temp_dir
from artifact_merge import prepare, publish
from resource_manager import conflicts, normalize, records


REPORT = ".dv-agent/reports/a.md"
ROWS = ".dv-agent/issues/tickets.jsonl"
PLAN = ".dv-agent/plan/steps.json"


class FileTests(unittest.TestCase):
    def setUp(self):
        temp = temp_dir()
        self.root = Path(temp.__enter__())
        self.addCleanup(temp.__exit__)
        self.a = self.root / ".dv-agent/work/a"
        self.b = self.a.with_name("b")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_paths(self):
        for name in ["rtl/a.v", "tb/d.sv", ".dv-agent/config.json", ".dv-agent/work/a",
                     "../" + REPORT, "/" + REPORT, REPORT + ":stream", REPORT + ".",
                     ".dv-agent/plan/../a", ".dv-agent/plan/con.txt", ".dv-agent/plan/"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                normalize(self.root, [name])
        self.assertEqual(normalize(self.root, [REPORT.replace("/", "\\")]), [REPORT])
        with self.assertRaises(ValueError):
            normalize(self.root, [REPORT, REPORT.replace("a.md", "A.MD")])
        with self.assertRaises(ValueError):
            prepare(self.root, self.root / "rtl", [])

    def test_reservation(self):
        self.assertTrue(conflicts([REPORT], [[REPORT]]))
        self.assertTrue(conflicts([REPORT + "/x"], [[REPORT]]))
        self.assertFalse(conflicts([PLAN], [[PLAN]], self.root))
        self.assertTrue(conflicts([PLAN], [[PLAN]], self.root, serial=True))
        self.write(PLAN, '{"status": "draft"}')
        self.assertTrue(conflicts([PLAN], [[PLAN]], self.root))

    def test_isolation_and_read_snapshot(self):
        live = self.write(REPORT, "old")
        source = self.write(PLAN, "[]")
        a, b = [prepare(self.root, work, [REPORT], [PLAN]) for work in (self.a, self.b)]
        for key in ("build_dir", "sim_dir", "stage_dir"):
            self.assertNotEqual(a[key], b[key])
            self.assertTrue(Path(a[key]).is_dir())
        Path(a["staged"][REPORT]).write_text("new")
        self.assertEqual(Path(b["staged"][REPORT]).read_text(), "old")
        with self.assertRaises(ValueError):
            prepare(self.root, self.a, [REPORT])
        source.write_text("[1]")
        self.assertEqual(Path(a["inputs"][PLAN]).read_text(), "[]")
        with self.assertRaisesRegex(ValueError, "input changed"):
            publish(self.root, self.a, [REPORT], [PLAN])
        self.assertEqual(live.read_text(), "old")

    def test_merge(self):
        self.write(PLAN, '[{"id":1},{"id":2}]')
        for work, plan, ticket in [(self.a, '[{"id":2}]', '{"id":"a"}'),
                                   (self.b, '[{"id":1},{"id":2,"value":true}]', '{"id":"b"}')]:
            stage = prepare(self.root, work, [PLAN, ROWS])["staged"]
            Path(stage[PLAN]).write_text(plan)
            Path(stage[ROWS]).write_text(ticket)
        publish(self.root, self.a, [PLAN, ROWS])
        result = publish(self.root, self.b, [PLAN, ROWS])
        self.assertEqual(result["merged"], [PLAN, ROWS])
        replay = publish(self.root, self.b, [PLAN, ROWS])
        self.assertEqual(replay["published"], [])
        self.assertEqual(list(records(self.root / ROWS)), ["a", "b"])
        self.assertEqual(json.loads((self.root / PLAN).read_text()), [{"id": 2, "value": True}])

    def test_conflict_retains_stage_and_checks_whole_batch(self):
        report = self.write(REPORT, "old")
        current = self.write(ROWS, '{"id":"x","n":0}')
        stage = prepare(self.root, self.a, [REPORT, ROWS])["staged"]
        Path(stage[REPORT]).write_text("new")
        current.write_text('{"id":"x","n":true}')
        for text in ['{"id":"x","n":1}', "", '{"id":1}\n{"id":1}', '{"id":1,"id":2}', "{"]:
            Path(stage[ROWS]).write_text(text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                publish(self.root, self.a, [REPORT, ROWS])
            self.assertEqual(report.read_text(), "old")
            self.assertEqual(Path(stage[ROWS]).read_text(), text)

    def test_plain_conflict(self):
        live = self.write(REPORT, "before")
        stage = prepare(self.root, self.a, [REPORT])["staged"]
        Path(stage[REPORT]).write_text("proposed")
        live.write_text("other")
        with self.assertRaisesRegex(ValueError, "conflict"):
            publish(self.root, self.a, [REPORT])
        self.assertEqual(live.read_text(), "other")

    def test_link_after_prepare(self):
        stage = prepare(self.root, self.a, [REPORT])["staged"]
        original = self.write("rtl/src.v", "design")
        os.link(original, stage[REPORT])
        with self.assertRaises(ValueError):
            publish(self.root, self.a, [REPORT])
        self.assertFalse((self.root / REPORT).exists())

    def test_linked_directory(self):
        (self.root / ".dv-agent").mkdir()
        try:
            (self.root / ".dv-agent/plan").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation unavailable")
        with self.assertRaises(ValueError):
            normalize(self.root, [PLAN])
