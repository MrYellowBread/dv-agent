#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-agent 结构审计：检查仓库的结构不变量。

与 validate_skills.py 的分工：
  * validate_skills.py —— 单个 skill 是否合规（frontmatter/命名/长度）
  * audit_repo.py      —— skill 之间是否自洽（引用、路由、共享真源、manifest 一致）

检查项:
  1. 跨 skill 引用完整性: "`<skill>` skill 的 references/x.md" 指向的文件必须存在
  2. 禁止裸跨 skill 路径: "`dv-xxx/references/y.md`" 必然断链，报错
  3. 同 skill 内引用: "references/x.md" 必须在本 skill 内存在
  4. 路由覆盖: dv-agent 的路由表必须覆盖除自身外的全部 skill
  5. stage/order 唯一且连续
  6. 共享真源唯一: workspace_layout.md 等共享文件只允许存在于 dv-shared
  7. manifest 与实际一致 (dv-agent.manifest.json)
  8. 流程 skill 的必需小节齐全；每个 skill 至少引用一个资源文件
  9. skill 内脚本语法可编译

用法:
    audit_repo.py [--root .] [--json] [--strict]
"""
from __future__ import annotations

import argparse
import json
import py_compile
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_SECTIONS = ["目标", "适用边界", "前置条件", "工作流程", "Done 判据", "输出格式", "常见陷阱", "参考"]
FLOW_STAGES = {"plan", "env", "stimulus", "checker", "coverage", "assertion",
               "simulation", "debug", "closure", "report"}
SHARED_SINGLETONS = ["workspace_layout.md", "evidence_rules.md", "tool_actions.md", "glossary.md"]
SHARED_OWNER = "dv-shared"
ROUTER = "dv-agent"

# 合法的跨 skill 引用: "`dv-xxx` skill 的 `references/y.md`" / "`dv_reviewer` skill 的 ..."
CROSS_OK = re.compile(r"`([A-Za-z][A-Za-z0-9_\-]*)`\s*skill\s*的\s*`references/([a-z0-9_\-]+\.md)`")
# 裸路径: "`dv-xxx/references/y.md`" —— 宿主无法解析
CROSS_BARE = re.compile(r"`([A-Za-z][A-Za-z0-9_\-]*)/(references/[a-z0-9_\-]+\.md|SKILL\.md)`")
# 同 skill 内引用 "`references/x.md`"
LOCAL_REF = re.compile(r"`references/([a-z0-9_\-]+\.md)`")

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def parse_frontmatter(raw):
    """解析 frontmatter，支持顶层标量与一层嵌套（metadata:）。"""
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, lines
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, lines
    data = {}
    current = None
    for line in lines[1:end]:
        if not line.strip() or line.strip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip().strip("\"'")
        if indent == 0:
            if value:
                data[key] = value
                current = None
            else:
                data[key] = {}
                current = key
        elif current and isinstance(data.get(current), dict):
            data[current][key] = value
    return data, lines[end + 1:]


def meta_of(info):
    """取 metadata 子块。"""
    meta = info.get("meta", {})
    nested = meta.get("metadata")
    return nested if isinstance(nested, dict) else meta


def collect_skills(root):
    skills = {}
    for path in sorted((root / "skills").iterdir()):
        if path.is_dir() and (path / "SKILL.md").is_file():
            raw = (path / "SKILL.md").read_text(encoding="utf-8")
            data, body = parse_frontmatter(raw)
            info = {
                "dir": path,
                "meta": data,
                "body": "\n".join(body),
                "raw": raw,
                "files": sorted(p for p in path.rglob("*") if p.is_file()),
            }
            info["stage"] = meta_of(info).get("stage", "")
            info["order"] = meta_of(info).get("order", "")
            info["kind"] = meta_of(info).get("kind", "")
            skills[path.name] = info
    return skills


def check_references(skills, report):
    for name, info in skills.items():
        for path in info["files"]:
            if path.suffix != ".md":
                continue
            text = path.read_text(encoding="utf-8")
            where = "{}".format(path.relative_to(REPO_ROOT))

            for match in CROSS_BARE.finditer(text):
                report["errors"].append(
                    "裸跨 skill 路径（宿主无法解析）: `{}` @ {}".format(match.group(0), where))

            # 先摘掉合法的跨 skill 引用，剩下的 `references/x.md` 才按同 skill 判定
            local_scope = CROSS_OK.sub("", text)

            for match in CROSS_OK.finditer(text):
                target, fname = match.group(1), match.group(2)
                if target in skills:
                    if not (skills[target]["dir"] / "references" / fname).is_file():
                        report["errors"].append(
                            "引用了不存在的文件: `{}` skill 的 references/{} @ {}".format(
                                target, fname, where))
                else:
                    report["warnings"].append(
                        "引用了外部 skill `{}` 的 references/{}（不在本仓库，无法校验）@ {}".format(
                            target, fname, where))

            for match in LOCAL_REF.finditer(local_scope):
                fname = match.group(1)
                if not (info["dir"] / "references" / fname).is_file():
                    report["errors"].append(
                        "同 skill 内引用缺失: references/{} @ {}".format(fname, where))


def check_routing(skills, report):
    router = skills.get(ROUTER)
    if router is None:
        report["errors"].append("缺少路由 skill: " + ROUTER)
        return
    routed = set(re.findall(r"`(dv-[a-z0-9\-]+)`", router["body"]))
    for name in skills:
        if name == ROUTER:
            continue
        if name not in routed:
            report["errors"].append(
                "路由表未覆盖 skill: {}（在 {} 的路由表里加一行）".format(name, ROUTER))
    for name in routed:
        if name not in skills:
            report["errors"].append("路由表指向不存在的 skill: {}".format(name))


def check_metadata(skills, report, root=REPO_ROOT):
    """stage/order 唯一性只在流程 skill 之间强制——基础设施 skill（入口/工具链/共享）可并列。"""
    stages, orders = {}, {}
    for name, info in skills.items():
        stage = info["stage"]
        order = info["order"]
        is_flow = stage in FLOW_STAGES
        if not stage:
            report["errors"].append("{}: 缺少 metadata.stage".format(name))
        elif is_flow and stage in stages:
            report["errors"].append("stage 重复: {} 与 {}".format(stage, stages[stage]))
        else:
            stages[stage] = name
        if not order:
            report["errors"].append("{}: 缺少 metadata.order".format(name))
        elif is_flow and order in orders:
            report["errors"].append("order 重复: {} 与 {}".format(order, orders[order]))
        else:
            orders[order] = name
    flow_orders = sorted(int(info["order"]) for info in skills.values()
                         if info["stage"] in FLOW_STAGES and info["order"].isdigit())
    if flow_orders and flow_orders != list(range(flow_orders[0], flow_orders[0] + len(flow_orders))):
        report["warnings"].append("流程 skill 的 order 不连续: {}".format(flow_orders))

    manifest_path = root / "dv-agent.manifest.json"
    if not manifest_path.is_file():
        report["errors"].append("缺少 dv-agent.manifest.json（运行 gen_manifest.py --write）")
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        report["errors"].append("manifest 解析失败: {}".format(exc))
        return
    for entry in manifest.get("skills", []):
        name = entry.get("name")
        if name not in skills:
            report["errors"].append("manifest 含不存在的 skill: {}".format(name))
            continue
        for key in ("stage", "order"):
            if str(entry.get(key)) != str(skills[name][key]):
                report["errors"].append("manifest 与实际不一致: {} 的 {} = {} != {}".format(
                    name, key, entry.get(key), skills[name][key]))
    missing = set(skills) - {e.get("name") for e in manifest.get("skills", [])}
    if missing:
        report["errors"].append("manifest 缺少 skill: {}".format(sorted(missing)))


def check_schema(root, report):
    """配置文件 schema 必须与代码中的 CONFIG_SCHEMA 一致（避免文档与校验漂移）。"""
    if not (root / "skills" / "dv-toolchain" / "scripts" / "dv_tool.py").is_file():
        report["warnings"].append("仓库没有 dv_tool.py，跳过 schema 校验")
        return
    sys.path.insert(0, str(root / "scripts"))
    try:
        import gen_schema
    except ImportError as exc:
        report["warnings"].append("无法导入 gen_schema: {}".format(exc))
        return
    try:
        payload = json.dumps(gen_schema.render(gen_schema.load_schema(root)),
                              ensure_ascii=False, indent=2) + "\n"
    except Exception as exc:  # noqa: BLE001
        report["errors"].append("schema 生成失败: {}".format(exc))
        return
    target = root / "config" / "dv-agent.config.schema.json"
    if not target.is_file():
        report["errors"].append("缺少 config/dv-agent.config.schema.json（运行 gen_schema.py --write）")
    elif target.read_text(encoding="utf-8") != payload:
        report["errors"].append("config schema 与代码不一致（运行 gen_schema.py --write）")


def check_shared_singletons(skills, report):
    if SHARED_OWNER not in skills:
        report["warnings"].append(
            "仓库没有 {} skill，跳过共享真源检查".format(SHARED_OWNER))
        return
    for fname in SHARED_SINGLETONS:
        owners = [n for n, i in skills.items()
                  if any(p.name == fname for p in i["files"])]
        if SHARED_OWNER not in owners:
            report["errors"].append("共享文件 {} 应只在 {} 中定义（当前: {}）".format(
                fname, SHARED_OWNER, owners or "无"))
        elif len(owners) > 1:
            report["errors"].append("共享文件 {} 存在多份真源: {}".format(fname, owners))


def check_sections(skills, report):
    for name, info in skills.items():
        body = info["body"]
        if info["stage"] in FLOW_STAGES:
            for section in REQUIRED_SECTIONS:
                if ("## " + section) not in body:
                    report["errors"].append("{}: 缺少小节「## {}」".format(name, section))
        if not re.search(r"references/[a-z0-9_\-]+\.md", body):
            report["warnings"].append("{}: 正文未引用任何 resources 文件".format(name))


def check_scripts(skills, report):
    for name, info in skills.items():
        for path in info["files"]:
            if path.suffix != ".py":
                continue
            cache = Path(str(path) + "c")
            try:
                py_compile.compile(str(path), doraise=True, cfile=str(cache))
            except py_compile.PyCompileError as exc:
                report["errors"].append("脚本语法错误 {}: {}".format(
                    path.relative_to(REPO_ROOT), exc))
            finally:
                if cache.exists():
                    cache.unlink()


def audit(root=REPO_ROOT):
    report = {"errors": [], "warnings": [], "skills": 0}
    skills = collect_skills(root)
    report["skills"] = len(skills)
    if not skills:
        report["errors"].append("没有找到任何 skill")
        return report
    check_references(skills, report)
    check_routing(skills, report)
    check_metadata(skills, report, root)
    check_shared_singletons(skills, report)
    check_sections(skills, report)
    check_scripts(skills, report)
    check_schema(root, report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="dv-agent 结构审计")
    parser.add_argument("--root", default=str(REPO_ROOT))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败")
    args = parser.parse_args(argv)

    report = audit(Path(args.root))
    failed = bool(report["errors"]) or (args.strict and bool(report["warnings"]))

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if failed else 0

    print("审计 {} 个 skill".format(report["skills"]))
    for err in report["errors"]:
        print("  ERROR: " + err)
    for warn in report["warnings"]:
        print("  WARN : " + warn)
    print("\n{} 个错误, {} 个警告".format(len(report["errors"]), len(report["warnings"])))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
