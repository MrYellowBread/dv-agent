# -*- coding: utf-8 -*-
"""mgr_tool.py 的单元测试。"""
from __future__ import annotations

import csv
import importlib.util
import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import temp_dir

REPO_ROOT = Path(__file__).resolve().parent.parent
MGR_TOOL_PATH = REPO_ROOT / "skills" / "dv-manager" / "scripts" / "mgr_tool.py"


def load_mgr_tool():
    spec = importlib.util.spec_from_file_location("mgr_tool_under_test", str(MGR_TOOL_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mgr = load_mgr_tool()


MATRIX_HEADER = ("id,feature,level,scenario,stimulus,expected,status,coverage_ref,evidence_ref\n")
MATRIX_ROWS = (
    "b_BT_001,FP-1,BT,写后读回一致,寄存器配置,读回等于写入,planned,cp_a,\n"
    "b_BT_002,FP-1,BT,越界写被拒,错误注入,返回错误位,planned,cp_b,\n"
    "b_IT_001,FP-2,IT,读通道错误恢复,错误注入,后续读正常,planned,cp_c,\n"
    "b_UT_001,FP-3,UT,FIFO 满拒收,时序插入,写被拒绝,planned,cp_d,\n"
    "b_BT_003,FP-1,BT,已废弃场景,寄存器配置,无所谓,deprecated,cp_e,\n"
)


def write_matrix(path, header=MATRIX_HEADER, body=MATRIX_ROWS):
    Path(path).write_text(header + body, encoding="utf-8")


class TestDeriveTasks(unittest.TestCase):
    def _rows(self):
        with temp_dir() as tmp:
            matrix = Path(tmp) / "m.csv"
            write_matrix(matrix)
            rows, _ = mgr.read_csv(matrix)
            return rows

    def test_generates_infra_plus_valid_testpoints(self):
        tasks, skipped, warnings = mgr.derive_tasks(self._rows())
        # 4 条非 deprecated 测试点 + env_build + coverage_model
        self.assertEqual(len(tasks), 6, [t["task_id"] for t in tasks])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["id"], "b_BT_003")
        self.assertEqual(warnings, [])

    def test_deprecated_not_turned_into_task(self):
        tasks, _, _ = mgr.derive_tasks(self._rows())
        sources = [t["source_tp"] for t in tasks]
        self.assertNotIn("b_BT_003", sources)

    def test_task_ids_unique(self):
        tasks, _, _ = mgr.derive_tasks(self._rows())
        ids = [t["task_id"] for t in tasks]
        self.assertEqual(len(ids), len(set(ids)))

    def test_dependencies_resolve(self):
        tasks, _, _ = mgr.derive_tasks(self._rows())
        known = {t["task_id"] for t in tasks}
        for task in tasks:
            for dep in mgr.parse_deps(task["depends_on"]):
                self.assertIn(dep, known, "%s 依赖了不存在的 %s" % (task["task_id"], dep))

    def test_infra_can_be_disabled(self):
        tasks, _, _ = mgr.derive_tasks(self._rows(), with_infra=False)
        types = {t["type"] for t in tasks}
        self.assertNotIn("env_build", types)
        self.assertNotIn("coverage_model", types)

    def test_invalid_level_falls_back_to_bt_with_warning(self):
        rows = [{"id": "x_XX_001", "level": "XX", "status": "planned", "stimulus": "寄存器配置"}]
        tasks, _, warnings = mgr.derive_tasks(rows, with_infra=False)
        self.assertEqual(tasks[0]["level"], "BT")
        self.assertTrue(any("level" in w for w in warnings))

    def test_row_without_id_is_skipped(self):
        rows = [{"id": "", "level": "BT", "status": "planned"}]
        tasks, _, warnings = mgr.derive_tasks(rows, with_infra=False)
        self.assertEqual(tasks, [])
        self.assertTrue(warnings)


class TestEstimate(unittest.TestCase):
    def setUp(self):
        rows = []
        for level, task_type in (("UT", "stimulus_dev"), ("BT", "stimulus_dev"),
                                 ("IT", "checker_dev"), ("BT", "regression_only")):
            rows.append({"task_id": "T-%s" % level, "phase": "M4", "type": task_type,
                         "level": level, "owner": "a", "unit_count": "1"})
        self.tasks = rows

    def test_all_tasks_get_coefficient(self):
        est, summary = mgr.estimate_tasks(self.tasks, dict(mgr.DEFAULT_MODEL))
        self.assertEqual(summary["missing_coefficient"], 0)
        self.assertTrue(all(r["coefficient_source"] for r in est))

    def test_total_equals_sum_of_parts(self):
        est, summary = mgr.estimate_tasks(self.tasks, dict(mgr.DEFAULT_MODEL))
        self.assertAlmostEqual(summary["total_days"],
                               round(sum(r["days"] for r in est), 2))

    def test_buffer_applied(self):
        _, summary = mgr.estimate_tasks(self.tasks, dict(mgr.DEFAULT_MODEL))
        self.assertGreater(summary["total_with_buffer"], summary["total_days"])

    def test_disclaimer_present_when_uncalibrated(self):
        _, summary = mgr.estimate_tasks(self.tasks, dict(mgr.DEFAULT_MODEL))
        self.assertEqual(summary["disclaimer"], mgr.DISCLAIMER)

    def test_disclaimer_absent_when_calibrated(self):
        model = json.loads(json.dumps(mgr.DEFAULT_MODEL))
        model["calibrated"] = True
        _, summary = mgr.estimate_tasks(self.tasks, model)
        self.assertIsNone(summary["disclaimer"])

    def test_missing_coefficient_marked(self):
        model = json.loads(json.dumps(mgr.DEFAULT_MODEL))
        model["unit_days"]["ST"] = None
        est, summary = mgr.estimate_tasks(self.tasks, model)
        self.assertEqual(summary["missing_coefficient"], 0, "本用例没有 ST 任务")

        tasks = self.tasks + [{"task_id": "T-ST", "type": "stimulus_dev",
                               "level": "ST", "unit_count": "1"}]
        est, summary = mgr.estimate_tasks(tasks, model)
        self.assertGreater(summary["missing_coefficient"], 0)
        self.assertTrue(any(r["coefficient_source"] == "MISSING" for r in est))

    def test_unit_count_multiplies(self):
        tasks = [{"task_id": "T1", "type": "stimulus_dev", "level": "BT", "unit_count": "3"}]
        est, _ = mgr.estimate_tasks(tasks, dict(mgr.DEFAULT_MODEL))
        one = [{"task_id": "T1", "type": "stimulus_dev", "level": "BT", "unit_count": "1"}]
        est_one, _ = mgr.estimate_tasks(one, dict(mgr.DEFAULT_MODEL))
        self.assertAlmostEqual(est[0]["days"], est_one[0]["days"] * 3)


class TestSchedule(unittest.TestCase):
    def setUp(self):
        self.tasks = [
            {"task_id": "A", "phase": "M3", "type": "env_build", "level": "BT",
             "owner": "", "depends_on": "", "unit_count": "1", "status": "planned"},
            {"task_id": "B", "phase": "M4", "type": "stimulus_dev", "level": "BT",
             "owner": "", "depends_on": "A", "unit_count": "1", "status": "planned"},
            {"task_id": "C", "phase": "M5", "type": "regression_only", "level": "BT",
             "owner": "", "depends_on": "B", "unit_count": "1", "status": "planned"},
        ]
        self.est, _ = mgr.estimate_tasks(self.tasks, dict(mgr.DEFAULT_MODEL))

    def test_dependency_order_respected(self):
        rows, _ = mgr.build_schedule(self.tasks, self.est, date(2024, 3, 4))
        by_id = {r["task_id"]: r for r in rows}
        self.assertLess(by_id["A"]["end"], by_id["B"]["start"])
        self.assertLess(by_id["B"]["end"], by_id["C"]["start"])

    def test_critical_path_marked(self):
        rows, info = mgr.build_schedule(self.tasks, self.est, date(2024, 3, 4))
        self.assertTrue(info["critical_path"])
        self.assertTrue(any(r["is_critical"] == "true" for r in rows))

    def test_cycle_detected(self):
        tasks = [
            {"task_id": "X", "depends_on": "Y", "level": "BT", "type": "stimulus_dev"},
            {"task_id": "Y", "depends_on": "X", "level": "BT", "type": "stimulus_dev"},
        ]
        est = [{"task_id": "X", "days": 1}, {"task_id": "Y", "days": 1}]
        with self.assertRaises(ValueError) as ctx:
            mgr.build_schedule(tasks, est, date(2024, 3, 4))
        self.assertIn("成环", str(ctx.exception))

    def test_weekend_skipped_by_default(self):
        rows, _ = mgr.build_schedule(self.tasks, self.est, date(2024, 3, 9))  # 周六
        starts = [r["start"] for r in rows if r["start"]]
        for value in starts:
            self.assertLess(date.fromisoformat(value).weekday(), 5,
                            "%s 落在周末" % value)

    def test_weekend_included_when_asked(self):
        rows, _ = mgr.build_schedule(self.tasks, self.est, date(2024, 3, 9),
                                     skip_weekend=False)
        self.assertTrue(any(r["start"] for r in rows))

    def test_single_task_no_deps(self):
        tasks = [{"task_id": "S", "depends_on": "", "level": "UT",
                  "type": "stimulus_dev"}]
        est = [{"task_id": "S", "days": 1}]
        rows, info = mgr.build_schedule(tasks, est, date(2024, 3, 4))
        self.assertEqual(len(rows), 1)
        self.assertIsNotNone(info["project_end"])

    def test_fte_limits_parallelism(self):
        """FTE 必须真正限制并行度：人少工期必须更长。"""
        tasks = [
            {"task_id": "T%d" % i, "depends_on": "", "level": "BT",
             "type": "stimulus_dev", "phase": "M4"}
            for i in range(6)
        ]
        est = [{"task_id": "T%d" % i, "days": 2} for i in range(6)]

        one, info1 = mgr.build_schedule(tasks, est, date(2024, 3, 4), fte=1)
        six, info6 = mgr.build_schedule(tasks, est, date(2024, 3, 4), fte=6)

        self.assertEqual(info1["fte"], 1)
        self.assertEqual(info6["fte"], 6)
        self.assertGreater(info1["workdays"], info6["workdays"],
                           "FTE=1 的工期应显著长于 FTE=6")

    def test_fte_one_serializes_tasks(self):
        """FTE=1 时同一天最多一个任务开工。"""
        tasks = [
            {"task_id": "T%d" % i, "depends_on": "", "level": "BT",
             "type": "stimulus_dev", "phase": "M4"}
            for i in range(4)
        ]
        est = [{"task_id": "T%d" % i, "days": 1} for i in range(4)]
        rows, _ = mgr.build_schedule(tasks, est, date(2024, 3, 4), fte=1)
        starts = [r["start"] for r in rows if r["start"]]
        self.assertEqual(len(starts), len(set(starts)),
                         "FTE=1 时不应有并行的开工日: %s" % starts)


class TestRender(unittest.TestCase):
    def setUp(self):
        tasks = [{"task_id": "T-1", "phase": "M4", "type": "stimulus_dev", "level": "BT",
                  "depends_on": ""}]
        est = [{"task_id": "T-1", "days": 2}]
        self.rows, _ = mgr.build_schedule(tasks, est, date(2024, 3, 4))

    def test_mermaid_block_shape(self):
        text = mgr.render_mermaid(self.rows)
        self.assertTrue(text.startswith("```mermaid"))
        self.assertTrue(text.rstrip().endswith("```"))
        self.assertIn("gantt", text)
        self.assertIn("dateFormat", text)
        self.assertIn("section M4", text)

    def test_mermaid_id_has_no_space_or_cjk(self):
        self.assertEqual(mgr._mermaid_id("T-1", 1), "T1")
        self.assertEqual(mgr._mermaid_id("任务 二", 7), "t7")

    def test_markdown_table_has_header_and_row(self):
        text = mgr.render_markdown_table(self.rows)
        self.assertIn("| 任务 |", text)
        self.assertIn("T-1", text)


class TestSlack(unittest.TestCase):
    def _sched(self):
        tasks = [{"task_id": "A", "phase": "M4", "type": "stimulus_dev",
                  "level": "BT", "depends_on": ""}]
        est = [{"task_id": "A", "days": 2}]
        rows, _ = mgr.build_schedule(tasks, est, date(2024, 3, 4))
        return rows

    def test_positive_slack(self):
        timeline = [{"phase": "M4", "start": "2024-03-01", "end": "2024-12-31",
                     "milestone": "m"}]
        slacks, note = mgr.slack_against_milestones(self._sched(), timeline)
        self.assertEqual(note, "")
        self.assertGreater(slacks[0]["slack_days"], 0)
        self.assertEqual(slacks[0]["verdict"], "裕量")

    def test_negative_slack(self):
        # 任务从 2024-03-04 起 2 个工作日 = 03-04、03-05；目标日 03-04 即为延期 1 天
        timeline = [{"phase": "M4", "start": "2024-03-01", "end": "2024-03-04",
                     "milestone": "m"}]
        slacks, _ = mgr.slack_against_milestones(self._sched(), timeline)
        self.assertLess(slacks[0]["slack_days"], 0)
        self.assertEqual(slacks[0]["verdict"], "延期")

    def test_zero_slack_when_exactly_on_time(self):
        # 排期结束日恰为 03-05 时 slack=0，判「正好」而非延期
        timeline = [{"phase": "M4", "start": "2024-03-01", "end": "2024-03-05",
                     "milestone": "m"}]
        slacks, _ = mgr.slack_against_milestones(self._sched(), timeline)
        self.assertEqual(slacks[0]["slack_days"], 0)
        self.assertEqual(slacks[0]["verdict"], "正好")

    def test_no_timeline_returns_note(self):
        slacks, note = mgr.slack_against_milestones(self._sched(), [])
        self.assertEqual(slacks, [])
        self.assertIn("timeline", note)


class TestRag(unittest.TestCase):
    def test_green(self):
        self.assertEqual(mgr.judge_rag({"spi": 0.95})["level"], "green")

    def test_amber_by_spi(self):
        self.assertEqual(mgr.judge_rag({"spi": 0.8})["level"], "amber")

    def test_red_by_spi(self):
        self.assertEqual(mgr.judge_rag({"spi": 0.5})["level"], "red")

    def test_red_by_slack(self):
        self.assertEqual(mgr.judge_rag({"spi": 0.95}, slack_days=-5)["level"], "red")

    def test_amber_by_small_slack(self):
        self.assertEqual(mgr.judge_rag({"spi": 0.95}, slack_days=-1)["level"], "amber")

    def test_missing_spi_does_not_fake_green_with_reason(self):
        result = mgr.judge_rag({"spi": None})
        self.assertEqual(result["level"], "green")
        self.assertTrue(any("SPI 不可计算" in r for r in result["reasons"]))


class TestStatusCollection(unittest.TestCase):
    def test_missing_everything_reports_na_not_zero(self):
        with temp_dir() as tmp:
            metrics, missing = mgr.collect_status(tmp)
            self.assertIsNone(metrics["regression"])
            self.assertIsNone(metrics["coverage"])
            self.assertIsNone(metrics["tasks"])
            self.assertTrue(any("regression" in m for m in missing))

    def test_reads_latest_regression_round(self):
        with temp_dir() as tmp:
            ws = Path(tmp)
            for name, executed in (("2024-03-01", 2), ("2024-03-05", 4)):
                rdir = ws / "regression" / name
                (rdir / "results").mkdir(parents=True)
                (rdir / "manifest.csv").write_text(
                    "test,seed\na,1\nb,1\nc,1\nd,1\n", encoding="utf-8")
                lines = ["test,seed,status"]
                for i in range(executed):
                    lines.append("t%d,%d,%s" % (i, i, "PASS" if i % 2 == 0 else "FAIL"))
                (rdir / "results" / "summary.csv").write_text(
                    "\n".join(lines) + "\n", encoding="utf-8")
            metrics, _ = mgr.collect_status(ws)
            reg = metrics["regression"]
            self.assertEqual(reg["round"], "2024-03-05", "应取最近一轮")
            self.assertEqual(reg["planned"], 4)
            self.assertEqual(reg["executed"], 4)

    def test_task_completion_from_tasks_csv(self):
        with temp_dir() as tmp:
            ws = Path(tmp)
            (ws / "schedule").mkdir(parents=True)
            (ws / "schedule" / "tasks.csv").write_text(
                "task_id,phase,type,level,source_tp,owner,depends_on,unit_count,status\n"
                "T1,M4,stimulus_dev,BT,x,,,1,passing\n"
                "T2,M4,stimulus_dev,BT,y,,,1,planned\n", encoding="utf-8")
            metrics, _ = mgr.collect_status(ws)
            self.assertEqual(metrics["tasks"]["total"], 2)
            self.assertEqual(metrics["tasks"]["done"], 1)
            self.assertEqual(metrics["tasks"]["done_pct"], 50.0)


class TestEndToEnd(unittest.TestCase):
    def test_full_chain(self):
        with temp_dir() as tmp:
            tmp = Path(tmp)
            matrix = tmp / "testpoint_matrix.csv"
            write_matrix(matrix)

            # tasks
            tasks_path = tmp / "schedule" / "tasks.csv"
            code = mgr.main(["tasks", "--matrix", str(matrix), "--out", str(tasks_path)])
            self.assertEqual(code, 0)
            self.assertTrue(tasks_path.is_file())

            # estimate
            est_path = tmp / "schedule" / "estimate.json"
            code = mgr.main(["estimate", "--tasks", str(tasks_path), "--out", str(est_path)])
            self.assertEqual(code, 0)
            payload = json.loads(est_path.read_text(encoding="utf-8"))
            self.assertIn("summary", payload)
            self.assertEqual(payload["summary"]["missing_coefficient"], 0)

            # schedule
            out_dir = tmp / "schedule"
            code = mgr.main(["schedule", "--tasks", str(tasks_path),
                             "--estimate", str(est_path), "--start", "2024-03-04",
                             "--out", str(out_dir)])
            self.assertEqual(code, 0)
            self.assertTrue((out_dir / "schedule.csv").is_file())
            gantt = (out_dir / "schedule_gantt.md").read_text(encoding="utf-8")
            self.assertIn("```mermaid", gantt)
            self.assertIn(mgr.DISCLAIMER, gantt)

            # schedule.csv 与 gantt 同源：任务 id 都出现
            with (out_dir / "schedule.csv").open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            for row in rows:
                self.assertIn(row["task_id"].replace("-", ""), gantt.replace("-", ""))

            # status
            status_path = tmp / "status" / "status.json"
            code = mgr.main(["status", "--workspace", str(tmp),
                             "--schedule", str(out_dir / "schedule.csv"),
                             "--out", str(status_path)])
            self.assertEqual(code, 0)
            status = json.loads(status_path.read_text(encoding="utf-8"))
            self.assertIn("red_amber_green", status)
            self.assertIn("missing_data", status)

    def test_tasks_refuses_without_matrix(self):
        with temp_dir() as tmp:
            code = mgr.main(["tasks", "--matrix", str(Path(tmp) / "nope.csv"),
                             "--out", str(Path(tmp) / "t.csv")])
            self.assertEqual(code, 1, "缺矩阵必须拒绝而不是猜")

    def test_estimate_refuses_without_tasks(self):
        with temp_dir() as tmp:
            code = mgr.main(["estimate", "--tasks", str(Path(tmp) / "nope.csv")])
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
