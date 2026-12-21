#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-agent 环境自检。

检查跑 DV 流程所依赖的环境: EDA 工具、Verdi/NPI、Python、波形与覆盖率产物、
项目结构。输出 checklist, 缺什么一目了然。

用法:
    dv_doctor.py [--project DIR] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:  # Windows 控制台默认 GBK, 强制 UTF-8 避免中文乱码
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

EDA_BINARIES = ["vcs", "xrun", "vsim", "iverilog", "verdi", "bsub", "urg", "vcover"]
ENV_VARS = ["VERDI_HOME", "VCS_HOME", "MC_HOME", "XVERIF_HOME", "XWAVE_HOME", "XTRACE_HOME"]
PROJECT_MARKERS = ["Makefile", "filelist.f", "tb", "sim", "rtl"]


def which_all(names):
    found, missing = [], []
    for name in names:
        path = shutil.which(name)
        (found if path else missing).append({"name": name, "path": path})
    return found, missing


def check_project(root):
    root = Path(root)
    markers = []
    for name in PROJECT_MARKERS:
        markers.append({"name": name, "present": (root / name).exists()})
    artifacts = []
    for pattern, label in (("**/*.fsdb", "FSDB 波形"), ("**/*.vcd", "VCD 波形"),
                            ("**/merged.vdb", "覆盖率库"), ("**/*.log", "仿真日志"),
                            ("**/*.daidir", "设计数据库")):
        hits = list(root.glob(pattern))[:5]
        artifacts.append({"kind": label, "pattern": pattern, "count": len(list(root.glob(pattern))),
                          "examples": [str(p) for p in hits]})
    return {"root": str(root), "markers": markers, "artifacts": artifacts}


def main(argv=None):
    parser = argparse.ArgumentParser(description="dv-agent 环境自检")
    parser.add_argument("--project", default=os.getcwd(), help="DV 项目根目录")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    found, missing = which_all(EDA_BINARIES)
    env = []
    for name in ENV_VARS:
        value = os.environ.get(name)
        env.append({"name": name, "value": value, "present": bool(value)})

    python_ok = sys.version_info >= (3, 8)
    report = {
        "python": {"version": sys.version.split()[0], "ok": python_ok,
                   "executable": sys.executable},
        "eda_found": found,
        "eda_missing": missing,
        "env": env,
        "project": check_project(args.project),
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("[python] {} {}".format(report["python"]["version"],
                                  "OK" if python_ok else "TOO OLD (需要 >= 3.8)"))
    print("[eda]    可用: " + (", ".join(item["name"] for item in found) or "无"))
    print("[eda]    缺失: " + (", ".join(item["name"] for item in missing) or "无"))
    print("[env]    " + ", ".join("{}={}".format(item["name"], item["value"] or "-")
                                  for item in env))
    print("[project] 根目录 {}".format(report["project"]["root"]))
    for marker in report["project"]["markers"]:
        print("  {} {}".format("OK " if marker["present"] else "-- ", marker["name"]))
    for artifact in report["project"]["artifacts"]:
        print("  产物 {}: {} 个 ({})".format(artifact["kind"], artifact["count"],
                                          artifact["pattern"]))
    print()
    if not found:
        print("提示: 没有 EDA 工具时, 只能做计划/评审/日志与波形文件分析类工作;")
        print("      仿真与覆盖率相关结论需要真实跑过仿真才能给出。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
