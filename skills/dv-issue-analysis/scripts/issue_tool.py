#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-issue-analysis 的离线工具：问题单归一化、报表汇总、时间线校验。

只用标准库，保证在任何 DV 机器（含只读环境）都能跑。插件不可用时，
本脚本承担入库、统计与时间线校验这三件机械活；四维判定仍由模型完成。

用法:
    issue_tool.py ingest  --input <文件> [--input ...] --out <tickets.jsonl>
                           [--source local] [--config <config.json>]
    issue_tool.py report  --tickets <tickets.jsonl> [--labels <labels.jsonl>]
                           --out <目录> [--date YYYY-MM-DD]
    issue_tool.py timeline --op list|validate --timeline <timeline.csv>
    issue_tool.py selftest

输出统一为 JSON（打到 stdout），便于模型解析。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# 归一化字段与默认列名映射
# ---------------------------------------------------------------------------

FIELDS = [
    "ticket_id", "source", "url", "title", "description", "severity", "priority",
    "status", "created_at", "updated_at", "closed_at", "reporter", "owner",
    "module_raw", "component_raw", "tags", "version_raw", "phase_hint_raw",
    "comments", "raw_ref",
]

DEFAULT_FIELD_MAP = {
    "ticket_id": ["问题编号", "单号", "缺陷编号", "bug id", "issue id", "id", "编号"],
    "url": ["链接", "url", "链接地址", "问题链接"],
    "title": ["标题", "问题标题", "标题/摘要", "summary", "subject", "title"],
    "description": ["问题描述", "描述", "现象", "问题现象", "复现步骤", "description",
                    "steps to reproduce", "详细描述"],
    "severity": ["严重程度", "严重度", "级别", "severity", "严重性"],
    "priority": ["优先级", "priority", "优先级别"],
    "status": ["状态", "status", "问题状态"],
    "created_at": ["创建时间", "发现时间", "提出时间", "提交日期", "created", "opened",
                   "opened date", "created at", "登记时间"],
    "updated_at": ["更新时间", "最后修改时间", "updated", "modified"],
    "closed_at": ["关闭时间", "解决时间", "resolved", "closed at", "修复日期"],
    "reporter": ["报告人", "创建人", "提交人", "reporter", "created by", "提出人"],
    "owner": ["指派给", "处理人", "负责人", "assignee", "owner", "解决人"],
    "module_raw": ["模块", "所属模块", "功能模块", "模块名称", "module", "component"],
    "component_raw": ["组件", "子系统", "component", "所属子系统"],
    "version_raw": ["版本", "影响版本", "修复版本", "发现版本", "version", "milestone"],
    "phase_hint_raw": ["阶段", "所属阶段", "项目阶段", "phase"],
    "comments": ["评论", "备注", "comment", "comments", "处理记录"],
}

DATE_PATTERNS = [
    ("%Y-%m-%dT%H:%M:%S", None),
    ("%Y-%m-%d %H:%M:%S", None),
    ("%Y-%m-%d %H:%M", None),
    ("%Y-%m-%d", None),
    ("%Y/%m/%d %H:%M:%S", None),
    ("%Y/%m/%d %H:%M", None),
    ("%Y/%m/%d", None),
    ("%Y.%m.%d", None),
    ("%Y年%m月%d日", None),
]

CN_NUM = str.maketrans("０１２３４５６７８９", "0123456789")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _out(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def normalize_key(text):
    """列名归一：去空白、全角转半角、小写。"""
    if text is None:
        return ""
    s = str(text).strip().translate(CN_NUM).lower()
    s = s.replace("　", " ").strip()
    return re.sub(r"\s+", "", s)


def parse_date(value):
    """把常见日期写法转成 ISO 8601；解析不出来返回 None。"""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    raw = raw.translate(CN_NUM)
    raw = re.sub(r"^\s*\[[^\]]*\]\s*", "", raw)
    # 去掉毫秒与时区尾巴，统一按本地日历解析
    raw = re.sub(r"\.\d+(Z|[+-]\d{2}:?\d{2})?$", "", raw)
    raw = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", raw).strip()
    for fmt, _ in DATE_PATTERNS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    return None


def _parse_json_or_text(value):
    """数组字段：优先 JSON 数组，否则按分隔符切分。"""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    raw = str(value).strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except ValueError:
            pass
    parts = re.split(r"[;；,，|\n]+", raw)
    return [p.strip() for p in parts if p.strip()]


# ---------------------------------------------------------------------------
# 入库
# ---------------------------------------------------------------------------

def _pick(row, candidates):
    """按候选列名顺序取第一个非空值。"""
    lookup = {normalize_key(k): v for k, v in row.items() if k is not None}
    for name in candidates:
        key = normalize_key(name)
        if key in lookup:
            value = lookup[key]
            if value is not None and str(value).strip():
                return str(value).strip()
    return ""


def _read_rows(path):
    """读 CSV / JSON / JSONL，返回 (rows, kind)。"""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in (".json",):
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            for key in ("issues", "bugs", "tickets", "data", "items", "records"):
                if isinstance(data.get(key), list):
                    return data[key], "json"
            raise ValueError("JSON 顶层对象里找不到数组字段")
        if isinstance(data, list):
            return data, "json"
        raise ValueError("JSON 顶层不是数组")
    if suffix in (".jsonl", ".ndjson"):
        rows = []
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows, "jsonl"
    # CSV（含制表符分隔的导出）
    text = p.read_text(encoding="utf-8-sig")
    delimiter = "\t" if text.count("\t") > text.count(",") else ","
    return list(csv.DictReader(text.splitlines(), delimiter=delimiter)), "csv"


def _field_map_from_config(config, source):
    merged = {k: list(v) for k, v in DEFAULT_FIELD_MAP.items()}
    user = ((config or {}).get("field_map") or {}).get(source) or {}
    for key, names in user.items():
        if isinstance(names, str):
            names = [names]
        if isinstance(names, list):
            merged.setdefault(key, [])
            # 用户映射优先
            merged[key] = [str(n) for n in names] + [
                n for n in merged[key] if normalize_key(n) not in
                {normalize_key(x) for x in names}
            ]
    return merged


def normalize_record(row, source, field_map, raw_ref):
    """把一条原始记录转成归一化记录。"""
    out = {f: "" for f in FIELDS}
    out["source"] = source
    out["tags"] = []
    out["comments"] = []
    for field, candidates in field_map.items():
        if field in ("tags", "comments"):
            out[field] = _parse_json_or_text(_pick(row, candidates))
        else:
            out[field] = _pick(row, candidates)
    if not out["ticket_id"]:
        return None
    if source != "local":
        out["ticket_id"] = "{}:{}".format(source, out["ticket_id"])
    for key in ("created_at", "updated_at", "closed_at"):
        parsed = parse_date(out[key])
        if parsed:
            out[key] = parsed
        elif out[key]:
            out[key] = ""
    out["raw_ref"] = raw_ref
    return out


def ingest(paths, out_path, source="local", config=None):
    """归一化并合并入库；返回统计。"""
    field_map = _field_map_from_config(config, source)
    records = {}
    order = []
    stats = {"files": 0, "rows": 0, "skipped_no_id": 0, "date_unparsed": 0,
             "missing_module": 0, "missing_description": 0, "updated": 0}
    out = Path(out_path)
    # 增量：已有库里的记录先读回来，本次导入的同 id 记录覆盖它
    if out.is_file():
        for line in out.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                existing = json.loads(line)
            except ValueError:
                continue
            tid = existing.get("ticket_id")
            if tid:
                records[tid] = existing
                order.append(tid)
    for path in paths:
        p = Path(path)
        if not p.is_file():
            raise ValueError("输入文件不存在: {}".format(path))
        rows, kind = _read_rows(p)
        stats["files"] += 1
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                stats["skipped_no_id"] += 1
                continue
            stats["rows"] += 1
            ref = "{}#{}:{}".format(p.name, kind, index + 1)
            record = normalize_record(row, source, field_map, ref)
            if record is None:
                stats["skipped_no_id"] += 1
                continue
            if row.get("created_at") or row.get("创建时间") or row.get("发现时间"):
                if not record["created_at"]:
                    stats["date_unparsed"] += 1
            if not record["module_raw"]:
                stats["missing_module"] += 1
            if not record["description"]:
                stats["missing_description"] += 1
            tid = record["ticket_id"]
            if tid in records:
                stats["updated"] += 1
            else:
                order.append(tid)
            records[tid] = record
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for tid in order:
            fh.write(json.dumps(records[tid], ensure_ascii=False) + "\n")
    stats["tickets"] = len(order)
    stats["out"] = str(out)
    return stats


# ---------------------------------------------------------------------------
# 时间线
# ---------------------------------------------------------------------------

def read_timeline(path):
    """读时间线 CSV，返回阶段列表。"""
    p = Path(path)
    if not p.is_file():
        return []
    rows = list(csv.DictReader(p.read_text(encoding="utf-8-sig").splitlines()))
    phases = []
    for row in rows:
        start = parse_date(row.get("start", ""))
        end = parse_date(row.get("end", ""))
        phases.append({
            "phase": (row.get("phase") or "").strip(),
            "start": start[:10] if start else "",
            "end": end[:10] if end else "",
            "milestone": (row.get("milestone") or "").strip(),
            "versions": [v.strip() for v in
                         re.split(r"[;；,，]", row.get("versions") or "") if v.strip()],
            "note": (row.get("note") or "").strip(),
        })
    return phases


def validate_timeline(phases):
    """校验时间线：重叠、空档、日期格式、重复名。"""
    issues = {"duplicate_phase": [], "overlap": [], "gap": [], "bad_date": [],
              "empty": []}
    seen = Counter()
    for phase in phases:
        if not phase["phase"]:
            issues["empty"].append(phase)
            continue
        seen[phase["phase"]] += 1
        if phase["start"] and not re.match(r"^\d{4}-\d{2}-\d{2}$", phase["start"]):
            issues["bad_date"].append(phase["phase"])
        if phase["end"] and phase["start"] and phase["end"] < phase["start"]:
            issues["bad_date"].append(phase["phase"] + ":end<start")
    issues["duplicate_phase"] = [name for name, count in seen.items() if count > 1]
    ordered = sorted((p for p in phases if p["start"]), key=lambda p: p["start"])
    for i in range(len(ordered) - 1):
        current, nxt = ordered[i], ordered[i + 1]
        if not current["end"]:
            continue
        if nxt["start"] <= current["end"]:
            issues["overlap"].append({
                "a": current["phase"], "b": nxt["phase"],
                "a_end": current["end"], "b_start": nxt["start"],
            })
        else:
            # 相邻两天（昨天结束、今天开始）不算空档
            end_day = date.fromisoformat(current["end"])
            next_day = date.fromisoformat(nxt["start"])
            if (next_day - end_day).days > 1:
                issues["gap"].append({
                    "a": current["phase"], "b": nxt["phase"],
                    "from": current["end"], "to": nxt["start"],
                })
    return issues


def locate_phase(phases, baseline_at, version_raw=""):
    """按时间线定位阶段；返回阶段信息与冲突标记。"""
    if not baseline_at:
        return {"phase": "未知", "confidence": "low", "conflict": False,
                "candidates": [], "evidence": ["无可用基准时间"]}
    day = baseline_at[:10]
    matched = []
    for phase in phases:
        if not phase["start"]:
            continue
        end = phase["end"] or "9999-12-31"
        if phase["start"] <= day <= end:
            matched.append(phase)
    version_hit = None
    if version_raw:
        for phase in phases:
            if version_raw in phase["versions"]:
                version_hit = phase["phase"]
                break
    if not matched:
        evidence = ["timeline:无区间命中({})".format(day)]
        if version_hit:
            return {"phase": version_hit, "phase_source": "version",
                    "confidence": "medium", "conflict": False, "candidates": [],
                    "evidence": evidence + ["version:{}命中{}".format(version_raw, version_hit)]}
        return {"phase": "未知", "phase_source": "none", "confidence": "low",
                "conflict": False, "candidates": [], "evidence": evidence}
    # 重叠时取最晚开始的
    matched.sort(key=lambda p: p["start"])
    chosen = matched[-1]
    conflict = len(matched) > 1 or (version_hit and version_hit != chosen["phase"])
    candidates = sorted({p["phase"] for p in matched} | ({version_hit} if version_hit else set()))
    confidence = "low" if conflict else ("high" if version_hit else "medium")
    evidence = ["timeline:{}..{}".format(chosen["start"], chosen["end"] or "进行中")]
    if version_hit:
        evidence.append("version:{}命中{}".format(version_raw, version_hit))
    result = {"phase": chosen["phase"], "phase_source": "timeline",
              "confidence": confidence, "conflict": conflict,
              "candidates": candidates if conflict else [], "evidence": evidence}
    if chosen["start"]:
        start = date.fromisoformat(chosen["start"])
        base = date.fromisoformat(day)
        result["relative_day"] = (base - start).days + 1
        if chosen["end"]:
            end = date.fromisoformat(chosen["end"])
            span = (end - start).days or 1
            result["phase_progress"] = min(100, max(0, round((base - start).days / span * 100)))
            result["days_to_milestone"] = (end - base).days
        else:
            result["phase_progress"] = None
            result["days_to_milestone"] = None
    return result


# ---------------------------------------------------------------------------
# 报表
# ---------------------------------------------------------------------------

def _read_jsonl(path):
    p = Path(path)
    if not p.is_file():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _label_value(section, dimension):
    """取一个维度上的标签值。

    阶段维度的标注是对象（{phase, confidence, evidence}），其它维度是字符串；
    这里统一成字符串，字典取同名字段。
    """
    if not isinstance(section, dict):
        return ""
    value = section.get(dimension)
    if isinstance(value, dict):
        value = value.get(dimension) or value.get("phase") or value.get("label")
    if value is None:
        return ""
    return str(value).strip()


def aggregate(labels, dimension, top_n=20, confirmed_only=False):
    """按维度统计分布。"""
    counter = Counter()
    total = 0
    unknown = 0
    for row in labels:
        state = (row.get("state") or "model")
        if confirmed_only and state != "confirmed":
            continue
        total += 1
        value = _label_value(row.get("review"), dimension) or \
            _label_value(row.get("model"), dimension)
        if not value:
            unknown += 1
            continue
        counter[value] += 1
    items = counter.most_common(top_n)
    rest = sum(count for _, count in counter.most_common()[top_n:])
    return {
        "dimension": dimension,
        "scope": "confirmed" if confirmed_only else "all",
        "total": total,
        "unknown": unknown,
        "top": [{"label": name, "count": count,
                 "ratio": round(count / total, 4) if total else 0.0}
                for name, count in items],
        "rest": {"label": "其余", "count": rest},
    }


def _fmt_table(rows, headers):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(out)


def build_report(tickets_path, labels_path, out_dir, day):
    """生成分析报告、标注明细 CSV、阶段明细 CSV。"""
    tickets = {t["ticket_id"]: t for t in _read_jsonl(tickets_path)}
    labels = _read_jsonl(labels_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    dims = ["module", "error_type", "root_cause", "responsibility", "phase"]
    aggregates = {d: aggregate(labels, d) for d in dims}

    # 标注明细 CSV
    label_csv = out / "labels_{}.csv".format(day)
    with label_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "ticket_id", "module", "module_source", "error_type", "root_cause",
            "responsibility", "phase", "phase_time", "phase_confidence",
            "confidence_module", "confidence_type", "confidence_rootcause",
            "confidence_phase", "state", "evidence", "review_by", "review_at",
        ])
        for row in labels:
            model = row.get("model") or {}
            review = row.get("review") or {}
            conf = model.get("confidence") or {}
            merged = {k: (review.get(k) or model.get(k) or "") for k in dims}
            writer.writerow([
                row.get("ticket_id", ""), merged["module"], model.get("module_source", ""),
                merged["error_type"], merged["root_cause"], merged["responsibility"],
                merged["phase"], model.get("phase_time", ""),
                model.get("phase_confidence", ""),
                conf.get("module", ""), conf.get("error_type", ""),
                conf.get("root_cause", ""), conf.get("phase", ""),
                row.get("state", "model"),
                "|".join(model.get("evidence") or []),
                review.get("by", ""), review.get("at", ""),
            ])

    # 阶段明细 CSV
    phase_csv = out / "phase_{}.csv".format(day)
    with phase_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["ticket_id", "phase", "baseline", "baseline_at", "relative_day",
                         "phase_progress", "days_to_milestone", "confidence", "conflict",
                         "candidates", "evidence"])
        for row in labels:
            model = row.get("model") or {}
            phase = model.get("phase") or {}
            writer.writerow([
                row.get("ticket_id", ""), phase.get("phase", ""),
                phase.get("baseline", ""), phase.get("baseline_at", ""),
                phase.get("relative_day", ""), phase.get("phase_progress", ""),
                phase.get("days_to_milestone", ""), phase.get("confidence", ""),
                "true" if phase.get("conflict") else "false",
                "|".join(phase.get("candidates") or []),
                "|".join(phase.get("evidence") or []),
            ])

    # 分析报告
    report = out / "analysis_{}.md".format(day)
    lines = ["# 历史问题单分析（{}）".format(day), ""]
    lines.append("## 1. 范围")
    lines.append("")
    lines.append("- 问题单总数：{}".format(len(tickets)))
    lines.append("- 已标注：{}".format(len(labels)))
    lines.append("- 确认（confirmed）：{}".format(
        sum(1 for r in labels if (r.get("state") == "confirmed"))))
    lines.append("")
    lines.append("## 2. 结论摘要")
    lines.append("")
    for dim, title in (("module", "模块"), ("error_type", "错误类型"),
                       ("root_cause", "根因"), ("phase", "阶段")):
        agg = aggregates[dim]
        top = agg["top"][:3]
        if not top:
            lines.append("- {}：无标注".format(title))
            continue
        lines.append("- {} Top3：{}".format(
            title, "；".join("{} ({})".format(i["label"], i["count"]) for i in top)))
    lines.append("")
    lines.append("## 3. 四维分布")
    lines.append("")
    for dim, title in (("module", "模块"), ("error_type", "错误类型"),
                       ("root_cause", "根因"), ("responsibility", "责任归属"),
                       ("phase", "阶段")):
        agg = aggregates[dim]
        lines.append("### {}".format(title))
        lines.append("")
        if not agg["top"]:
            lines.append("（无标注）")
            lines.append("")
            continue
        rows = [[i["label"], i["count"], "{:.1f}%".format(i["ratio"] * 100)]
                for i in agg["top"]]
        lines.append(_fmt_table(rows, ["标签", "条数", "占比"]))
        lines.append("")
        lines.append("其余：{} 条；未标注：{} 条；统计子集：{}。".format(
            agg["rest"]["count"], agg["unknown"], agg["scope"]))
        lines.append("")
    report.write_text("\n".join(lines), encoding="utf-8")

    return {
        "out_dir": str(out),
        "analysis": str(report),
        "labels_csv": str(label_csv),
        "phase_csv": str(phase_csv),
        "tickets": len(tickets),
        "labels": len(labels),
        "aggregates": aggregates,
    }


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def cmd_ingest(args):
    config = {}
    if args.config and Path(args.config).is_file():
        config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
    stats = ingest(args.input, args.out, source=args.source, config=config)
    return _out(stats)


def cmd_report(args):
    day = args.date or date.today().isoformat()
    result = build_report(args.tickets, args.labels, args.out, day)
    return _out(result)


def cmd_timeline(args):
    phases = read_timeline(args.timeline) if args.timeline else []
    if args.op == "list":
        return _out({"phases": phases, "count": len(phases)})
    issues = validate_timeline(phases)
    return _out({"count": len(phases), "issues": issues,
                 "ok": not any(issues.values())})


def cmd_selftest(_args):
    """内置自检：归一化、日期解析、时间线定位。"""
    assert parse_date("2024/03/05") == "2024-03-05T00:00:00"
    assert parse_date("2024年3月5日") == "2024-03-05T00:00:00"
    assert parse_date("not a date") is None
    assert normalize_key(" 所属模块 ") == "所属模块"
    phases = [{"phase": "a", "start": "2024-01-01", "end": "2024-02-01",
               "milestone": "", "versions": [], "note": ""}]
    hit = locate_phase(phases, "2024-01-15T00:00:00")
    assert hit["phase"] == "a" and hit["relative_day"] == 15, hit
    assert locate_phase(phases, "2024-05-01T00:00:00")["phase"] == "未知"
    return _out({"ok": True})


def main(argv=None):
    parser = argparse.ArgumentParser(description="dv-issue-analysis 离线工具")
    sub = parser.add_subparsers(dest="command")

    p_ingest = sub.add_parser("ingest", help="归一化并入库")
    p_ingest.add_argument("--input", action="append", required=True,
                           help="输入文件（可重复）")
    p_ingest.add_argument("--out", required=True, help="输出 tickets.jsonl")
    p_ingest.add_argument("--source", default="local",
                           choices=["local", "jira", "zentao", "gitlab"])
    p_ingest.add_argument("--config", default=None, help="config.json")
    p_ingest.set_defaults(func=cmd_ingest)

    p_report = sub.add_parser("report", help="生成报表")
    p_report.add_argument("--tickets", required=True)
    p_report.add_argument("--labels", default="")
    p_report.add_argument("--out", required=True)
    p_report.add_argument("--date", default="")
    p_report.set_defaults(func=cmd_report)

    p_timeline = sub.add_parser("timeline", help="时间线读/校验")
    p_timeline.add_argument("--op", default="list", choices=["list", "validate"])
    p_timeline.add_argument("--timeline", default="")
    p_timeline.set_defaults(func=cmd_timeline)

    p_self = sub.add_parser("selftest", help="内置自检")
    p_self.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001
        return _out({"ok": False, "error": "{}: {}".format(type(exc).__name__, exc)})


if __name__ == "__main__":
    sys.exit(main())
