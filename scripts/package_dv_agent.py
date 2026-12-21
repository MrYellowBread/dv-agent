#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 dv-agent 打包成分发件。

产物是一个 zip: 解压后直接 ./install.sh 即可安装到任意宿主。

用法:
    package_dv_agent.py [--version X.Y.Z] [--out dist] [--skip-validate]
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_repo import audit  # noqa: E402
from validate_skills import validate_all  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

INCLUDE_DIRS = ["skills", "config", "docs", "scripts"]
INCLUDE_FILES = ["install.sh", "install.ps1", "README.md", "AGENTS.md", "CHANGELOG.md",
                 "VERSION", "dv-agent.manifest.json", ".gitignore"]
SKIP_NAMES = {"__pycache__", ".git", ".tmp", ".dv-agent", ".acl-recovery", "dist", "tests"}


def read_version(root):
    path = root / "VERSION"
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    return "0.0.0"


def collect(version):
    items = []
    for name in INCLUDE_DIRS:
        root = REPO_ROOT / name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_dir():
                continue
            if any(part in SKIP_NAMES for part in path.relative_to(REPO_ROOT).parts):
                continue
            items.append((path, path.relative_to(REPO_ROOT).as_posix()))
    for name in INCLUDE_FILES:
        path = REPO_ROOT / name
        if path.is_file():
            items.append((path, name))
    return items


def preflight():
    """打包前跑两项检查: skill 合规 + 结构自洽。"""
    results = validate_all(REPO_ROOT / "skills")
    failed = [r for r in results if r["errors"]]
    for row in results:
        if row["errors"]:
            print("FAIL {}: {}".format(row["name"], "; ".join(row["errors"])))
    if failed:
        print("skill 校验未通过, 打包中止。")
        return False
    print("skill 校验通过: {} 个".format(len(results)))

    report = audit(REPO_ROOT)
    for err in report["errors"]:
        print("ERROR: " + err)
    if report["errors"]:
        print("结构审计未通过, 打包中止。")
        return False
    for warn in report["warnings"]:
        print("WARN : " + warn)
    print("结构审计通过: {} 个 skill".format(report["skills"]))
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="打包 dv-agent 分发件")
    parser.add_argument("--version", default=None, help="缺省取 VERSION 文件")
    parser.add_argument("--out", default="dist")
    parser.add_argument("--skip-validate", action="store_true")
    args = parser.parse_args(argv)

    version = args.version or read_version(REPO_ROOT)

    if not args.skip_validate:
        if not preflight():
            return 1

    out_dir = REPO_ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / "dv-agent-{}.zip".format(version)

    items = collect(version)
    with zipfile.ZipFile(str(zip_path), "w", zipfile.ZIP_DEFLATED) as zf:
        for path, arcname in items:
            zf.write(str(path), "dv-agent/" + arcname)

    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    size = zip_path.stat().st_size
    print("\n产物: {}".format(zip_path))
    print("大小: {} 字节, 文件数: {}".format(size, len(items)))
    print("sha256: {}".format(digest))
    print("\n使用: 解压后在目标机器执行 ./install.sh --with-config --with-mcp")
    return 0


if __name__ == "__main__":
    sys.exit(main())
