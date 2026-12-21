#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 dv-agent.manifest.json —— 机器可读的 skill 索引。

manifest 是「结构真源的机器镜像」：由各 SKILL.md 的 frontmatter 与路由表生成，
再由 audit_repo.py 反向校验，防止「加了 skill 忘记更新路由表」这类漂移。

用法:
    gen_manifest.py [--root .] [--check] [--write]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_repo import ROUTER, collect_skills, meta_of, parse_frontmatter  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

MANIFEST_NAME = "dv-agent.manifest.json"


def read_version(root):
    path = root / "VERSION"
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    return "0.0.0"


def is_resource(path):
    """判断一个文件是否算 skill 资源。

    `__pycache__`/`*.pyc` 是解释器缓存，不是分发内容（`.gitignore` 已忽略），
    不能让它们进 manifest——否则同一份源码在不同机器上生成的索引不一致。
    """
    parts = path.parts
    if "__pycache__" in parts or ".dv-agent" in parts:
        return False
    if path.suffix in (".pyc", ".pyo"):
        return False
    return True


def build(root=REPO_ROOT):
    skills = collect_skills(root)
    entries = []
    for name, info in skills.items():
        meta = meta_of(info)
        body = info["body"]
        resources = sorted(p.relative_to(info["dir"]).as_posix()
                           for p in info["files"]
                           if p.name != "SKILL.md" and is_resource(p))
        entry = {
            "name": name,
            "stage": meta.get("stage", ""),
            "order": int(meta["order"]) if meta.get("order", "").isdigit() else None,
            "kind": meta.get("kind", "flow"),
            "description": info["meta"].get("description", ""),
            "resources": resources,
        }
        upstream = meta.get("upstream", "")
        downstream = meta.get("downstream", "")
        if upstream:
            entry["upstream"] = [x.strip() for x in upstream.split(",") if x.strip()]
        if downstream:
            entry["downstream"] = [x.strip() for x in downstream.split(",") if x.strip()]
        if name == ROUTER:
            entry["routes_to"] = sorted(set(re.findall(r"`(dv-[a-z0-9\-]+)`", body)))
        entries.append(entry)

    entries.sort(key=lambda e: (e["order"] is None, e["order"] or 0, e["name"]))
    manifest = {
        "version": read_version(root),
        "description": "dv-agent 芯片验证 agent 的机器可读索引；由 scripts/gen_manifest.py 生成，由 scripts/audit_repo.py 校验。",
        "config_schema": "config/dv-agent.config.schema.json",
        "shared_skill": "dv-shared",
        "router": ROUTER,
        "skills": entries,
    }
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成 dv-agent manifest")
    parser.add_argument("--root", default=str(REPO_ROOT))
    parser.add_argument("--check", action="store_true", help="只比对，不写入")
    parser.add_argument("--write", action="store_true", help="写入 manifest 文件")
    args = parser.parse_args(argv)

    root = Path(args.root)
    manifest = build(root)
    target = root / MANIFEST_NAME
    payload = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"

    if args.check:
        if not target.is_file():
            print("{} 不存在，请运行 gen_manifest.py --write".format(MANIFEST_NAME))
            return 1
        current = target.read_text(encoding="utf-8")
        if current != payload:
            print("{} 与实际不一致，请运行 gen_manifest.py --write".format(MANIFEST_NAME))
            return 1
        print("manifest 与实际一致")
        return 0

    if args.write:
        target.write_text(payload, encoding="utf-8")
        print("已写入 {}（{} 个 skill，version {}）".format(
            target, len(manifest["skills"]), manifest["version"]))
        return 0

    print(payload, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
