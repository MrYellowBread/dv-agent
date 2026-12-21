#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 dv_tool.py 的 CONFIG_SCHEMA 生成 config/dv-agent.config.schema.json。

schema 的真源在代码里（skills/dv-toolchain/scripts/dv_tool.py），这样：
  * 运行时校验与编辑器提示永远一致
  * 裸 DV 机器上不需要额外的 schema 文件也能校验配置

用法:
    gen_schema.py [--root .] [--check] [--write]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TARGET_REL = "config/dv-agent.config.schema.json"
DV_TOOL_REL = "skills/dv-toolchain/scripts/dv_tool.py"

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def load_schema(root=REPO_ROOT):
    path = root / DV_TOOL_REL
    spec = importlib.util.spec_from_file_location("dv_tool_mod", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CONFIG_SCHEMA


def render(schema):
    """带 $id 与说明的 JSON Schema 文档。"""
    doc = {"$schema": schema.get("$schema", "https://json-schema.org/draft/2020-12/schema")}
    doc["$id"] = "https://dv-agent.local/schema/dv-agent.config.schema.json"
    doc["title"] = schema.get("title", "dv-agent 工具链配置")
    doc["description"] = ("dv-agent 工具链配置。真源是 " + DV_TOOL_REL + " 的 CONFIG_SCHEMA，"
                          "本文件由 scripts/gen_schema.py 生成。")
    for key in ("type", "additionalProperties", "properties"):
        if key in schema:
            doc[key] = schema[key]
    return doc


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成配置 schema")
    parser.add_argument("--root", default=str(REPO_ROOT))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root)
    payload = json.dumps(render(load_schema(root)), ensure_ascii=False, indent=2) + "\n"
    target = root / TARGET_REL

    if args.check:
        if not target.is_file():
            print("{} 不存在，请运行 gen_schema.py --write".format(TARGET_REL))
            return 1
        if target.read_text(encoding="utf-8") != payload:
            print("{} 与代码中的 CONFIG_SCHEMA 不一致，请运行 gen_schema.py --write".format(TARGET_REL))
            return 1
        print("schema 与代码一致")
        return 0

    if args.write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding="utf-8")
        print("已写入 {}".format(TARGET_REL))
        return 0

    print(payload, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
