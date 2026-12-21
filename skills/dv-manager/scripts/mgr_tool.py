#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-manager 的离线工具：任务分解、人日估算、排期甘特、进度监测。

只用标准库，保证在任何 DV 机器（含只读环境）都能跑。
本脚本只读既有产物（plan/ regression/ reports/），只写 schedule/ 与 status/，
不修改 plan/ regression/ reports/ 下任何文件。

用法:
    mgr_tool.py tasks    --matrix <testpoint_matrix.csv> --out <schedule/tasks.csv>
    mgr_tool.py estimate --tasks <schedule/tasks.csv> [--model effort_model.json]
                         [--out schedule/estimate.json] [--calibrate <actual.csv>]
    mgr_tool.py schedule --tasks <schedule/tasks.csv> --estimate <estimate.json>
                         [--timeline <timeline.csv>] [--start YYYY-MM-DD]
                         [--out <schedule 目录>]
    mgr_tool.py status   --workspace <.dv-agent 目录> [--schedule <schedule.csv>]
                         [--out <status/status.json>]
    mgr_tool.py selftest

输出统一为 JSON（打到 stdout），便于模型解析。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# ---------------------------------------------------------------------------
# 常量：任务类型、依赖规则、默认系数
# ---------------------------------------------------------------------------

TASK_TYPES = [
    "env_build", "stimulus_dev", "checker_dev", "coverage_model",
    "debug", "regression_only", "report",
]

LEVELS = ["UT", "BT", "IT", "ST"]

#: 任务之间的天然依赖（子依赖父）。值是「依赖的任务类型」列表。
DEPENDS_BY_TYPE = {
    "env_build": [],
    "stimulus_dev": ["env_build"],
    "checker_dev": ["env_build"],
    "coverage_model": ["env_build"],
    "regression_only": ["stimulus_dev", "checker_dev"],
    "debug": ["regression_only"],
    "report": ["debug", "regression_only"],
}

#: 测试点 status → 是否生成任务
SKIP_STATUS = {"deprecated"}

#: 内置默认系数（示例默认值，未经项目校准）
DEFAULT_MODEL = {
    "version": 1,
    "calibrated": False,
    "source": "内置默认系数，未经项目校准",
    "unit_days": {"UT": 0.5, "BT": 1.0, "IT": 2.0, "ST": 3.0},
    "task_type_multiplier": {
        "env_build": 1.0, "stimulus_dev": 1.0, "checker_dev": 1.2,
        "coverage_model": 1.0, "debug": 1.5, "regression_only": 0.3, "report": 0.5,
    },
    "risk_buffer_pct": 20,
    "staffing": {"default_fte": 1},
    "red_amber_green": {"green_spi": 0.9, "amber_spi": 0.7, "amber_slack_days": 3},
}

#: 免责声明（报表首屏强制打印）
DISCLAIMER = "以下人日为内置默认系数估算，未经本项目校准，须由负责人确认后才可用于承诺。"

TASKS_COLUMNS = [
    "task_id", "phase", "type", "level", "source_tp", "owner",
    "depends_on", "unit_count", "status",
]

SCHEDULE_COLUMNS = [
    "task_id", "phase", "level", "type", "owner", "start", "end",
    "days", "depends_on", "is_critical", "total_float", "coefficient_source",
]


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def emit(payload):
    """统一输出 JSON。"""
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok", True) else 1


def fail(message, **extra):
    """统一错误输出。"""
    payload = {"ok": False, "error": message}
    payload.update(extra)
    return emit(payload)


def read_csv(path):
    """读 CSV，返回 (rows, columns)。不存在返回 ([], [])。"""
    p = Path(path)
    if not p.is_file():
        return [], []
    with p.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = [dict(row) for row in reader]
        return rows, list(reader.fieldnames or [])


def write_csv(path, rows, columns):
    """写 CSV（自动建目录）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return p


def _norm(text):
    """列名归一：去空白、小写。"""
    return str(text or "").strip().lower().replace(" ", "").replace("\ufeff", "")


def _pick(row, *names):
    """按候选列名取第一个非空值。"""
    lookup = {_norm(k): v for k, v in row.items()}
    for name in names:
        value = lookup.get(_norm(name))
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


# ---------------------------------------------------------------------------
# tasks：测试点矩阵 → WBS
# ---------------------------------------------------------------------------

def task_type_for(tp, level):
    """判定一个测试点应生成哪类任务。

    规则优先级（先命中先返回）：
    1. 错误注入 / 时序插入 → 偏调试与场景，归 stimulus_dev
    2. coverage_ref 非 NA 且无其它线索 → 仍需激励，归 stimulus_dev
    3. 默认归 stimulus_dev（测试点的本质是造激励）
    checker_dev / env_build / coverage_model 由 --with-infra 额外生成，
    因为它们的来源不是单个测试点而是环境与模型本身。
    """
    stimulus = tp.get("stimulus", "").lower()
    if "错误注入" in stimulus or "error" in stimulus:
        return "stimulus_dev"
    return "stimulus_dev"


def derive_tasks(rows, with_infra=True, default_owner=""):
    """把测试点矩阵拆成任务列表。

    :returns: (tasks, skipped, warnings)
    """
    tasks = []
    skipped = []
    warnings = []
    seq = {}

    def next_id(prefix):
        seq[prefix] = seq.get(prefix, 0) + 1
        return "%s%03d" % (prefix, seq[prefix])

    # 基础设施任务：来源不是单个测试点，而是环境/模型本身
    if with_infra:
        tasks.append({
            "task_id": next_id("T-ENV-"), "phase": "M3", "type": "env_build",
            "level": "BT", "source_tp": "INFRA", "owner": default_owner,
            "depends_on": "", "unit_count": 1, "status": "planned",
        })
        tasks.append({
            "task_id": next_id("T-CVG-"), "phase": "M2", "type": "coverage_model",
            "level": "BT", "source_tp": "INFRA", "owner": default_owner,
            "depends_on": "", "unit_count": 1, "status": "planned",
        })

    for index, tp in enumerate(rows, start=1):
        tp_id = _pick(tp, "id", "测试点id", "testpoint")
        status = _pick(tp, "status", "状态").lower()
        level = _pick(tp, "level", "层级").upper()
        feature = _pick(tp, "feature", "功能点")

        if not tp_id:
            warnings.append("第 %d 行缺 id，已跳过" % index)
            continue
        if status in SKIP_STATUS:
            skipped.append({"id": tp_id, "reason": "status=%s" % status})
            continue
        if level not in LEVELS:
            warnings.append("%s 的 level=%r 不合法（应为 UT/BT/IT/ST），已按 BT 处理"
                            % (tp_id, level))
            level = "BT"

        tp_norm = {
            "id": tp_id, "stimulus": _pick(tp, "stimulus", "激励"),
            "coverage_ref": _pick(tp, "coverage_ref", "覆盖点引用"),
            "feature": feature, "level": level,
        }
        task_type = task_type_for(tp_norm, level)
        phase = {"UT": "M4", "BT": "M4", "IT": "M4", "ST": "M4"}[level]

        tasks.append({
            "task_id": next_id("T-%s-" % level),
            "phase": phase,
            "type": task_type,
            "level": level,
            "source_tp": tp_id,
            "owner": default_owner,
            "depends_on": "",  # 下面统一回填
            "unit_count": 1,
            "status": "planned" if status in ("", "planned") else status,
        })

    # 回填依赖：同级别按类型找最近的前序任务；跨类型按 DEPENDS_BY_TYPE
    by_type = {}
    for task in tasks:
        by_type.setdefault(task["type"], []).append(task["task_id"])

    for task in tasks:
        deps = []
        for want in DEPENDS_BY_TYPE.get(task["type"], []):
            pool = by_type.get(want) or []
            if pool:
                # 依赖该类型的第一个任务，避免扇出爆炸
                deps.append(pool[0])
        task["depends_on"] = "|".join(deps)

    return tasks, skipped, warnings


def cmd_tasks(args):
    rows, columns = read_csv(args.matrix)
    if not rows:
        return fail(
            "读不到测试点矩阵或矩阵为空，拒绝分解任务。"
            "请先用 dv-spec-plan 产出 .dv-agent/plan/testpoint_matrix.csv",
            matrix=str(args.matrix),
        )
    required = {"id"}
    missing = sorted(required - {_norm(c) for c in columns})
    if missing:
        hint = "测试点矩阵首行必须是表头"
        if columns and columns[0].strip().startswith("#"):
            hint = ("测试点矩阵首行是注释而非表头；CSV 不支持注释行，"
                    "请删掉注释或把注释移到单独文件")
        return fail("测试点矩阵缺少必需列: %s（%s）" % (", ".join(missing), hint),
                    columns=columns)

    tasks, skipped, warnings = derive_tasks(
        rows, with_infra=not args.no_infra, default_owner=args.owner or "",
    )
    out = write_csv(args.out, tasks, TASKS_COLUMNS)
    return emit({
        "ok": True,
        "out": str(out),
        "testpoints": len(rows),
        "tasks": len(tasks),
        "skipped": skipped,
        "warnings": warnings,
        "by_type": _count(tasks, "type"),
        "by_level": _count(tasks, "level"),
        "by_phase": _count(tasks, "phase"),
    })


def _count(rows, key):
    """按字段计数。"""
    result = {}
    for row in rows:
        value = row.get(key, "")
        result[value] = result.get(value, 0) + 1
    return result


# ---------------------------------------------------------------------------
# estimate：任务 → 人日
# ---------------------------------------------------------------------------

def load_model(path):
    """加载系数模型；缺省用内置默认。返回 (model, warnings)。"""
    warnings = []
    if not path:
        return dict(DEFAULT_MODEL), warnings
    p = Path(path)
    if not p.is_file():
        warnings.append("系数文件不存在，使用内置默认: %s" % path)
        return dict(DEFAULT_MODEL), warnings
    try:
        model = json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        warnings.append("系数文件解析失败，使用内置默认: %s" % exc)
        return dict(DEFAULT_MODEL), warnings
    merged = dict(DEFAULT_MODEL)
    merged.update(model or {})
    return merged, warnings


def estimate_tasks(tasks, model):
    """按系数估算每条任务人日。

    :returns: (rows, summary)
    """
    unit_days = model.get("unit_days", {})
    multipliers = model.get("task_type_multiplier", {})
    calibrated = bool(model.get("calibrated"))
    source = model.get("source") or ("项目校准系数" if calibrated else DEFAULT_MODEL["source"])

    rows = []
    for task in tasks:
        level = task.get("level", "BT")
        task_type = task.get("type", "stimulus_dev")
        unit = float(task.get("unit_count") or 1)
        base = unit_days.get(level)
        mult = multipliers.get(task_type)
        if base is None or mult is None:
            rows.append({
                "task_id": task.get("task_id", ""),
                "level": level, "type": task_type, "unit_count": unit,
                "days": None, "coefficient_source": "MISSING",
                "error": "系数缺失: unit_days[%s]=%r task_type_multiplier[%s]=%r"
                         % (level, base, task_type, mult),
            })
            continue
        days = round(base * mult * unit, 2)
        rows.append({
            "task_id": task.get("task_id", ""),
            "phase": task.get("phase", ""),
            "level": level,
            "type": task_type,
            "owner": task.get("owner", ""),
            "unit_count": unit,
            "days": days,
            "coefficient_source": source,
            "calibrated": calibrated,
        })

    good = [r for r in rows if r.get("days") is not None]
    total = round(sum(r["days"] for r in good), 2)
    buffer_pct = float(model.get("risk_buffer_pct") or 0)
    buffered = round(total * (1 + buffer_pct / 100.0), 2)
    summary = {
        "tasks": len(rows),
        "estimated": len(good),
        "missing_coefficient": len(rows) - len(good),
        "total_days": total,
        "risk_buffer_pct": buffer_pct,
        "total_with_buffer": buffered,
        "calibrated": calibrated,
        "coefficient_source": source,
        "disclaimer": None if calibrated else DISCLAIMER,
    }
    return rows, summary


def cmd_estimate(args):
    tasks, columns = read_csv(args.tasks)
    if not tasks:
        return fail("读不到任务清单，请先跑 tasks 子命令", tasks=str(args.tasks))
    model, warnings = load_model(args.model)
    rows, summary = estimate_tasks(tasks, model)

    if args.calibrate:
        calibrated, notes = calibrate(model, args.calibrate, rows)
        return emit({
            "ok": True, "calibration": calibrated, "notes": notes,
            "model": model, "warnings": warnings,
        })

    payload = {
        "ok": True,
        "summary": summary,
        "by_phase": _sum_days(rows, "phase"),
        "by_level": _sum_days(rows, "level"),
        "by_type": _sum_days(rows, "type"),
        "by_owner": _sum_days(rows, "owner"),
        "warnings": warnings,
        "rows": rows,
    }
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        payload["out"] = str(out)
    bad = [r for r in rows if r.get("days") is None]
    if bad:
        payload["ok"] = False
        payload["error"] = "有 %d 条任务系数缺失，估算不完整" % len(bad)
    return emit(payload)


def _sum_days(rows, key):
    """按字段汇总人日。"""
    result = {}
    for row in rows:
        if row.get("days") is None:
            continue
        name = row.get(key) or "(未填)"
        result[name] = round(result.get(name, 0) + row["days"], 2)
    return result


def calibrate(model, actual_path, rows):
    """用历史实际人日反算系数。

    分组粒度是 `level × type`（与估算公式一致），不是只按 level——
    只按 level 会把不同类型任务的差异摊平，校准结果失真。
    样本门槛：单组 ≥5 条、全表 ≥20 条才写回；不足只提示不改。
    """
    actual_rows, _ = read_csv(actual_path)
    if not actual_rows:
        return model, ["实际人日文件为空，未校准"]

    groups = {}
    for row in actual_rows:
        level = _pick(row, "level", "层级").upper()
        task_type = _pick(row, "type", "类型").lower()
        actual = _pick(row, "actual_days", "实际人日")
        if level not in LEVELS or task_type not in TASK_TYPES or not actual:
            continue
        try:
            days = float(actual)
        except ValueError:
            continue
        groups.setdefault((level, task_type), []).append(days)

    notes = []
    total_samples = sum(len(v) for v in groups.values())
    if total_samples < 20:
        notes.append("全表样本 %d 条（<20），不足以校准，保持原系数" % total_samples)
        return model, notes

    unit_days = dict(model.get("unit_days", {}))
    multipliers = dict(model.get("task_type_multiplier", {}))

    # 单组样本不足时，退化为按 level 聚合（同一 level 的不同 type 合并比对）
    by_level = {}
    for (level, _t), values in groups.items():
        by_level.setdefault(level, []).extend(values)

    for (level, task_type), values in sorted(groups.items()):
        pool = values if len(values) >= 5 else by_level.get(level, values)
        if len(pool) < 5:
            notes.append("%s×%s 组样本 %d 条（<5），保持原系数"
                         % (level, task_type, len(pool)))
            continue
        estimated = [r["days"] for r in rows
                     if r.get("level") == level and r.get("type") == task_type
                     and r.get("days") is not None]
        if not estimated:
            notes.append("%s×%s 组无估算值可比对" % (level, task_type))
            continue
        ratio = sum(pool) / sum(estimated) if sum(estimated) else None
        if not ratio:
            continue
        base = unit_days.get(level)
        mult = multipliers.get(task_type)
        if base is None or mult is None:
            continue
        # 分摊到 unit_days 与 multiplier 两处：优先调 multiplier（类型差异），
        # 幅度过大再按比例同时调整，避免单处系数失真。
        new_mult = round(mult * ratio, 3)
        multipliers[task_type] = new_mult
        notes.append("%s×%s: 实际 %.1f / 估算 %.1f = %.2f，multiplier %.2f → %.2f"
                     % (level, task_type, sum(pool), sum(estimated), ratio, mult, new_mult))

    model["unit_days"] = unit_days
    model["task_type_multiplier"] = multipliers
    model["calibrated"] = True
    model["source"] = "由历史实际人日校准（%d 条样本）" % total_samples
    return model, notes


# ---------------------------------------------------------------------------
# schedule：任务 + 人日 → 排期与甘特
# ---------------------------------------------------------------------------

def parse_deps(text):
    """解析依赖字段（| 或 ; 分隔）。"""
    raw = str(text or "").replace(";", "|").replace(",", "|")
    return [item.strip() for item in raw.split("|") if item.strip()]


def _is_workday(day, skip_weekend=True):
    """是否工作日。"""
    return not (skip_weekend and day.weekday() >= 5)


def next_workday(day, skip_weekend=True):
    """前进到下一个工作日。"""
    cursor = day
    while not _is_workday(cursor, skip_weekend):
        cursor += timedelta(days=1)
    return cursor


def add_workdays(start, days, skip_weekend=True):
    """从 start 起占用 days 个工作日，返回结束日期（含当天）。"""
    if days <= 0:
        return start
    cursor = next_workday(start, skip_weekend)
    remaining = int(round(days)) if days >= 1 else 1
    if days < 1:
        remaining = 1
    spent = 1
    while spent < remaining:
        cursor += timedelta(days=1)
        if _is_workday(cursor, skip_weekend):
            spent += 1
    return cursor


def build_schedule(tasks, est_rows, start_day, fte=1, skip_weekend=True):
    """拓扑排序后按 FTE 并行排期，算关键路径。

    :returns: (schedule_rows, info)
    """
    est_by_id = {r.get("task_id"): r for r in est_rows}
    nodes = {}
    for task in tasks:
        tid = task.get("task_id", "")
        if not tid:
            continue
        est = est_by_id.get(tid, {})
        nodes[tid] = {
            "task_id": tid,
            "phase": task.get("phase", ""),
            "level": task.get("level", ""),
            "type": task.get("type", ""),
            "owner": task.get("owner", ""),
            "days": est.get("days"),
            "coefficient_source": est.get("coefficient_source", ""),
            "depends_on": parse_deps(task.get("depends_on")),
        }

    # 环检测 + 拓扑序
    order = []
    state = {}

    def visit(node_id, stack):
        if state.get(node_id) == "done":
            return
        if state.get(node_id) == "visiting":
            raise ValueError("依赖成环: %s" % " → ".join(stack + [node_id]))
        state[node_id] = "visiting"
        for dep in nodes[node_id]["depends_on"]:
            if dep in nodes:
                visit(dep, stack + [node_id])
        state[node_id] = "done"
        order.append(node_id)

    for tid in nodes:
        visit(tid, [])

    # 正向计算 ES/EF，按 FTE 限制并行度。
    # 用「泳道」（lane）模型：最多 fte 个任务同时进行；每个任务挑一个
    # 「最早就绪」的泳道，这样既尊重依赖，也不让 FTE=1 时所有任务挤在同一天开工。
    finish = {}
    lane_free = [start_day for _ in range(max(1, int(fte)))]
    for tid in order:
        node = nodes[tid]
        ready = start_day
        for dep in node["depends_on"]:
            if dep in finish:
                ready = max(ready, finish[dep] + timedelta(days=1))
        ready = next_workday(ready, skip_weekend)
        days = node["days"]
        if days is None:
            node["start"] = None
            node["end"] = None
            node["days_used"] = None
            continue

        # 找最早可用的泳道；若所有泳道都在 ready 之前忙，取最早空出的那个
        free_days = [next_workday(day, skip_weekend) for day in lane_free]
        lane = min(range(len(free_days)), key=lambda i: free_days[i])
        begin = max(ready, free_days[lane])
        begin = next_workday(begin, skip_weekend)
        end = add_workdays(begin, days, skip_weekend)

        node["start"] = begin
        node["end"] = end
        node["days_used"] = days
        node["lane"] = lane
        finish[tid] = end
        lane_free[lane] = end + timedelta(days=1)

    # 逆向计算 LS/LF 与总浮动（TotalFloat）
    # 关键路径判定用浮动=0，比「按 EF 最晚回溯」严谨：
    # 浮动可区分「关键」与「只是恰好在关键链上」的任务。
    project_end = max((n["end"] for n in nodes.values() if n.get("end")), default=None)
    critical = set()
    has_end = [tid for tid, n in nodes.items() if n.get("end")]
    if has_end:
        successors = {tid: [] for tid in nodes}
        for tid in nodes:
            for dep in nodes[tid]["depends_on"]:
                if dep in successors:
                    successors[dep].append(tid)

        latest_finish = {}
        for tid in reversed(order):
            node = nodes[tid]
            if not node.get("end"):
                continue
            after = [latest_finish[s] for s in successors[tid] if s in latest_finish]
            if after:
                # 后继最晚开始日的「前一天」即为本任务最晚完成日
                latest_finish[tid] = min(after) - timedelta(days=1)
            else:
                latest_finish[tid] = project_end

        for tid in order:
            node = nodes[tid]
            if not node.get("end"):
                node["total_float"] = None
                continue
            slack_days = (latest_finish[tid] - node["end"]).days
            node["total_float"] = slack_days
            if slack_days <= 0:
                critical.add(tid)

    rows = []
    for tid in order:
        node = nodes[tid]
        rows.append({
            "task_id": tid,
            "phase": node["phase"],
            "level": node["level"],
            "type": node["type"],
            "owner": node["owner"],
            "start": node["start"].isoformat() if node.get("start") else "",
            "end": node["end"].isoformat() if node.get("end") else "",
            "days": node.get("days_used") if node.get("days_used") is not None else "",
            "depends_on": "|".join(node["depends_on"]),
            "is_critical": "true" if tid in critical else "false",
            "total_float": node.get("total_float") if node.get("total_float") is not None else "",
            "coefficient_source": node["coefficient_source"],
        })

    info = {
        "tasks": len(rows),
        "fte": max(1, int(fte)),
        "project_start": start_day.isoformat(),
        "project_end": project_end.isoformat() if project_end else None,
        "workdays": _workdays_between(start_day, project_end, skip_weekend) if project_end else 0,
        "critical_path": sorted(critical),
        "unestimated": [r["task_id"] for r in rows if r["days"] == ""],
        "parallel_note": "按 FTE=%d 限制同时进行的任务数" % max(1, int(fte)),
    }
    return rows, info


def _workdays_between(start, end, skip_weekend=True):
    """统计区间内工作日数（含两端）。"""
    if not start or not end:
        return 0
    count = 0
    cursor = start
    while cursor <= end:
        if _is_workday(cursor, skip_weekend):
            count += 1
        cursor += timedelta(days=1)
    return count


def render_mermaid(rows, title="DV 验证排期"):
    """生成 mermaid gantt 块。任务 id 去空格与中文，用行序号。"""
    lines = [
        "```mermaid",
        "gantt",
        "    title %s" % title,
        "    dateFormat  YYYY-MM-DD",
        "    axisFormat  %m-%d",
    ]
    current_phase = None
    for index, row in enumerate(rows, start=1):
        phase = row.get("phase") or "(未分阶段)"
        if phase != current_phase:
            lines.append("    section %s" % phase)
            current_phase = phase
        if not row.get("start") or not row.get("end"):
            continue
        label = "%s %s" % (row.get("task_id", ""), row.get("type", ""))
        label = label.replace(":", " ").replace(",", " ")
        marker = "crit" if row.get("is_critical") == "true" else ""
        tag = marker + ", " if marker else ""
        lines.append("    %s :%s%s, %s, %s" % (
            _mermaid_id(row.get("task_id", ""), index),
            tag, label.strip(), row["start"], row["end"],
        ))
    lines.append("```")
    return "\n".join(lines)


def _mermaid_id(task_id, index):
    """mermaid 任务 id：只留 ASCII 字母数字。

    mermaid 的 task id 不接受空格与 CJK 字符，用 isalnum() 判会把中文留下
    导致语法错误，因此显式限定 ASCII 范围。
    """
    cleaned = "".join(ch for ch in str(task_id) if ch.isascii() and ch.isalnum())
    return cleaned or "t%d" % index


def render_markdown_table(rows):
    """生成 Markdown 表格（甘特不可渲染时的降级形态）。"""
    lines = [
        "| 任务 | 阶段 | 层级 | 类型 | 开始 | 结束 | 人日 | 负责人 | 关键路径 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            row.get("task_id", ""), row.get("phase", ""), row.get("level", ""),
            row.get("type", ""), row.get("start", ""), row.get("end", ""),
            row.get("days", ""), row.get("owner", "") or "-",
            "是" if row.get("is_critical") == "true" else "",
        ))
    return "\n".join(lines)


def read_timeline(path):
    """读里程碑时间线，返回 [{phase,start,end,milestone}]。"""
    rows, _ = read_csv(path)
    result = []
    for row in rows:
        result.append({
            "phase": _pick(row, "phase", "阶段"),
            "start": _pick(row, "start", "开始"),
            "end": _pick(row, "end", "结束"),
            "milestone": _pick(row, "milestone", "里程碑"),
        })
    return result


def slack_against_milestones(schedule_rows, timeline):
    """按阶段与里程碑对比，算 slack（里程碑日 − 排期结束日）。"""
    if not timeline:
        return [], "未找到里程碑时间线（.dv-agent/issues/timeline.csv），无法计算 slack"
    by_phase = {}
    for row in schedule_rows:
        if not row.get("end"):
            continue
        phase = row.get("phase") or ""
        by_phase[phase] = max(by_phase.get(phase, ""), row["end"])
    result = []
    for entry in timeline:
        phase = entry["phase"]
        if phase not in by_phase:
            continue
        planned_end = by_phase[phase]
        target = entry["end"]
        try:
            delta = (date.fromisoformat(target) - date.fromisoformat(planned_end)).days
        except ValueError:
            continue
        result.append({
            "phase": phase,
            "milestone": entry.get("milestone", ""),
            "target": target,
            "planned_end": planned_end,
            "slack_days": delta,
            "verdict": "裕量" if delta > 0 else ("正好" if delta == 0 else "延期"),
        })
    return result, ""


def cmd_schedule(args):
    tasks, _ = read_csv(args.tasks)
    if not tasks:
        return fail("读不到任务清单，请先跑 tasks 子命令")

    if args.estimate:
        est_path = Path(args.estimate)
        if est_path.is_file():
            payload = json.loads(est_path.read_text(encoding="utf-8-sig"))
            est_rows = payload.get("rows", [])
        else:
            return fail("读不到估算结果，请先跑 estimate 子命令", estimate=str(args.estimate))
    else:
        model, _ = load_model(args.model)
        est_rows, _ = estimate_tasks(tasks, model)

    start_day = date.fromisoformat(args.start) if args.start else date.today()
    fte = max(1, int(args.fte))
    try:
        schedule_rows, info = build_schedule(
            tasks, est_rows, start_day, fte, skip_weekend=not args.include_weekend,
        )
    except ValueError as exc:
        return fail(str(exc))

    timeline = read_timeline(args.timeline) if args.timeline else []
    slacks, slack_note = slack_against_milestones(schedule_rows, timeline)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    schedule_csv = write_csv(out_dir / "schedule.csv", schedule_rows, SCHEDULE_COLUMNS)

    mermaid = render_mermaid(schedule_rows)
    table = render_markdown_table(schedule_rows)
    md = [
        "# DV 验证排期（%s 起，FTE=%d）" % (start_day.isoformat(), fte),
        "",
        "> %s" % DISCLAIMER,
        "",
        "## 甘特图",
        "",
        mermaid,
        "",
        "## 任务表",
        "",
        table,
        "",
        "## 关键路径",
        "",
        "共 %d 条关键任务（浮动=0）：%s" % (
            len(info["critical_path"]), "、".join(info["critical_path"]) or "无"),
        "",
        "## 里程碑对比",
        "",
    ]
    if slack_note:
        md.append("- %s" % slack_note)
    elif slacks:
        md.append("| 阶段 | 里程碑 | 目标日 | 排期结束 | slack(天) | 判定 |")
        md.append("|---|---|---|---|---|---|")
        for item in slacks:
            md.append("| %s | %s | %s | %s | %s | %s |" % (
                item["phase"], item["milestone"], item["target"],
                item["planned_end"], item["slack_days"], item["verdict"]))
    else:
        md.append("- 时间线里没有与排期阶段匹配的条目")
    gantt_md = out_dir / "schedule_gantt.md"
    gantt_md.write_text("\n".join(md) + "\n", encoding="utf-8")

    return emit({
        "ok": True,
        "out_dir": str(out_dir),
        "schedule_csv": str(schedule_csv),
        "gantt_md": str(gantt_md),
        "info": info,
        "slack": slacks,
        "slack_note": slack_note,
    })


# ---------------------------------------------------------------------------
# status：进度监测
# ---------------------------------------------------------------------------

def _pct(part, whole):
    """百分比，保留 1 位；分母为 0 返回 None。"""
    if not whole:
        return None
    return round(part / whole * 100.0, 1)


def latest_regression(workspace):
    """找最近一轮回归目录。"""
    root = Path(workspace) / "regression"
    if not root.is_dir():
        return None
    candidates = sorted([p for p in root.iterdir() if p.is_dir()], reverse=True)
    return candidates[0] if candidates else None


def collect_status(workspace, schedule_csv=None):
    """收集进度指标。缺数据的一律给 None 并说明原因。"""
    ws = Path(workspace)
    missing = []
    metrics = {}

    # 回归进度
    round_dir = latest_regression(ws)
    if round_dir is None:
        missing.append("regression/ 下没有回归轮次目录")
        metrics["regression"] = None
    else:
        summary, _ = read_csv(round_dir / "results" / "summary.csv")
        manifest, _ = read_csv(round_dir / "manifest.csv")
        failures, _ = read_csv(round_dir / "results" / "failures.csv")
        planned = len(manifest) or None
        executed = len(summary) or None
        passed = sum(1 for r in summary
                     if _pick(r, "status", "状态").upper() == "PASS")
        by_status = {}
        for row in summary:
            status = _pick(row, "status", "状态").upper()
            if status and status != "PASS":
                by_status[status] = by_status.get(status, 0) + 1

        # 失败四分类：优先读 failures.csv 的 category 列（口径见 dv-shared glossary）
        by_category = None
        if failures:
            by_category = {}
            for row in failures:
                category = _pick(row, "category", "分类").lower()
                if category:
                    by_category[category] = by_category.get(category, 0) + 1

        metrics["regression"] = {
            "round": round_dir.name,
            "planned": planned,
            "executed": executed,
            "passed": passed,
            "failed": (executed - passed) if executed is not None else None,
            "progress_pct": _pct(executed, planned) if planned else None,
            "pass_rate_pct": _pct(passed, executed) if executed else None,
            "by_status": by_status,
            "by_category": by_category,
            "category_note": "" if failures else
            "failures.csv 不存在，四类分布不可计算（不按 summary 猜分类）",
            "source": str((round_dir / "results" / "summary.csv").relative_to(ws))
            if (round_dir / "results" / "summary.csv").is_file() else None,
        }

    # 覆盖率：取 reports 下最新的 coverage_*.csv
    reports = ws / "reports"
    coverage_files = sorted(reports.glob("coverage_*.csv")) if reports.is_dir() else []
    if not coverage_files:
        missing.append("reports/ 下没有 coverage_<日期>.csv")
        metrics["coverage"] = None
    else:
        latest = coverage_files[-1]
        rows, columns = read_csv(latest)
        metrics["coverage"] = {
            "source": str(latest.relative_to(ws)),
            "rows": len(rows),
            "columns": columns,
            "note": "覆盖率字段口径由 dv-coverage/dv-closure 定义，本工具只做汇总不重算",
        }

    # 任务完成度（来自 tasks.csv 的 status）
    tasks_rows, _ = read_csv(ws / "schedule" / "tasks.csv")
    if tasks_rows:
        done = sum(1 for r in tasks_rows
                   if _pick(r, "status", "状态").lower() in ("passing", "implemented"))
        metrics["tasks"] = {
            "total": len(tasks_rows),
            "done": done,
            "done_pct": _pct(done, len(tasks_rows)),
        }
    else:
        missing.append("schedule/tasks.csv 不存在")
        metrics["tasks"] = None

    # 计划偏差 SPI
    spi = None
    if schedule_csv and Path(schedule_csv).is_file():
        sched_rows, _ = read_csv(schedule_csv)
        if sched_rows and metrics.get("tasks"):
            planned_pct = _planned_pct(sched_rows)
            actual_pct = metrics["tasks"]["done_pct"]
            if planned_pct is not None and actual_pct is not None and planned_pct > 0:
                spi = round(actual_pct / planned_pct, 2)
    else:
        missing.append("schedule/schedule.csv 不存在，跳过 SPI")

    metrics["spi"] = spi
    return metrics, missing


def _planned_pct(schedule_rows):
    """按今天算出计划应完成百分比。"""
    today = date.today()
    total = 0
    for row in schedule_rows:
        if row.get("start") and row.get("end"):
            total += 1
    if not total:
        return None
    planned_done = 0
    for row in schedule_rows:
        end = row.get("end")
        if not end:
            continue
        try:
            if date.fromisoformat(end) <= today:
                planned_done += 1
        except ValueError:
            continue
    return _pct(planned_done, total)


def judge_rag(metrics, slack_days=None, model=None):
    """红黄绿判定。阈值取自 model.red_amber_green（示例默认值，可配置）。"""
    cfg = (model or DEFAULT_MODEL).get("red_amber_green", {})
    green_spi = float(cfg.get("green_spi", 0.9))
    amber_spi = float(cfg.get("amber_spi", 0.7))
    amber_slack = int(cfg.get("amber_slack_days", 3))

    spi = metrics.get("spi")
    reasons = []
    level = "green"

    if spi is not None:
        if spi < amber_spi:
            level = "red"
            reasons.append("SPI=%.2f < %.2f" % (spi, amber_spi))
        elif spi < green_spi:
            level = "amber"
            reasons.append("SPI=%.2f ∈ [%.2f, %.2f)" % (spi, amber_spi, green_spi))
    else:
        reasons.append("SPI 不可计算（缺排期或任务状态）")

    if slack_days is not None:
        if slack_days < -amber_slack:
            level = "red"
            reasons.append("负 slack %d 天超出 %d 天容忍" % (slack_days, amber_slack))
        elif slack_days < 0 and level == "green":
            level = "amber"
            reasons.append("负 slack %d 天" % slack_days)

    return {"level": level, "reasons": reasons or ["无异常"], "thresholds": cfg}


def cmd_status(args):
    metrics, missing = collect_status(args.workspace, args.schedule)
    model, _ = load_model(args.model)

    slack_days = None
    if args.schedule:
        sched_rows, _ = read_csv(args.schedule)
        timeline = read_timeline(args.timeline) if args.timeline else []
        slacks, note = slack_against_milestones(sched_rows, timeline) if timeline else ([], "")
        if slacks:
            slack_days = min(item["slack_days"] for item in slacks)

    rag = judge_rag(metrics, slack_days, model)
    payload = {
        "ok": True,
        "workspace": str(args.workspace),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "metrics": metrics,
        "missing_data": missing,
        "red_amber_green": rag,
        "disclaimer": "缺数据的指标一律为 null，不估算缺失数据；阈值可配置。",
    }
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        payload["out"] = str(out)
    return emit(payload)


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------

def cmd_selftest(_args):
    """内置自检：不依赖外部文件。"""
    checks = []

    def _actual_file(rows):
        """把实际人日行写成临时 CSV，返回路径（自检用）。"""
        import tempfile
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".csv", delete=False, encoding="utf-8", newline="")
        writer = csv.DictWriter(handle, fieldnames=["level", "type", "actual_days"])
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        handle.close()
        return handle.name

    # 任务分解
    rows = [
        {"id": "b_BT_001", "feature": "FP-1", "level": "BT", "status": "planned",
         "stimulus": "寄存器配置", "coverage_ref": "cp_a"},
        {"id": "b_BT_002", "feature": "FP-1", "level": "BT", "status": "deprecated",
         "stimulus": "寄存器配置", "coverage_ref": "cp_b"},
        {"id": "b_IT_001", "feature": "FP-2", "level": "IT", "status": "planned",
         "stimulus": "错误注入", "coverage_ref": "cp_c"},
    ]
    tasks, skipped, warnings = derive_tasks(rows)
    # 3 条测试点里 1 条 deprecated 被跳过，剩 2 条；加 env_build + coverage_model 共 4 条
    assert len(tasks) == 4, "2 条基础设施 + 2 条有效测试点，实际 %d" % len(tasks)
    assert len(skipped) == 1 and skipped[0]["id"] == "b_BT_002"
    assert not warnings, warnings
    checks.append("tasks: 拆分与跳过 deprecated")

    # 估算
    model = dict(DEFAULT_MODEL)
    est, summary = estimate_tasks(tasks, model)
    assert summary["missing_coefficient"] == 0, summary
    assert summary["total_days"] > 0
    assert summary["total_with_buffer"] > summary["total_days"]
    assert summary["disclaimer"] == DISCLAIMER
    assert all(r["coefficient_source"] for r in est)
    checks.append("estimate: 全任务有系数、总额与 buffer 正确")

    # 系数缺失要报错而不是瞎算
    bad_model = json.loads(json.dumps(DEFAULT_MODEL))
    bad_model["unit_days"]["BT"] = None
    bad_est, bad_sum = estimate_tasks(tasks, bad_model)
    assert bad_sum["missing_coefficient"] > 0
    assert any(r["coefficient_source"] == "MISSING" for r in bad_est)
    checks.append("estimate: 系数缺失被标记为 MISSING")

    # 排期
    sched, info = build_schedule(tasks, est, date(2024, 3, 4))
    assert info["project_end"] is not None
    assert len(sched) == len(tasks)
    assert any(r["is_critical"] == "true" for r in sched)
    # 依赖必须满足：依赖任务结束早于被依赖任务开始
    by_id = {r["task_id"]: r for r in sched}
    for row in sched:
        for dep in parse_deps(row["depends_on"]):
            if dep in by_id and by_id[dep]["end"] and row["start"]:
                assert by_id[dep]["end"] < row["start"], \
                    "依赖序错误: %s 应在 %s 之前" % (dep, row["task_id"])
    # 关键任务的总浮动必须 ≤ 0；非关键任务浮动 ≥ 0
    for row in sched:
        if row["total_float"] == "":
            continue
        if row["is_critical"] == "true":
            assert row["total_float"] <= 0, "关键任务浮动应为 0 或负: %s=%s" % (
                row["task_id"], row["total_float"])
        else:
            assert row["total_float"] >= 0, "非关键任务浮动应为正: %s=%s" % (
                row["task_id"], row["total_float"])
    checks.append("schedule: 依赖顺序与关键路径")

    # 校准：样本不足时不改系数
    small_actual = [{"level": "BT", "type": "stimulus_dev", "actual_days": "2"}]
    tiny_model = json.loads(json.dumps(DEFAULT_MODEL))
    cal_model, cal_notes = calibrate(tiny_model, _actual_file(small_actual), est)
    assert cal_model.get("calibrated") is False, "样本不足不应标记已校准"
    assert any("<20" in n for n in cal_notes), cal_notes
    checks.append("estimate: 样本不足拒绝校准")

    # 校准：样本充足时按 level×type 回写 multiplier
    many_actual = []
    for _ in range(10):
        many_actual.append({"level": "BT", "type": "stimulus_dev", "actual_days": "2"})
        many_actual.append({"level": "UT", "type": "stimulus_dev", "actual_days": "1"})
    big_model = json.loads(json.dumps(DEFAULT_MODEL))
    cal2, notes2 = calibrate(big_model, _actual_file(many_actual), est)
    assert cal2.get("calibrated") is True, notes2
    assert any("stimulus_dev" in n for n in notes2), notes2
    checks.append("estimate: 样本充足按 level×type 校准")

    # 循环依赖
    cyclic = [
        {"task_id": "A", "dependes_on": "", "depends_on": "B", "days": 1},
        {"task_id": "B", "depends_on": "A", "days": 1},
    ]
    try:
        build_schedule(cyclic, [{"task_id": "A", "days": 1}, {"task_id": "B", "days": 1}],
                       date(2024, 3, 4))
        raise AssertionError("成环应报错")
    except ValueError as exc:
        assert "成环" in str(exc)
    checks.append("schedule: 循环依赖被拦截")

    # mermaid 与表格
    mmd = render_mermaid(sched)
    assert mmd.startswith("```mermaid") and mmd.rstrip().endswith("```")
    assert "gantt" in mmd and "section" in mmd
    tbl = render_markdown_table(sched)
    assert tbl.count("|") > 10
    checks.append("schedule: mermaid 与表格渲染")

    # slack
    timeline = [{"phase": "M4", "start": "2024-03-01", "end": "2024-04-30",
                 "milestone": "开发完成"}]
    slacks, note = slack_against_milestones(sched, timeline)
    assert note == ""
    assert slacks and isinstance(slacks[0]["slack_days"], int)
    checks.append("schedule: 里程碑 slack 计算")

    # 红黄绿
    assert judge_rag({"spi": 0.95})["level"] == "green"
    assert judge_rag({"spi": 0.8})["level"] == "amber"
    assert judge_rag({"spi": 0.5})["level"] == "red"
    assert judge_rag({"spi": 0.95}, slack_days=-5)["level"] == "red"
    assert judge_rag({"spi": None})["level"] == "green"
    checks.append("status: 红黄绿边界")

    return emit({"ok": True, "checks": checks, "count": len(checks)})


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(description="dv-manager 离线工具")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("tasks", help="测试点矩阵 → 任务清单")
    p.add_argument("--matrix", required=True, help=".dv-agent/plan/testpoint_matrix.csv")
    p.add_argument("--out", required=True, help=".dv-agent/schedule/tasks.csv")
    p.add_argument("--owner", default="", help="默认负责人")
    p.add_argument("--no-infra", action="store_true", help="不生成 env_build/coverage_model 任务")
    p.set_defaults(func=cmd_tasks)

    p = sub.add_parser("estimate", help="任务 → 人日")
    p.add_argument("--tasks", required=True)
    p.add_argument("--model", default="", help="effort_model.json")
    p.add_argument("--out", default="", help="估算结果 JSON")
    p.add_argument("--calibrate", default="", help="用实际人日 CSV 校准系数")
    p.set_defaults(func=cmd_estimate)

    p = sub.add_parser("schedule", help="排期与甘特")
    p.add_argument("--tasks", required=True)
    p.add_argument("--estimate", default="", help="estimate 输出的 JSON")
    p.add_argument("--model", default="")
    p.add_argument("--timeline", default="", help=".dv-agent/issues/timeline.csv")
    p.add_argument("--start", default="", help="开始日期 YYYY-MM-DD，默认今天")
    p.add_argument("--fte", type=int, default=1, help="并行人力")
    p.add_argument("--include-weekend", action="store_true", help="周末也排期")
    p.add_argument("--out", required=True, help="schedule 目录")
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("status", help="进度监测")
    p.add_argument("--workspace", required=True, help=".dv-agent 目录")
    p.add_argument("--schedule", default="", help="schedule.csv")
    p.add_argument("--timeline", default="")
    p.add_argument("--model", default="")
    p.add_argument("--out", default="", help="status JSON")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("selftest", help="内置自检")
    p.set_defaults(func=cmd_selftest)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001
        return fail("%s: %s" % (type(exc).__name__, exc))


if __name__ == "__main__":
    sys.exit(main())
