#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 dv-agent 的 skill 包是否符合宿主的发现与渲染约束。

检查项:
  * 每个 skill 是一个一级目录 bundle, 里面有 SKILL.md
  * frontmatter 以 --- 开头并正确闭合
  * 必填 name / description 存在且为非空字符串
  * name 为 kebab-case 且与目录名一致
  * 可选字段类型正确 (whenToUse/metadata/disable-model-invocation/user-invocable)
  * SKILL.md 正文长度低于宿主工具结果裁剪阈值 (默认 8192 字符)
  * 没有嵌套的 SKILL.md (宿主只认一级目录)

用法:
    validate_skills.py [--dir skills] [--max-chars 8192] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
BOOL_KEYS = ("disable-model-invocation", "user-invocable")
STRING_KEYS = ("name", "description", "whenToUse")
LEGACY_KEYS = ("disableModelInvocation", "modelInvocable", "userInvocable")

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def parse_frontmatter(raw):
    """返回 (data, body)。frontmatter 缺失或损坏时 data 为 None。"""
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, raw
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        return None, raw
    body = "\n".join(lines[end + 1:])
    return lines[1:end], body


def parse_simple_yaml(block):
    """极简 YAML 解析: 只支持顶层 key + 标量值 + 一层嵌套 dict。

    刻意不依赖 PyYAML, 保证在任何 DV 机器上都能跑。足够覆盖
    name/description/whenToUse/metadata/布尔开关这些字段。
    """
    data = {}
    current_key = None
    for line in block:
        if not line.strip() or line.strip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if indent == 0:
            if ":" not in stripped:
                continue
            key, _, value = stripped.partition(":")
            key = key.strip()
            value = value.strip()
            if value == "":
                current_key = key
                data[key] = {}
            else:
                current_key = None
                data[key] = _coerce(value)
        elif current_key is not None and isinstance(data.get(current_key), dict):
            if ":" in stripped:
                key, _, value = stripped.partition(":")
                data[current_key][key.strip()] = _coerce(value.strip())
    return data


def _coerce(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    if value in ("true", "True"):
        return True
    if value in ("false", "False"):
        return False
    if value in ("null", "~", "None"):
        return None
    if re.match(r"^-?\d+$", value):
        return int(value)
    if re.match(r"^-?\d+\.\d+$", value):
        return float(value)
    return value


def validate_skill_dir(path, max_chars):
    """返回单个 skill 的校验结果字典。"""
    result = {"name": path.name, "path": str(path), "errors": [], "warnings": [],
              "body_chars": 0, "description_chars": 0}
    skill_file = path / "SKILL.md"
    if not skill_file.is_file():
        result["errors"].append("缺少 SKILL.md")
        return result
    raw = skill_file.read_text(encoding="utf-8")
    block, body = parse_frontmatter(raw)
    if block is None:
        result["errors"].append("缺少或未闭合的 YAML frontmatter")
        return result

    data = parse_simple_yaml(block)
    if not isinstance(data, dict):
        result["errors"].append("frontmatter 解析结果不是映射")
        return result

    for key in LEGACY_KEYS:
        if key in data:
            result["errors"].append("frontmatter 不支持旧字段 {}".format(key))

    for key in STRING_KEYS:
        if key in data and not isinstance(data[key], str):
            result["errors"].append("{} 必须是字符串".format(key))

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        result["errors"].append("缺少 name")
    else:
        if not KEBAB.match(name):
            result["errors"].append("name '{}' 不是 kebab-case".format(name))
        if name != path.name:
            result["errors"].append("name '{}' 与目录名 '{}' 不一致".format(name, path.name))

    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        result["errors"].append("缺少 description")
    else:
        result["description_chars"] = len(description)

    for key in BOOL_KEYS:
        if key in data and not isinstance(data[key], bool):
            result["errors"].append("{} 必须是布尔值".format(key))

    if "metadata" in data and not isinstance(data["metadata"], dict):
        result["errors"].append("metadata 必须是映射")

    result["body_chars"] = len(body.strip())
    if result["body_chars"] > max_chars:
        result["errors"].append("正文 {} 字符, 超过上限 {}".format(result["body_chars"], max_chars))
    elif result["body_chars"] > max_chars * 0.75:
        result["warnings"].append("正文 {} 字符, 接近上限 {}".format(result["body_chars"], max_chars))

    nested = [p for p in path.rglob("SKILL.md") if p != skill_file]
    if nested:
        result["warnings"].append("存在嵌套 SKILL.md, 宿主不会发现: " +
                                  ", ".join(str(p) for p in nested))
    return result


def validate_all(root, max_chars=8192):
    skills_dir = root / "skills" if (root / "skills").is_dir() else root
    results = []
    if not skills_dir.is_dir():
        return [{"name": "-", "path": str(skills_dir), "errors": ["找不到 skills 目录"],
                 "warnings": [], "body_chars": 0, "description_chars": 0}]
    for child in sorted(skills_dir.iterdir()):
        if child.is_dir():
            results.append(validate_skill_dir(child, max_chars))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="校验 dv-agent skill 包")
    parser.add_argument("--dir", default=None, help="skill 根目录(默认 <repo>/skills)")
    parser.add_argument("--max-chars", type=int, default=8192)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.dir:
        root = Path(args.dir)
        skills_dir = root
    else:
        root = Path(__file__).resolve().parent.parent
        skills_dir = root / "skills"
    results = validate_all(skills_dir, args.max_chars)

    failed = [r for r in results if r["errors"]]
    warned = [r for r in results if r["warnings"] and not r["errors"]]

    if args.json:
        print(json.dumps({"results": results, "failed": len(failed),
                          "warned": len(warned)}, ensure_ascii=False, indent=2))
        return 1 if failed else 0

    for row in results:
        status = "FAIL" if row["errors"] else ("WARN" if row["warnings"] else "OK  ")
        print("{} {:<18} body={:>5}  desc={:>4}".format(
            status, row["name"], row["body_chars"], row["description_chars"]))
        for err in row["errors"]:
            print("      ERROR: " + err)
        for warn in row["warnings"]:
            print("      WARN : " + warn)
    print("\n共 {} 个 skill, {} 个失败, {} 个警告".format(len(results), len(failed), len(warned)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
