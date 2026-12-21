#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-agent 工具链解析器。

把「逻辑动作」(如 wave.value / sim.compile) 解析成当前配置下可执行的命令。
纯标准库实现，可在无 EDA 环境的机器上运行。

用法:
    dv_tool.py list [--action SUBSTR]
    dv_tool.py resolve --action ACTION [--backend NAME] [--config PATH]
    dv_tool.py doctor [--config PATH]
    dv_tool.py mcp-config [--config PATH] [--server NAME]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:  # Windows 控制台默认 GBK, 强制 UTF-8 避免中文乱码
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# 自带日志分析器与 dv_tool.py 同目录，随 skill 分发
_DV_LOG_SCRIPT = Path(__file__).resolve().parent / "dv_log.py"

# --------------------------------------------------------------------------
# 逻辑动作 -> 类别
# --------------------------------------------------------------------------
ACTION_CATEGORY = {
    "sim.compile": "simulator",
    "sim.run": "simulator",
    "sim.regression": "simulator",
    "sim.wave": "simulator",
    "sim.clean": "simulator",
    "wave.open": "waveform",
    "wave.value": "waveform",
    "wave.scope": "waveform",
    "wave.list": "waveform",
    "wave.txn": "waveform",
    "wave.event": "waveform",
    "wave.changes": "waveform",
    "db.driver": "design",
    "db.load": "design",
    "cov.tests": "coverage",
    "cov.metrics": "coverage",
    "cov.scope": "coverage",
    "cov.holes": "coverage",
    "log.triage": "log",
    "log.stats": "log",
    "log.regression": "log",
    "bit.eval": "bit",
    "bit.slice": "bit",
    "bit.conv": "bit",
    "sva.list": "assertion",
    "sva.explain": "assertion",
    "eda.run": "eda",
}

CATEGORY_TOOL_KEY = {
    "design": "design",
    "coverage": "coverage",
    "log": "log",
    "bit": "bit",
    "assertion": "assertion",
    "eda": "eda",
}

DEFAULT_TOOL_BACKEND = {
    "design": "xdebug",
    "coverage": "xcov",
    # builtin 随 skill 分发、永远可用，作为默认；xloc / dv_tools 为可选增强
    "log": "builtin",
    "bit": "xbit",
    "assertion": "xsva",
    "eda": "xeda-runner",
}

# --------------------------------------------------------------------------
# 后端定义: 每个后端给出逻辑动作 -> 命令模板
# --------------------------------------------------------------------------
SIMULATORS = {
    "vcs": {
        "label": "Synopsys VCS",
        "kind": "cli",
        "binary": "vcs",
        "commands": {
            "sim.compile": "vcs -full64 -sverilog -f {file_list} -top {top} -o {simv} -debug_access+all -assert svaext",
            "sim.run": "{simv} +UVM_TESTNAME={test} +ntb_random_seed={seed} +fsdbfile={wave} +fsdbdumpvars -l {log} {plusargs}",
            "sim.regression": "for t in {test_list}; do {simv} +UVM_TESTNAME=$t +ntb_random_seed={seed} -l {log}; done",
            "sim.wave": "+fsdbfile={wave} +fsdbdumpvars",
            "sim.clean": "rm -rf {simv}.daidir {simv}.vpd {wave}",
        },
    },
    "xcelium": {
        "label": "Cadence Xcelium",
        "kind": "cli",
        "binary": "xrun",
        "commands": {
            "sim.compile": "xrun -64bit -sv -f {file_list} -top {top} -elaborate -access +rwc -assert svaext",
            "sim.run": "xrun -64bit -R -svseed {seed} +UVM_TESTNAME={test} -access +rwc -l {log} {plusargs}",
            "sim.regression": "xrun -f run_regression.f -l {log}",
            "sim.wave": "-access +rwc -shm",
            "sim.clean": "rm -rf xcelium.d xrun.history xrun.log {wave}",
        },
    },
    "questa": {
        "label": "Siemens Questa",
        "kind": "cli",
        "binary": "vsim",
        "commands": {
            "sim.compile": "vlib work && vmap work work && vlog -sv -f {file_list} -top {top}",
            "sim.run": "vsim -c -sv_seed {seed} {top} -do \"run -all; quit -f\" +UVM_TESTNAME={test} -l {log} {plusargs}",
            "sim.regression": "vsim -c {top} -do run_regression.do -l {log}",
            "sim.wave": "+WLF={wave}",
            "sim.clean": "rm -rf work transcript vsim.wlf {wave}",
        },
    },
    "iverilog": {
        "label": "Icarus Verilog",
        "kind": "cli",
        "binary": "iverilog",
        "commands": {
            "sim.compile": "iverilog -g2012 -s {top} -o {simv} -f {file_list}",
            "sim.run": "vvp {simv} +UVM_TESTNAME={test} +ntb_random_seed={seed} {plusargs}",
            "sim.regression": "for t in {test_list}; do vvp {simv} +UVM_TESTNAME=$t; done",
            "sim.wave": "+vcd",
            "sim.clean": "rm -f {simv} dump.vcd {wave}",
        },
    },
}

WAVEFORM = {
    "xwave": {
        "label": "xwave (Synopsys NPI FSDB CLI)",
        "kind": "cli",
        "binary": "tools/xwave-env",
        "commands": {
            "wave.open": "tools/xwave-env open {fsdb} --name {sess}",
            "wave.value": "tools/xwave-env value {sig} {time} -s {sess}",
            "wave.scope": "tools/xwave-env scope {sig} -recursive -json -s {sess}",
            "wave.list": "tools/xwave-env list new {list} && tools/xwave-env list add {sig} -l {list} && tools/xwave-env list value {time} -l {list} -json",
            "wave.txn": "tools/xwave-env txn {protocol} -s {sess} -b {b} -e {e} -json",
            "wave.event": "tools/xwave-env event valid_ready -s {sess} -b {b} -e {e} -json",
            "wave.changes": "tools/xwave-env changes {sig} -s {sess} -b {b} -e {e} -json",
        },
    },
    "xdebug": {
        "label": "xdebug (xwave+xtrace 合并入口, JSON 协议)",
        "kind": "cli",
        "binary": "tools/xdebug",
        "commands": {
            "wave.open": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"session.open\",\"target\":{\"fsdb\":\"{fsdb}\"},\"args\":{\"name\":\"{sess}\"}}' | tools/xdebug --json -",
            "wave.value": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"wave.value\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\",\"time\":\"{time}\"}}' | tools/xdebug --json -",
            "wave.scope": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"wave.scope\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\"}}' | tools/xdebug --json -",
            "wave.list": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"wave.list_value\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"time\":\"{time}\",\"list\":\"{list}\"}}' | tools/xdebug --json -",
            "wave.txn": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"txn.{protocol}\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"time_start\":\"{b}\",\"time_end\":\"{e}\"}}' | tools/xdebug --json -",
            "wave.event": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"event.valid_ready\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\",\"ready\":\"{ready}\"}}' | tools/xdebug --json -",
            "wave.changes": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"wave.changes\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\"}}' | tools/xdebug --json -",
            "db.driver": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"trace.driver\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\"}}' | tools/xdebug --json -",
            "db.load": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"trace.load\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\"}}' | tools/xdebug --json -",
        },
    },
    "wave-mcp": {
        "label": "wave-mcp (MCP 波形服务)",
        "kind": "mcp",
        "server": "wave-mcp",
        "commands": {
            "wave.open": "mcp:wave-mcp.wave_open(fsdb={fsdb}, session={sess})",
            "wave.value": "mcp:wave-mcp.wave_value(signal={sig}, time={time}, session={sess})",
            "wave.scope": "mcp:wave-mcp.wave_scope(path={sig}, recursive=true, session={sess})",
            "wave.list": "mcp:wave-mcp.wave_list_add(signal={sig}, list={list}) ; mcp:wave-mcp.wave_list_value(list={list}, time={time})",
            "wave.txn": "mcp:wave-mcp.wave_txn(protocol={protocol}, session={sess}, begin={b}, end={e})",
            "wave.event": "mcp:wave-mcp.wave_event(signal={sig}, ready={ready}, session={sess})",
            "wave.changes": "mcp:wave-mcp.wave_changes(signal={sig}, begin={b}, end={e}, session={sess})",
        },
    },
    "verdi": {
        "label": "Synopsys Verdi (GUI/导出)",
        "kind": "cli",
        "binary": "verdi",
        "commands": {
            "wave.open": "verdi -ssf {fsdb}",
            "wave.value": "verdi -ssf {fsdb} -f {export_script}",
            "wave.scope": "fsdb2vcd {fsdb} -o {vcd} && grep -n {sig} {vcd} | head -50",
            "wave.list": "fsdb2vcd {fsdb} -o {vcd}",
            "wave.txn": "echo 'Verdi GUI 无事务级 CLI；导出 FSDB->VCD 后用其它工具解析'",
            "wave.event": "echo 'Verdi GUI 无事件检测 CLI；建议改用 wave-mcp / xwave'",
            "wave.changes": "fsdb2vcd {fsdb} -o {vcd}",
        },
    },
}

TOOL_BACKENDS = {
    "xdebug": {
        "label": "xdebug",
        "kind": "cli",
        "binary": "tools/xdebug",
        "commands": {
            "db.driver": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"trace.driver\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\"}}' | tools/xdebug --json -",
            "db.load": "printf '{\"api_version\":\"xdebug.v1\",\"action\":\"trace.load\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"signal\":\"{sig}\"}}' | tools/xdebug --json -",
        },
    },
    "xtrace": {
        "label": "xtrace (Synopsys NPI 设计库追踪)",
        "kind": "cli",
        "binary": "tools/xtrace-env",
        "commands": {
            "db.driver": "tools/xtrace-env driver {sig} -s {sess} -json",
            "db.load": "tools/xtrace-env load {sig} -s {sess} -json",
        },
    },
    "xcov": {
        "label": "xcov (VCS/Verdi coverage database)",
        "kind": "cli",
        "binary": "tools/xcov",
        "commands": {
            "cov.tests": "printf '{\"api_version\":\"xcov.v1\",\"action\":\"tests.list\",\"target\":{\"session\":\"{sess}\"}}' | tools/xcov --json -",
            "cov.metrics": "printf '{\"api_version\":\"xcov.v1\",\"action\":\"metrics.list\",\"target\":{\"session\":\"{sess}\"}}' | tools/xcov --json -",
            "cov.scope": "printf '{\"api_version\":\"xcov.v1\",\"action\":\"scope.summary\",\"target\":{\"session\":\"{sess}\"}}' | tools/xcov --json -",
            "cov.holes": "printf '{\"api_version\":\"xcov.v1\",\"action\":\"scope.children\",\"target\":{\"session\":\"{sess}\"},\"args\":{\"path\":\"{path}\"}}' | tools/xcov --json -",
        },
    },
    "xloc": {
        "label": "xloc (UVM 日志位置压缩)",
        "kind": "cli",
        "binary": "tools/xloc",
        "commands": {
            "log.triage": "tools/xloc compress --input {log} --output {log}.xloc.jsonl",
            "log.stats": "tools/xloc stats {log}",
            "log.regression": "tools/xloc stats {log_dir}/*",
        },
    },
    "dv_tools": {
        "label": "dv_tools (本地 Python 工具包)",
        "kind": "cli",
        "binary": "python3",
        "commands": {
            "log.triage": "python3 {dv_tools_dir}/log_analysis.py -c {dv_tools_config} -f {log}",
            "log.stats": "python3 {dv_tools_dir}/regression_analysis.py -c {dv_tools_config} -d {log_dir}",
            "log.regression": "python3 {dv_tools_dir}/regression_analysis.py -c {dv_tools_config} -d {log_dir}",
        },
    },
    "builtin": {
        # 随本 skill 分发，不依赖 xloc / dv_tools，任何机器上都可用。
        # 没有 EDA 后端时这是 log.* 的兜底路径。
        "label": "builtin (dv-agent 自带日志分析器)",
        "kind": "builtin",
        "binary": str(_DV_LOG_SCRIPT),
        "commands": {
            "log.triage": "python3 {dv_log_script} triage --log {log}",
            "log.stats": "python3 {dv_log_script} stats --log {log}",
            "log.regression": "python3 {dv_log_script} regression --log-dir {log_dir}",
        },
    },
    "xbit": {
        "label": "xbit (SV 语义位运算)",
        "kind": "cli",
        "binary": "xbit",
        "commands": {
            "bit.eval": "xbit eval \"{expr}\" {vars}",
            "bit.slice": "xbit slice \"{literal}\" {hi} {lo}",
            "bit.conv": "xbit conv \"{literal}\"",
        },
    },
    "xsva": {
        "label": "xsva (SVA 结构化 IR)",
        "kind": "cli",
        "binary": "xsva",
        "commands": {
            "sva.list": "xsva list --file {sva_file}",
            "sva.explain": "xsva explain --file {sva_file} --property {property}",
        },
    },
    "xeda-runner": {
        "label": "xeda-runner (白名单 EDA 命令执行器)",
        "kind": "cli",
        "binary": "xeda-runner",
        "commands": {
            "eda.run": "xeda-runner run --action {action_name} --target {target} {options}",
        },
    },
}


# --------------------------------------------------------------------------
# 配置
# --------------------------------------------------------------------------
DEFAULT_CONFIG = {
    "project": {"name": "", "make_targets": {}, "file_list": ""},
    "simulator": "vcs",
    "waveform": "xwave",
    "tools": dict(DEFAULT_TOOL_BACKEND),
    "paths": {
        "workdir": "sim",
        "simv": "sim/simv",
        "top": "tb_top",
        "test": "",
        "seed": "1",
        "wave": "sim/wave/waves.fsdb",
        "fsdb": "",
        "log": "sim/logs/sim.log",
        "log_dir": "sim/logs",
        "vdb": "sim/merged.vdb",
        "sess": "dv",
        "dv_tools_dir": "",
        "dv_tools_config": "",
    },
    "mcp": {"servers": {}},
}

# --------------------------------------------------------------------------
# 配置 schema（JSON Schema draft 2020-12 子集）
#
# 这里是唯一的真源：config/dv-agent.config.schema.json 由 scripts/gen_schema.py
# 从本定义生成，编辑器提示与运行时校验因此不会漂移。
# 校验用自带的迷你校验器实现，不依赖第三方库，保证在裸 DV 机器上也能跑。
# --------------------------------------------------------------------------
_PATH_KEYS = ["workdir", "simv", "top", "test", "seed", "wave", "fsdb", "log",
              "log_dir", "vdb", "sess", "dv_tools_dir", "dv_tools_config"]
_MAKE_TARGET_KEYS = ["sim.compile", "sim.run", "sim.regression", "sim.wave", "sim.clean"]

CONFIG_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "dv-agent 工具链配置",
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "project": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "name": {"type": "string"},
                "root": {"type": "string"},
                "file_list": {"type": "string"},
                "make_targets": {
                    "type": "object",
                    "propertyNames": {"enum": _MAKE_TARGET_KEYS},
                    "additionalProperties": {"type": "string"},
                },
            },
        },
        "simulator": {"type": "string", "enum": list(SIMULATORS)},
        "waveform": {"type": "string", "enum": list(WAVEFORM)},
        "tools": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "design": {"type": "string", "enum": ["xtrace", "xdebug"]},
                "coverage": {"type": "string", "enum": ["xcov"]},
                "log": {"type": "string", "enum": ["builtin", "xloc", "dv_tools"]},
                "bit": {"type": "string", "enum": ["xbit"]},
                "assertion": {"type": "string", "enum": ["xsva"]},
                "eda": {"type": "string", "enum": ["xeda-runner"]},
            },
        },
        "paths": {
            "type": "object",
            "additionalProperties": False,
            "properties": {key: {"type": "string"} for key in _PATH_KEYS},
        },
        "mcp": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "servers": {
                    "type": "object",
                    "additionalProperties": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string"},
                            "command": {"type": "string"},
                            "args": {"type": "array", "items": {"type": "string"}},
                            "env": {"type": "object", "additionalProperties": {"type": "string"}},
                        },
                    },
                }
            },
        },
    },
}


def validate_config(config, schema=None):
    """按 schema 校验配置，返回 (errors, warnings)。

    迷你校验器只支持本 schema 用到的关键字: type/properties/enum/
    additionalProperties/propertyNames/items。
    """
    schema = schema or CONFIG_SCHEMA
    errors, warnings = [], []

    def check_object(node, value, path, spec):
        props = spec.get("properties", {})
        allow_extra = spec.get("additionalProperties", True)
        if isinstance(allow_extra, dict):
            for key, item in value.items():
                if key not in props:
                    check_node(item, path + "." + key, allow_extra)
        else:
            for key in value:
                if key not in props:
                    errors.append("未知配置项: {}（可用: {}）".format(
                        path + "." + key, ", ".join(sorted(props)) or "无"))
        for key, sub in props.items():
            if key in value:
                check_node(value[key], path + "." + key, sub)

    def check_node(value, path, spec):
        expected = spec.get("type")
        if expected == "object":
            if not isinstance(value, dict):
                errors.append("{} 应为对象, 实际是 {}".format(path, type(value).__name__))
                return
            check_object(node=value, value=value, path=path, spec=spec)
        elif expected == "string":
            if not isinstance(value, str):
                errors.append("{} 应为字符串, 实际是 {}".format(path, type(value).__name__))
        elif expected == "array":
            if not isinstance(value, list):
                errors.append("{} 应为数组, 实际是 {}".format(path, type(value).__name__))
            elif "items" in spec:
                for idx, item in enumerate(value):
                    check_node(item, "{}[{}]".format(path, idx), spec["items"])
        if "enum" in spec and value not in spec["enum"]:
            errors.append("{} 取值非法: {!r}（可选: {}）".format(
                path, value, ", ".join(str(x) for x in spec["enum"])))
        if "propertyNames" in spec and isinstance(value, dict):
            allowed = spec["propertyNames"].get("enum", [])
            for key in value:
                if key not in allowed:
                    errors.append("{} 的键 {!r} 不合法（可选: {}）".format(
                        path, key, ", ".join(allowed)))

    check_object(node=config, value=config, path="config", spec=schema)
    return errors, warnings


def find_config(explicit=None):
    """按优先级找配置文件: 显式 > 环境变量 > 项目 .dv-agent/config.json > 默认。"""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("DV_AGENT_CONFIG")
    if env:
        candidates.append(Path(env))
    here = Path.cwd()
    candidates.append(here / ".dv-agent" / "config.json")
    candidates.append(here.parent / ".dv-agent" / "config.json")
    for cand in candidates:
        try:
            if cand.is_file():
                # utf-8-sig: 容忍 Windows 工具写出的 BOM
                with cand.open("r", encoding="utf-8-sig") as fh:
                    return json.load(fh), str(cand)
        except (OSError, ValueError):
            continue
    return json.loads(json.dumps(DEFAULT_CONFIG)), "<default>"


def merge_config(base, override):
    out = json.loads(json.dumps(base))
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge_config(out[key], value)
        else:
            out[key] = value
    return out


class SafeDict(dict):
    """未提供的占位符原样保留, 便于人工补参。"""

    def __missing__(self, key):
        return "{" + key + "}"


def fill(template, paths):
    values = dict(paths or {})
    values.setdefault("plusargs", "")
    values.setdefault("protocol", "axi")
    values.setdefault("ready", "")
    values.setdefault("vars", "")
    values.setdefault("expr", "")
    values.setdefault("literal", "")
    values.setdefault("hi", "")
    values.setdefault("lo", "")
    values.setdefault("property", "")
    values.setdefault("sva_file", "")
    values.setdefault("action_name", "")
    values.setdefault("target", "")
    values.setdefault("options", "")
    values.setdefault("test_list", "")
    values.setdefault("path", "")
    values.setdefault("export_script", "")
    values.setdefault("vcd", "sim/wave/waves.vcd")
    try:
        return template.format_map(SafeDict(values))
    except (IndexError, ValueError):
        return template


def backend_table(category):
    if category == "simulator":
        return SIMULATORS
    if category == "waveform":
        return WAVEFORM
    return TOOL_BACKENDS


def select_backend(category, config, override=None):
    if override:
        return override
    if category == "simulator":
        return config.get("simulator") or "vcs"
    if category == "waveform":
        return config.get("waveform") or "xwave"
    key = CATEGORY_TOOL_KEY.get(category, category)
    return config.get("tools", {}).get(key) or DEFAULT_TOOL_BACKEND.get(key, "")


def project_target(action, config):
    targets = config.get("project", {}).get("make_targets", {}) or {}
    return targets.get(action)


def makefile_exists(config):
    root = config.get("project", {}).get("root") or os.getcwd()
    for name in ("Makefile", "makefile", "GNUmakefile"):
        if (Path(root) / name).is_file():
            return True
    return False


def binary_available(backend):
    # builtin 后端是本 skill 自带的 Python 脚本，只要文件在就算可用
    if backend.get("kind") == "builtin":
        return Path(backend.get("binary") or "").is_file()
    binary = backend.get("binary")
    if not binary:
        return False
    if os.sep in binary or "/" in binary:
        return Path(binary).exists()
    return shutil.which(binary) is not None


def mcp_available(backend, config):
    server = backend.get("server")
    if not server:
        return False
    servers = config.get("mcp", {}).get("servers", {}) or {}
    if server in servers:
        return True
    # wave-mcp 也可能以其它名字注册, 只要有一个波形类 server 就算可用
    for name in servers:
        if "wave" in name.lower():
            return True
    return False


def resolve(action, config, backend_override=None):
    category = ACTION_CATEGORY.get(action)
    if category is None:
        return {
            "action": action,
            "available": False,
            "kind": "unknown",
            "error": "unknown action",
            "hint": "用 `dv_tool.py list` 查看全部逻辑动作",
        }

    paths = dict(config.get("paths", {}) or {})
    # 自带脚本路径不是用户配置项，由脚本自身位置解析
    paths.setdefault("dv_log_script", str(_DV_LOG_SCRIPT))
    target = project_target(action, config)
    if target and makefile_exists(config):
        command = "make {}".format(target)
        if action == "sim.run":
            command += " TEST={test} SEED={seed}".format(**SafeDict(paths))
        return {
            "action": action,
            "backend": "project",
            "kind": "project",
            "available": True,
            "command": fill(command, paths),
            "note": "使用项目 Makefile 的原生 target, 优先于仿真器原生命令",
        }

    backend_name = select_backend(category, config, backend_override)
    table = backend_table(category)
    backend = table.get(backend_name)
    if backend is None:
        return {
            "action": action,
            "backend": backend_name,
            "available": False,
            "kind": "unavailable",
            "error": "unknown backend '{}' for category '{}'".format(backend_name, category),
            "hint": "可选后端: " + ", ".join(sorted(table)),
        }

    template = backend.get("commands", {}).get(action)
    if template is None:
        return {
            "action": action,
            "backend": backend_name,
            "kind": "unavailable",
            "available": False,
            "error": "backend '{}' does not support action '{}'".format(backend_name, action),
            "hint": "改用支持该动作的后端, 或按 references/ 手工构造命令",
        }

    if backend.get("kind") == "mcp":
        available = mcp_available(backend, config)
    else:
        available = binary_available(backend)

    result = {
        "action": action,
        "backend": backend_name,
        "backend_label": backend.get("label", backend_name),
        "kind": backend.get("kind", "cli"),
        "available": available,
        "command": fill(template, paths),
    }
    if not available:
        result["hint"] = fallback_hint(category, action)
    return result


def fallback_hint(category, action):
    if category == "waveform":
        return ("该波形后端不可用: 改读波形文本导出(VCD/FSDB log)、用 grep 定位日志时间点, "
                "或请人工在 Verdi 中确认并注明结论来源。")
    if category == "simulator":
        return ("该仿真器不可用: 优先用项目 Makefile 入口(make compile/make run); "
                "否则只能依据已有日志与波形文件分析, 不要臆造仿真结果。")
    if category == "coverage":
        return ("覆盖率后端不可用: 读取 urg/vcover 生成的文本报告, 或 regression 目录下的覆盖率汇总。")
    if category == "log":
        return ("日志工具不可用: 用 grep/awk 统计 UVM_ERROR|UVM_FATAL, 用 sort|uniq -c 聚合错误签名。")
    if category == "bit":
        return ("xbit 不可用: 用 Python 复算, 注意 SV 的有符号与位宽语义。")
    if category == "assertion":
        return ("xsva 不可用: 读 .sva 源码按 IEEE 1800 规则推导, 结论标注为人工推导。")
    if category == "design":
        return ("设计库后端不可用: 用 grep 在 RTL 源码中定位信号的赋值与引用位置。")
    return "该后端不可用, 请人工确认并在报告中说明证据来源。"


def cmd_list(args, config):
    rows = []
    for action in sorted(ACTION_CATEGORY):
        if args.action and args.action not in action:
            continue
        category = ACTION_CATEGORY[action]
        # 只列真正声明了该动作的后端；否则 xbit/xsva 也会出现在 log.* 的候选里，误导选型
        backends = sorted(
            name for name, spec in backend_table(category).items()
            if action in (spec.get("commands") or {})
        )
        selected = select_backend(category, config)
        rows.append({
            "action": action,
            "category": category,
            "selected_backend": selected,
            "available_backends": backends,
            "target": project_target(action, config),
        })
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print("{:<18} {:<10} backend={:<12} targets={}".format(
                row["action"], row["category"], row["selected_backend"],
                ",".join(row["available_backends"])))
    return 0


def cmd_resolve(args, config):
    result = resolve(args.action, config, args.backend)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if result.get("available"):
            print(result.get("command", ""))
        else:
            print("NOT AVAILABLE: " + result.get("error", ""), file=sys.stderr)
            print("hint: " + result.get("hint", ""), file=sys.stderr)
    return 0 if result.get("available") else 2


def cmd_doctor(args, config):
    report = {"config": config.get("_source", "<default>"), "backends": []}
    for category in sorted(set(ACTION_CATEGORY.values())):
        table = backend_table(category)
        # 只报告「在本类别下真的能做点什么」的后端：TOOL_BACKENDS 是工具类共享表，
        # 不过滤会让 xbit 出现在 log 下、builtin 出现在 assertion 下，误导可用性判断。
        actions = {a for a, c in ACTION_CATEGORY.items() if c == category}
        if category not in ("simulator", "waveform"):
            table = {name: spec for name, spec in table.items()
                     if actions & set((spec.get("commands") or {}).keys())}
        selected = select_backend(category, config)
        for name, backend in sorted(table.items()):
            if backend.get("kind") == "mcp":
                ok = mcp_available(backend, config)
            else:
                ok = binary_available(backend)
            report["backends"].append({
                "category": category,
                "backend": name,
                "label": backend.get("label", name),
                "selected": name == selected,
                "available": ok,
                "binary": backend.get("binary", backend.get("server", "")),
            })
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_mcp_config(args, config):
    servers = config.get("mcp", {}).get("servers", {}) or {}
    if args.server:
        servers = {k: v for k, v in servers.items() if k == args.server}
    if not servers:
        print("配置里没有 mcp.servers, 或 --server 指定的名称不存在", file=sys.stderr)
        return 2
    payload = {"mcpServers": servers}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(args, config, raw, source):
    errors, warnings = validate_config(raw)
    report = {"config": source, "ok": not errors, "errors": errors, "warnings": warnings}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("配置: {}".format(source))
        for err in errors:
            print("  ERROR: " + err)
        for warn in warnings:
            print("  WARN : " + warn)
        print("配置校验{}".format("通过" if not errors else "失败"))
    return 1 if errors else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="dv-agent 工具链解析器")
    parser.add_argument("--config", help="配置文件路径")
    sub = parser.add_subparsers(dest="cmd")

    def with_config(p):
        """子命令也接受 --config，且不提供时不会覆盖顶层的值。"""
        p.add_argument("--config", dest="config", default=argparse.SUPPRESS,
                       help="配置文件路径")
        return p

    p_list = with_config(sub.add_parser("list", help="列出逻辑动作"))
    p_list.add_argument("--action", help="按子串过滤")
    p_list.add_argument("--json", action="store_true")

    p_res = with_config(sub.add_parser("resolve", help="把逻辑动作解析为可执行命令"))
    p_res.add_argument("--action", required=True)
    p_res.add_argument("--backend", help="强制指定后端")
    p_res.add_argument("--json", action="store_true")

    with_config(sub.add_parser("doctor", help="检查各后端可用性"))

    p_mcp = with_config(sub.add_parser("mcp-config", help="生成 .mcp.json 片段"))
    p_mcp.add_argument("--server")

    p_val = with_config(sub.add_parser("validate", help="校验配置文件"))
    p_val.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 1

    raw, source = find_config(getattr(args, "config", None))
    config = merge_config(DEFAULT_CONFIG, raw)
    config["_source"] = source

    if args.cmd == "validate":
        return cmd_validate(args, config, raw, source)

    errors, _ = validate_config(raw)
    if errors:
        print("配置无效 ({}):".format(source), file=sys.stderr)
        for err in errors:
            print("  " + err, file=sys.stderr)
        print("用 `dv_tool.py validate` 看完整校验结果。", file=sys.stderr)
        return 2

    if args.cmd == "list":
        return cmd_list(args, config)
    if args.cmd == "resolve":
        return cmd_resolve(args, config)
    if args.cmd == "doctor":
        return cmd_doctor(args, config)
    if args.cmd == "mcp-config":
        return cmd_mcp_config(args, config)
    return 1


if __name__ == "__main__":
    sys.exit(main())
