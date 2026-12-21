#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-agent 内置日志分析器（log.* 逻辑动作的 `builtin` 后端）。

纯标准库实现，不依赖 xloc / dv_tools，可在无 EDA 环境的机器上运行。
给模型消费的是 JSON，给人看的是可选的文本/CSV。

三个子命令对应三个逻辑动作：
    log.triage    单个日志：首个错误、错误签名、时间点、上下文切片
    log.stats     单个日志：UVM_ERROR / UVM_FATAL / UVM_WARNING 计数与按签名分布
    log.regression  日志目录：按 test×seed 聚类，输出 failures.csv 与重跑命令

用法：
    dv_log.py triage    --log <path> [--context N] [--json|--text] [--out <path>]
    dv_log.py stats     --log <path> [--json|--text]
    dv_log.py regression --log-dir <dir> [--pattern <glob>] [--json|--text] [--out-csv <path>]
    dv_log.py signature --log <path> --line N      # 解释某一行被归到哪个签名（调试用）

日志格式假设（UVM 默认 report 格式）：
    UVM_ERROR <time> [ <path> ] <id> <message>
    UVM_FATAL ... / UVM_WARNING ...
时间字段形如 `  100.0 ns` 或 `@ 1000.0ns` 或 `[100ns]`；没有时间字段时 time=None。

只做“确定性提取”。签名归并规则见 SIGNATURE_RULES；匹配不到的报错归入 `OTHER:<type>`，
并在输出里保留原始消息，交给人或模型判断——不猜根因。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import OrderedDict
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# --------------------------------------------------------------------------
# 日志行解析
# --------------------------------------------------------------------------
# UVM 默认报告：`UVM_ERROR @ 100.0ns [PATH] ID [uvm_test_top.env.agent...] message`
# 容忍：时间列缺失、路径列缺失、id 列缺失、时间写法多样。
LINE_RE = re.compile(
    r"^(?P<sev>UVM_(?:FATAL|ERROR|WARNING|INFO))"
    r"(?:\s+@\s*(?P<time>[0-9]+(?:\.[0-9]+)?\s*(?:ps|ns|us|ms|s))?)?"
    r"(?:\s+\[\s*(?P<path>[^\]]*?)\s*\])?"
    # id 只认「全大写（可含数字/下划线）」这类报告 ID，如 SEQTIMEOUT / ID10 / SCBDATA。
    # 早期写法 [A-Za-z_][\w:/\-]* 会把消息首词（abort / timeout / X）吃掉，
    # 导致签名规则匹配不到、统计与签名全错。
    r"(?:\s+(?P<id>[A-Z][A-Z0-9_]{1,}))?"
    r"\s*(?P<msg>.*)$"
)

# 自定义 report 格式的判定：没有时间、没有 [path]、没有 ID，且消息是单个含连字符的长 token。
# 例：`UVM_ERROR custom-format-line-without-standard-fields` —— 视为未能解析，不纳入统计。
_CUSTOM_TOKEN = re.compile(r"^\S*-\S*$")

TIME_UNITS_PS = {"ps": 1.0, "ns": 1e3, "us": 1e6, "ms": 1e9, "s": 1e12}
NUMERIC_TOKEN = re.compile(r"0x[0-9a-fA-F]+|\b\d+\b")


def parse_time_ps(text):
    """把 `100.0 ns` 这类时间字符串换算成 ps（float）；解析不了返回 None。"""
    if not text:
        return None
    m = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(ps|ns|us|ms|s)\s*$", text)
    if not m:
        return None
    return float(m.group(1)) * TIME_UNITS_PS[m.group(2)]


def parse_line(line, lineno):
    """解析一行，是 UVM 报告行就返回 dict，否则返回 None。"""
    stripped = line.rstrip("\r\n")
    # 允许行首有空格；也允许 VCS 在行首加前缀（如 `//`、时间戳），用 search 找第一个 UVM_
    idx = stripped.find("UVM_")
    if idx < 0:
        return None
    m = LINE_RE.match(stripped[idx:])
    if not m:
        return None
    time_text = m.group("time")
    path = (m.group("path") or "").strip()
    ident = (m.group("id") or "").strip()
    msg = (m.group("msg") or "").strip()

    # 自定义格式判定：三要素（时间/path/id）全无，且消息是单个含连字符的长 token。
    # 这类行计为 unparsed，不进入统计——避免把格式不认识的行当成一条错误。
    if not time_text and not path and not ident and _CUSTOM_TOKEN.match(msg):
        return None

    return {
        "line": lineno,
        "severity": m.group("sev"),
        "time": time_text,
        "time_ps": parse_time_ps(time_text),
        "path": path,
        "id": ident,
        "msg": msg,
        "raw": stripped,
    }


# --------------------------------------------------------------------------
# 错误签名归并（与 dv-debug/references/triage_playbook.md 的签名表对齐）
# --------------------------------------------------------------------------
# 每条规则：name + 一个正则。规则按顺序匹配，命中即止。
# 数字、地址、字段值做泛化（替换成 N / X），避免同一根因的报错散成几十个签名。
SIGNATURE_RULES = [
    ("PKT_MISMATCH", re.compile(r"\b(?:packet|mismatch|expected|actual|compare|data\s+error)\b", re.I)),
    ("SEQ_TIMEOUT", re.compile(r"\b(?:timeout|timed\s*out|no\s+response|watchdog)\b", re.I)),
    ("ASSERT_FAIL", re.compile(r"\b(?:assert(?:ion)?|Assertion|property|covergroup|coverpoint)\b.*\b(?:fail|violation|error|triggered)\b", re.I)),
    ("X_PROP", re.compile(r"\b(?:X|unknown|don'?t\s+care|four\s+state|is_x|x_state)\b", re.I)),
    ("RESET", re.compile(r"\breset\b", re.I)),
    ("FIFO", re.compile(r"\b(?:fifo|queue|overflow|underflow|full|empty)\b", re.I)),
    ("ADDR", re.compile(r"\b(?:address|addr)\b", re.I)),
    ("CFG", re.compile(r"\b(?:config|cfg|register|reg\s*write|reg\s*read)\b", re.I)),
]

# 签名里的“对象”：从消息里抽出用于区分同类型不同对象的标识
_ID_TOKEN = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z0-9_.]+)\b")  # 层次路径 tb_top.u_x.y


def generalize(msg):
    """把数字/十六进制值泛化，让同根因的报错落到同一签名。"""
    s = NUMERIC_TOKEN.sub("N", msg)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def signature_of(rec):
    """返回 (signature_name, object_key)。匹配不到归 OTHER:<severity>。"""
    msg = rec["msg"]
    for name, rx in SIGNATURE_RULES:
        if rx.search(msg):
            obj = ""
            m = _ID_TOKEN.search(msg)
            if m:
                obj = m.group(1)
            elif rec["id"]:
                obj = rec["id"]
            return name, obj
    return "OTHER", ""


# --------------------------------------------------------------------------
# triage：单日志 → 首个错误 + 签名 + 切片
# --------------------------------------------------------------------------

def read_log(path):
    """逐行读日志，容忍非 UTF-8 字节（errors='replace'），返回 (records, meta)。"""
    p = Path(path)
    records = []
    meta = {
        "path": str(p),
        "size_bytes": p.stat().st_size if p.is_file() else None,
        "line_count": 0,
        "unparsed_uvm_lines": 0,
    }
    if not p.is_file():
        return records, meta
    with p.open("r", encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, start=1):
            meta["line_count"] = lineno
            if "UVM_" not in line:
                continue
            rec = parse_line(line, lineno)
            if rec is None:
                meta["unparsed_uvm_lines"] += 1
                continue
            records.append(rec)
    return records, meta


def cluster_signatures(records, severities=("UVM_ERROR", "UVM_FATAL")):
    """把记录按签名聚合。返回 OrderedDict：sig_key → {signature, object, count, first}。"""
    clusters = OrderedDict()
    for rec in records:
        if rec["severity"] not in severities:
            continue
        name, obj = signature_of(rec)
        key = "{}@{}".format(name, obj) if obj else name
        if key not in clusters:
            clusters[key] = {
                "signature": name,
                "object": obj,
                "count": 0,
                "first_line": rec["line"],
                "first_time": rec["time"],
                "first_time_ps": rec["time_ps"],
                "example": generalize(rec["msg"])[:160],
            }
        clusters[key]["count"] += 1
        # 首个以时间为准；时间缺失时以行号为准
        cur = clusters[key]
        cand = (rec["time_ps"] is not None, rec["time_ps"] if rec["time_ps"] is not None else rec["line"])
        cur_c = (cur["first_time_ps"] is not None, cur["first_time_ps"] if cur["first_time_ps"] is not None else cur["first_line"])
        # 若候选有时间而当前没有 → 换；两者都有时间且候选更早 → 换
        if cand[0] and (not cur_c[0] or cand[1] < cur_c[1]):
            cur.update(first_line=rec["line"], first_time=rec["time"], first_time_ps=rec["time_ps"])
    # 按首个时间排序（无时间的按行号，放在有时间之后）
    def sort_key(item):
        c = item[1]
        return (0, c["first_time_ps"]) if c["first_time_ps"] is not None else (1, float(c["first_line"]))
    return OrderedDict(sorted(clusters.items(), key=sort_key))


def first_error(records, severities=("UVM_ERROR", "UVM_FATAL")):
    for rec in records:
        if rec["severity"] in severities:
            return rec
    return None


def context_slice(path, line, before=5, after=10, max_line_len=200):
    """取某行前后 N 行；超长行截断，返回 [(lineno, text)]。"""
    out = []
    if not path or not line:
        return out
    lo, hi = max(1, line - before), line + after
    with Path(path).open("r", encoding="utf-8", errors="replace") as fh:
        for lineno, text in enumerate(fh, start=1):
            if lineno < lo:
                continue
            if lineno > hi:
                break
            out.append((lineno, text.rstrip("\r\n")[:max_line_len]))
    return out


def triage(path, before=5, after=10):
    records, meta = read_log(path)
    clusters = cluster_signatures(records)
    first = first_error(records)
    result = {
        "action": "log.triage",
        "backend": "builtin",
        "log": meta,
        "summary": {
            "UVM_FATAL": sum(1 for r in records if r["severity"] == "UVM_FATAL"),
            "UVM_ERROR": sum(1 for r in records if r["severity"] == "UVM_ERROR"),
            "UVM_WARNING": sum(1 for r in records if r["severity"] == "UVM_WARNING"),
            "signatures": len(clusters),
        },
        "first_error": None,
        "signatures": list(clusters.values()),
        "context": [],
        "notes": [],
    }
    if first is None:
        result["notes"].append("未找到 UVM_ERROR/UVM_FATAL：可能是编译期失败、日志为空或格式非 UVM 默认报告；请人工确认。")
        return result
    result["first_error"] = {k: first[k] for k in ("line", "severity", "time", "time_ps", "path", "id", "msg")}
    result["context"] = [{"line": n, "text": t} for n, t in context_slice(path, first["line"], before, after)]
    if meta["unparsed_uvm_lines"]:
        result["notes"].append("{} 行含 UVM_ 但未能解析（可能是自定义 report 格式），未纳入统计。".format(meta["unparsed_uvm_lines"]))
    # 路径压缩：日志里同一路径重复上百次，只在签名对象里保留一份
    return result


def triage_text(result):
    """人看的文本版：首个错误 + 签名表 + 上下文切片。"""
    lines = []
    log = result["log"]
    lines.append("日志: {} ({} bytes, {} 行)".format(log["path"], log["size_bytes"], log["line_count"]))
    s = result["summary"]
    lines.append("统计: UVM_FATAL={} UVM_ERROR={} UVM_WARNING={} 签名={}".format(
        s["UVM_FATAL"], s["UVM_ERROR"], s["UVM_WARNING"], s["signatures"]))
    fe = result["first_error"]
    if fe:
        lines.append("首个错误: L{line} {severity} @{time} [{path}] {id} {msg}".format(**{**fe, "time": fe["time"] or "?"}))
        lines.append("")
        lines.append("签名（按首个出现时间排序）:")
        for c in result["signatures"]:
            key = "{}@{}".format(c["signature"], c["object"]) if c["object"] else c["signature"]
            lines.append("  {:<32} x{:<4} first=L{} @{}".format(key, c["count"], c["first_line"], c["first_time"] or "?"))
            lines.append("      e.g. {}".format(c["example"]))
        lines.append("")
        lines.append("上下文（首个错误前后）:")
        for row in result["context"]:
            mark = ">>" if row["line"] == fe["line"] else "  "
            lines.append("{} L{:<6} {}".format(mark, row["line"], row["text"]))
    for n in result["notes"]:
        lines.append("注意: {}".format(n))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# stats：单日志 → 计数与按签名分布
# --------------------------------------------------------------------------

def stats(path):
    records, meta = read_log(path)
    clusters = cluster_signatures(records, severities=("UVM_ERROR", "UVM_FATAL", "UVM_WARNING"))
    by_sev = OrderedDict((k, 0) for k in ("UVM_FATAL", "UVM_ERROR", "UVM_WARNING", "UVM_INFO"))
    for r in records:
        if r["severity"] in by_sev:
            by_sev[r["severity"]] += 1
    return {
        "action": "log.stats",
        "backend": "builtin",
        "log": meta,
        "by_severity": by_sev,
        "by_signature": list(clusters.values()),
        "notes": ["{} 行含 UVM_ 但未能解析".format(meta["unparsed_uvm_lines"])] if meta["unparsed_uvm_lines"] else [],
    }


def stats_text(result):
    out = ["日志: {}".format(result["log"]["path"])]
    for k, v in result["by_severity"].items():
        out.append("  {:<12} {}".format(k, v))
    out.append("按签名:")
    for c in result["by_signature"]:
        key = "{}@{}".format(c["signature"], c["object"]) if c["object"] else c["signature"]
        out.append("  {:<32} x{:<4} first=L{}".format(key, c["count"], c["first_line"]))
    out.extend("注意: " + n for n in result["notes"])
    return "\n".join(out)


# --------------------------------------------------------------------------
# regression：日志目录 → 按 test×seed 聚类 + failures.csv + 重跑命令
# --------------------------------------------------------------------------
# 常见命名：<test>_<seed>.log / <test>_seed<seed>.log / <test>.log；拿不到就整文件名当 test，seed=None
_FILENAME_RE = re.compile(
    r"^(?P<test>.+?)"
    r"(?:[_\-]?seed[_\-]?(?P<seed>\d+)|[_\-](?P<seed2>\d+))?"
    r"$",
    re.I,
)


def parse_test_seed(filename):
    name = Path(filename).name
    stem = Path(name).stem
    m = _FILENAME_RE.match(stem)
    if not m:
        return stem, None
    test = m.group("test") or stem
    seed = m.group("seed") or m.group("seed2")
    return test, int(seed) if seed else None


def regression(log_dir, pattern="*.log", rerun_template=None):
    p = Path(log_dir)
    files = sorted(p.glob(pattern)) if p.is_dir() else []
    rows = []
    for f in files:
        records, meta = read_log(f)
        fe = first_error(records)
        clusters = cluster_signatures(records)
        test, seed = parse_test_seed(f.name)
        # 代表签名：首个错误的签名；没有错误就是 PASS
        rep_sig, rep_obj = ("", "")
        if fe:
            rep_sig, rep_obj = signature_of(fe)
        rows.append({
            "file": f.name,
            "test": test,
            "seed": seed,
            "status": "FAIL" if fe else "PASS",
            "UVM_ERROR": sum(1 for r in records if r["severity"] == "UVM_ERROR"),
            "UVM_FATAL": sum(1 for r in records if r["severity"] == "UVM_FATAL"),
            "first_error_line": fe["line"] if fe else "",
            "first_error_time": (fe["time"] or "") if fe else "",
            "signature": rep_sig,
            "signature_object": rep_obj,
            "signatures": ";".join(
                "{}@{}".format(c["signature"], c["object"]) if c["object"] else c["signature"]
                for c in clusters.values()),
            "first_error_msg": generalize(fe["msg"])[:120] if fe else "",
        })
    # 按 test 聚类：哪些 test 在哪些 seed 下失败 → 稳定失败 vs 偶发
    by_test = OrderedDict()
    for r in rows:
        t = by_test.setdefault(r["test"], {"runs": 0, "fails": 0, "seeds_fail": [], "signatures": set()})
        t["runs"] += 1
        if r["status"] == "FAIL":
            t["fails"] += 1
            if r["seed"] is not None:
                t["seeds_fail"].append(r["seed"])
            if r["signature"]:
                t["signatures"].add(r["signature"])
    summary = []
    for test, t in by_test.items():
        kind = "PASS"
        if t["fails"] == t["runs"]:
            kind = "ALWAYS_FAIL"
        elif t["fails"] > 0:
            kind = "FLAKY"
        summary.append({
            "test": test, "runs": t["runs"], "fails": t["fails"], "kind": kind,
            "fail_seeds": sorted(t["seeds_fail"]), "signatures": sorted(t["signatures"]),
        })
    summary.sort(key=lambda x: (x["kind"] == "PASS", -x["fails"], x["test"]))
    reruns = []
    if rerun_template:
        for r in rows:
            if r["status"] == "FAIL":
                reruns.append(rerun_template.format(test=r["test"], seed=r["seed"] if r["seed"] is not None else "", file=r["file"]))
    return {
        "action": "log.regression",
        "backend": "builtin",
        "log_dir": str(p),
        "pattern": pattern,
        "total": len(rows),
        "fail": sum(1 for r in rows if r["status"] == "FAIL"),
        "pass": sum(1 for r in rows if r["status"] == "PASS"),
        "by_test": summary,
        "rows": rows,
        "rerun_commands": reruns,
        "notes": [] if rows else ["目录里没有匹配 {} 的日志文件".format(pattern)],
    }


REGRESSION_CSV_FIELDS = ["file", "test", "seed", "status", "UVM_ERROR", "UVM_FATAL",
                        "first_error_line", "first_error_time", "signature", "signature_object",
                        "signatures", "first_error_msg"]


def write_csv(rows, path):
    with Path(path).open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=REGRESSION_CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def regression_text(result):
    out = ["目录: {} ({} 个日志, {} 失败 / {} 通过)".format(result["log_dir"], result["total"], result["fail"], result["pass"])]
    out.append("按 test:")
    for t in result["by_test"]:
        out.append("  {:<12} {:<10} {}/{} 失败  seeds={}  sigs={}".format(
            t["test"], t["kind"], t["fails"], t["runs"], ",".join(map(str, t["fail_seeds"])) or "-",
            ",".join(t["signatures"]) or "-"))
    if result["rerun_commands"]:
        out.append("重跑命令:")
        out.extend("  " + c for c in result["rerun_commands"])
    out.extend("注意: " + n for n in result["notes"])
    return "\n".join(out)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _emit(result, as_json, text_fn, out_path):
    payload = json.dumps(result, ensure_ascii=False, indent=2) if as_json else text_fn(result)
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="dv_log.py", description="dv-agent 内置日志分析（log.* 的 builtin 后端）")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("triage", help="单日志：首个错误、签名、上下文（log.triage）")
    p.add_argument("--log", required=True)
    p.add_argument("--context", type=int, default=5, help="首个错误前 N 行（默认 5）")
    p.add_argument("--after", type=int, default=10, help="首个错误后 N 行（默认 10）")
    p.add_argument("--json", action="store_true", help="输出 JSON（默认）")
    p.add_argument("--text", action="store_true", help="输出人看的文本")
    p.add_argument("--out", help="同时写入文件")

    p = sub.add_parser("stats", help="单日志：计数与按签名分布（log.stats）")
    p.add_argument("--log", required=True)
    p.add_argument("--json", action="store_true")
    p.add_argument("--text", action="store_true")
    p.add_argument("--out")

    p = sub.add_parser("regression", help="日志目录：聚类 + failures.csv + 重跑命令（log.regression）")
    p.add_argument("--log-dir", required=True)
    p.add_argument("--pattern", default="*.log")
    p.add_argument("--rerun", help="重跑命令模板，如 'make run TEST={test} SEED={seed}'")
    p.add_argument("--json", action="store_true")
    p.add_argument("--text", action="store_true")
    p.add_argument("--out")
    p.add_argument("--out-csv", help="把逐日志明细写成 CSV（failures.csv）")

    p = sub.add_parser("signature", help="调试用：解释某行会被归到哪个签名")
    p.add_argument("--log", required=True)
    p.add_argument("--line", type=int, required=True)
    p.add_argument("--text", action="store_true", help="仅保留参数以便统一处理；signature 恒输出 JSON")

    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 1

    as_json = not getattr(args, "text", False)  # 默认 JSON
    if args.cmd == "triage":
        if not Path(args.log).is_file():
            print("日志不存在: {}".format(args.log), file=sys.stderr)
            return 2
        r = triage(args.log, before=args.context, after=args.after)
        return _emit(r, as_json, triage_text, args.out)
    if args.cmd == "stats":
        if not Path(args.log).is_file():
            print("日志不存在: {}".format(args.log), file=sys.stderr)
            return 2
        r = stats(args.log)
        return _emit(r, as_json, stats_text, args.out)
    if args.cmd == "regression":
        if not Path(args.log_dir).is_dir():
            print("目录不存在: {}".format(args.log_dir), file=sys.stderr)
            return 2
        r = regression(args.log_dir, pattern=args.pattern, rerun_template=args.rerun)
        if args.out_csv:
            write_csv(r["rows"], args.out_csv)
        return _emit(r, as_json, regression_text, args.out)
    if args.cmd == "signature":
        with Path(args.log).open("r", encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, start=1):
                if lineno == args.line:
                    rec = parse_line(line, lineno)
                    if rec is None:
                        print("L{} 不是可解析的 UVM 报告行".format(lineno))
                        return 1
                    name, obj = signature_of(rec)
                    print(json.dumps({"line": lineno, "severity": rec["severity"], "msg": rec["msg"],
                                      "generalized": generalize(rec["msg"]), "signature": name, "object": obj},
                                     ensure_ascii=False, indent=2))
                    return 0
        print("没有第 {} 行".format(args.line), file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
