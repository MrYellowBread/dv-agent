# -*- coding: utf-8 -*-
"""issue_tool.py 的单元测试。"""
from __future__ import annotations


import csv
import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import temp_dir

REPO_ROOT = Path(__file__).resolve().parent.parent
ISSUE_TOOL_PATH = REPO_ROOT / "skills" / "dv-issue-analysis" / "scripts" / "issue_tool.py"


def load_issue_tool():
    spec = importlib.util.spec_from_file_location("issue_tool_under_test", str(ISSUE_TOOL_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = load_issue_tool()


CSV_SAMPLE = (
    "问题编号,标题,问题描述,所属模块,创建时间,严重程度,状态,指派给,版本\n"
    "BUG-1,读地址握手失败,valid 先于 ready 拉高,axi_interconnect,2024/03/14,高,open,张三,v1.0\n"
    "BUG-2,复位后状态残留,复位后状态机停在中间态,uart_ctrl,2024年3月20日,中,closed,李四,v1.0\n"
)


class TestParseDate(unittest.TestCase):
    def test_common_formats(self):
        self.assertEqual(tool.parse_date("2024-03-05"), "2024-03-05T00:00:00")
        self.assertEqual(tool.parse_date("2024/03/05 14:23:01"), "2024-03-05T14:23:01")
        self.assertEqual(tool.parse_date("2024年3月5日"), "2024-03-05T00:00:00")

    def test_full_width_digits(self):
        self.assertEqual(tool.parse_date("２０２４-０３-０５"), "2024-03-05T00:00:00")

    def test_unparseable_returns_none(self):
        self.assertIsNone(tool.parse_date("昨天"))
        self.assertIsNone(tool.parse_date(""))
        self.assertIsNone(tool.parse_date(None))


class TestNormalizeKey(unittest.TestCase):
    def test_strips_and_lowercases(self):
        self.assertEqual(tool.normalize_key("  Module "), "module")
        self.assertEqual(tool.normalize_key("所属模块"), "所属模块")


class TestIngest(unittest.TestCase):
    def test_csv_with_chinese_headers(self):
        with temp_dir() as tmp:
            src = Path(tmp) / "issues.csv"
            src.write_text(CSV_SAMPLE, encoding="utf-8")
            out = Path(tmp) / "tickets.jsonl"
            stats = tool.ingest([str(src)], str(out))
            self.assertEqual(stats["tickets"], 2)
            self.assertEqual(stats["missing_module"], 0)
            rows = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
            by_id = {r["ticket_id"]: r for r in rows}
            self.assertIn("BUG-1", by_id)
            self.assertEqual(by_id["BUG-1"]["module_raw"], "axi_interconnect")
            self.assertEqual(by_id["BUG-1"]["created_at"], "2024-03-14T00:00:00")
            self.assertEqual(by_id["BUG-2"]["created_at"], "2024-03-20T00:00:00")
            self.assertEqual(by_id["BUG-2"]["owner"], "李四")

    def test_missing_id_rows_are_skipped(self):
        with temp_dir() as tmp:
            src = Path(tmp) / "issues.csv"
            src.write_text("标题,描述\n无编号单,描述\n", encoding="utf-8")
            stats = tool.ingest([str(src)], str(Path(tmp) / "t.jsonl"))
            self.assertEqual(stats["skipped_no_id"], 1)
            self.assertEqual(stats["tickets"], 0)

    def test_field_map_override(self):
        with temp_dir() as tmp:
            src = Path(tmp) / "issues.csv"
            src.write_text("id,part\nBUG-9,uart\n", encoding="utf-8")
            config = {"field_map": {"local": {"module_raw": ["part"]}}}
            stats = tool.ingest([str(src)], str(Path(tmp) / "t.jsonl"), config=config)
            self.assertEqual(stats["tickets"], 1)
            row = json.loads((Path(tmp) / "t.jsonl").read_text(encoding="utf-8").strip())
            self.assertEqual(row["module_raw"], "uart")

    def test_rerun_updates_existing_ticket(self):
        with temp_dir() as tmp:
            src = Path(tmp) / "issues.csv"
            out = Path(tmp) / "t.jsonl"
            src.write_text(CSV_SAMPLE, encoding="utf-8")
            tool.ingest([str(src)], str(out))
            src.write_text(
                "问题编号,标题,所属模块\nBUG-1,新标题,axi_interconnect\n", encoding="utf-8")
            stats = tool.ingest([str(src)], str(out))
            self.assertEqual(stats["tickets"], 2)
            rows = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
            titles = {r["ticket_id"]: r["title"] for r in rows}
            self.assertEqual(titles["BUG-1"], "新标题")

    def test_json_array_input(self):
        with temp_dir() as tmp:
            src = Path(tmp) / "issues.json"
            src.write_text(json.dumps([
                {"id": "J-1", "summary": "标题", "description": "描述",
                 "components": [{"name": "uart_ctrl"}], "created": "2024-02-01T10:00:00.000+0000"}
            ], ensure_ascii=False), encoding="utf-8")
            stats = tool.ingest([str(src)], str(Path(tmp) / "t.jsonl"), source="jira")
            self.assertEqual(stats["tickets"], 1)
            row = json.loads((Path(tmp) / "t.jsonl").read_text(encoding="utf-8").strip())
            self.assertEqual(row["ticket_id"], "jira:J-1")
            self.assertEqual(row["created_at"], "2024-02-01T10:00:00")


class TestTimeline(unittest.TestCase):
    def setUp(self):
        self.phases = [
            {"phase": "design", "start": "2023-11-16", "end": "2024-01-20",
             "milestone": "", "versions": [], "note": ""},
            {"phase": "integration", "start": "2024-01-21", "end": "2024-03-31",
             "milestone": "", "versions": ["v1.0"], "note": ""},
        ]

    def test_locate_inside_range(self):
        hit = tool.locate_phase(self.phases, "2024-03-14T00:00:00")
        self.assertEqual(hit["phase"], "integration")
        self.assertEqual(hit["relative_day"], 54)
        self.assertFalse(hit["conflict"])

    def test_locate_outside_range_is_unknown(self):
        hit = tool.locate_phase(self.phases, "2024-06-01T00:00:00")
        self.assertEqual(hit["phase"], "未知")
        self.assertEqual(hit["confidence"], "low")

    def test_version_only_hit_is_medium(self):
        hit = tool.locate_phase(self.phases, "2024-06-01T00:00:00", version_raw="v1.0")
        self.assertEqual(hit["phase"], "integration")
        self.assertEqual(hit["phase_source"], "version")
        self.assertEqual(hit["confidence"], "medium")

    def test_conflict_is_flagged(self):
        hit = tool.locate_phase(self.phases, "2024-03-14T00:00:00", version_raw="v1.0")
        self.assertFalse(hit["conflict"])
        phases = self.phases + [
            {"phase": "regression", "start": "2024-03-01", "end": "2024-05-31",
             "milestone": "", "versions": [], "note": ""}]
        hit = tool.locate_phase(phases, "2024-03-14T00:00:00")
        self.assertTrue(hit["conflict"])
        self.assertIn("integration", hit["candidates"])
        self.assertIn("regression", hit["candidates"])

    def test_validate_detects_gap_and_overlap(self):
        issues = tool.validate_timeline(self.phases)
        self.assertEqual(issues["gap"], [])

        overlapping = self.phases + [
            {"phase": "regression", "start": "2024-02-01", "end": "2024-05-31",
             "milestone": "", "versions": [], "note": ""}]
        issues = tool.validate_timeline(overlapping)
        self.assertTrue(issues["overlap"])

    def test_validate_detects_duplicate_phase(self):
        issues = tool.validate_timeline(self.phases + [dict(self.phases[0])])
        self.assertIn("design", issues["duplicate_phase"])


class TestAggregate(unittest.TestCase):
    def test_counts_and_ratio(self):
        labels = [
            {"ticket_id": "a", "state": "model", "model": {"module": "uart"}},
            {"ticket_id": "b", "state": "model", "model": {"module": "uart"}},
            {"ticket_id": "c", "state": "model", "model": {"module": "axi"}},
            {"ticket_id": "d", "state": "model", "model": {}},
        ]
        agg = tool.aggregate(labels, "module")
        self.assertEqual(agg["total"], 4)
        self.assertEqual(agg["unknown"], 1)
        self.assertEqual(agg["top"][0]["label"], "uart")
        self.assertEqual(agg["top"][0]["count"], 2)

    def test_confirmed_only_scope(self):
        labels = [
            {"ticket_id": "a", "state": "confirmed", "model": {"module": "uart"}},
            {"ticket_id": "b", "state": "model", "model": {"module": "axi"}},
        ]
        agg = tool.aggregate(labels, "module", confirmed_only=True)
        self.assertEqual(agg["total"], 1)
        self.assertEqual(agg["scope"], "confirmed")

    def test_review_overrides_model(self):
        labels = [{
            "ticket_id": "a", "state": "confirmed",
            "model": {"module": "wrong"},
            "review": {"module": "right"},
        }]
        agg = tool.aggregate(labels, "module")
        self.assertEqual(agg["top"][0]["label"], "right")


class TestBuildReport(unittest.TestCase):
    def test_writes_three_files(self):
        with temp_dir() as tmp:
            tickets = Path(tmp) / "tickets.jsonl"
            tickets.write_text(json.dumps({
                "ticket_id": "BUG-1", "source": "local", "title": "t",
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            labels = Path(tmp) / "labels.jsonl"
            labels.write_text(json.dumps({
                "ticket_id": "BUG-1", "state": "model",
                "model": {"module": "uart", "error_type": "协议违例",
                          "root_cause": "握手未保持", "responsibility": "设计",
                          "phase": {"phase": "integration", "confidence": "high",
                                    "evidence": ["timeline.csv#L2"]},
                          "evidence": ["文本:...@description"]},
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            out = Path(tmp) / "reports"
            result = tool.build_report(str(tickets), str(labels), str(out), "2024-03-01")
            self.assertTrue(Path(result["analysis"]).is_file())
            self.assertTrue(Path(result["labels_csv"]).is_file())
            self.assertTrue(Path(result["phase_csv"]).is_file())
            text = Path(result["analysis"]).read_text(encoding="utf-8")
            self.assertIn("uart", text)
            with Path(result["labels_csv"]).open(encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            self.assertEqual(rows[1][1], "uart")
            with Path(result["phase_csv"]).open(encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            self.assertEqual(rows[1][1], "integration")


if __name__ == "__main__":
    unittest.main()
