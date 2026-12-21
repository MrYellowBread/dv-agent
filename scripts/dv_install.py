#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-agent 安装器: 把 skills/ 部署到宿主的 skill 根目录。

宿主的 skill 发现规则(DSH filesystem provider / Claude Code / agents 标准):
  * skill 必须是根目录下的一级 bundle: <root>/<name>/SKILL.md
  * 根目录优先级: <project>/.dsh/skills > <project>/.agents/skills >
    <project>/.claude/skills > ~/.dsh/skills > ~/.agents/skills > ~/.claude/skills
  * 嵌套的 **/SKILL.md 不会被发现

用法:
    dv_install.py install  [--target dsh|agents|claude|all] [--scope project|user]
                           [--project DIR] [--mode link|copy] [--with-mcp]
                           [--with-config] [--force]
    dv_install.py check    [--project DIR]
    dv_install.py uninstall [--target ...] [--scope ...] [--project DIR]
    dv_install.py list
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_SRC = REPO_ROOT / "skills"
CONFIG_SRC = REPO_ROOT / "config" / "dv-agent.config.example.json"

TARGET_DIRS = {
    "dsh": ".dsh/skills",
    "agents": ".agents/skills",
    "claude": ".claude/skills",
}
TARGET_LABEL = {
    "dsh": "DeepSeek Harness",
    "agents": "agents 通用标准 (Claude Code 2.x / Codex / DSH 共用)",
    "claude": "Claude Code",
}


def user_home():
    return Path(os.path.expanduser("~"))


def roots_for(target, scope, project):
    """返回 [(label, 根目录)] 列表。"""
    out = []
    targets = list(TARGET_DIRS) if target == "all" else [target]
    if scope == "project":
        base = Path(project).resolve()
        for name in targets:
            out.append(("{}: {}".format(name, TARGET_LABEL[name]), base / TARGET_DIRS[name]))
    else:
        base = user_home()
        for name in targets:
            out.append(("{}: {}".format(name, TARGET_LABEL[name]), base / TARGET_DIRS[name]))
    return out


def discover_skills():
    if not SKILLS_SRC.is_dir():
        return []
    return [p for p in sorted(SKILLS_SRC.iterdir())
            if p.is_dir() and (p / "SKILL.md").is_file()]


def is_ours(link_path, src):
    """判断目标是否来自本仓库: 软链指向本仓库, 或内容一致的复制品。"""
    try:
        if link_path.is_symlink():
            return Path(os.path.realpath(str(link_path))) == Path(os.path.realpath(str(src)))
    except OSError:
        pass
    # 复制模式下没有软链可比对, 用 SKILL.md 内容判断, 避免重复安装反复备份
    try:
        if link_path.is_dir():
            mine = (src / "SKILL.md").read_bytes()
            theirs = (link_path / "SKILL.md").read_bytes()
            return mine == theirs
    except OSError:
        pass
    return False


def make_junction(src, dest):
    """Windows 目录联接: 不需要管理员权限, 且改动源目录即时生效。"""
    if os.name != "nt":
        return False
    try:
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(dest), str(src)],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace")
        return result.returncode == 0 and dest.exists()
    except (OSError, subprocess.SubprocessError):
        return False


def remove_dir(path):
    """删除目录。Windows 的目录联接(junction)必须用 rmdir 移除, rmtree 会报错。"""
    if os.name == "nt":
        try:
            os.rmdir(str(path))  # 对 junction 有效; 对非空真实目录抛错
            return
        except OSError:
            pass
    shutil.rmtree(str(path))


def backup_existing(path):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(path.name + ".backup-" + stamp)
    index = 1
    while backup.exists():
        backup = path.with_name(path.name + ".backup-{}-{}".format(stamp, index))
        index += 1
    os.rename(str(path), str(backup))
    return backup


def deploy(src, dest_root, mode, force, dry_run=False):
    """把单个 skill 部署到 dest_root。返回 (状态, 详情)。"""
    dest = dest_root / src.name
    if dest.exists() or dest.is_symlink():
        if is_ours(dest, src):
            action = "refresh"
        elif force:
            action = "replace"
        else:
            action = "backup-replace"
    else:
        action = "create"

    if dry_run:
        return action, str(dest)

    dest_root.mkdir(parents=True, exist_ok=True)
    if action in ("refresh", "replace", "backup-replace"):
        if dest.is_symlink() or dest.is_file():
            dest.unlink()
        elif dest.is_dir():
            if action == "backup-replace":
                backup_existing(dest)
            else:
                remove_dir(dest)

    if mode == "link":
        try:
            os.symlink(str(src), str(dest), target_is_directory=True)
            return action, str(dest)
        except OSError:
            pass
        # Windows 无软链权限时改用目录联接, 同样保证源目录改动即时生效
        if make_junction(src, dest):
            return action, str(dest)
        print("  ! 软链与目录联接都不可用, 退回复制: {}".format(dest))
    shutil.copytree(str(src), str(dest))
    return action, str(dest)


def write_mcp_config(project, config_path):
    """根据 .dv-agent/config.json 的 mcp.servers 合并写入 <project>/.mcp.json。"""
    try:
        with open(str(config_path), "r", encoding="utf-8-sig") as fh:
            config = json.load(fh)
    except (OSError, ValueError) as exc:
        print("  ! 读取配置失败: {}".format(exc))
        return None
    servers = (config.get("mcp") or {}).get("servers") or {}
    if not servers:
        print("  - 配置里没有 mcp.servers, 跳过 .mcp.json")
        return None
    target = Path(project) / ".mcp.json"
    existing = {}
    if target.is_file():
        try:
            with target.open("r", encoding="utf-8-sig") as fh:
                existing = json.load(fh)
        except (OSError, ValueError):
            existing = {}
    merged = dict(existing)
    merged_servers = dict(merged.get("mcpServers") or {})
    merged_servers.update(servers)
    merged["mcpServers"] = merged_servers
    target.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def seed_config(project, force=False):
    target = Path(project) / ".dv-agent" / "config.json"
    if target.exists() and not force:
        print("  - 已存在 {}, 跳过".format(target))
        return target
    if not CONFIG_SRC.is_file():
        print("  ! 找不到样例配置 {}".format(CONFIG_SRC))
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(CONFIG_SRC), str(target))
    return target


def preflight(skills):
    """安装前校验：坏包不装。返回 (ok, 错误列表)。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from validate_skills import validate_all
    except ImportError as exc:
        print("  ! 跳过 skill 校验（无法导入 validate_skills: {}）".format(exc))
        return True, []
    results = validate_all(REPO_ROOT / "skills")
    errors = []
    for row in results:
        for err in row["errors"]:
            errors.append("{}: {}".format(row["name"], err))
    if errors:
        print("安装前校验未通过:")
        for err in errors:
            print("  ERROR: " + err)
        return False, errors
    print("安装前校验通过: {} 个 skill".format(len(results)))
    return True, errors


def cmd_install(args):
    skills = discover_skills()
    if not skills:
        print("没有找到可安装的 skill ({} 下没有 */SKILL.md)".format(SKILLS_SRC))
        return 1
    ok, _ = preflight(skills)
    if not ok and not args.force:
        print("已中止安装。加 --force 可强制安装（不建议）。")
        return 1
    print("dv-agent 安装: {} 个 skill, 目标 {}, 模式 {}\n".format(
        len(skills), args.target, args.mode))
    for label, root in roots_for(args.target, args.scope, args.project):
        print("[{}] -> {}".format(label, root))
        for src in skills:
            action, dest = deploy(src, root, args.mode, args.force, args.dry_run)
            print("  {:<14} {}".format(action, dest))
        print()

    if args.with_config and not args.dry_run:
        path = seed_config(args.project, args.force)
        if path:
            print("配置文件: {}".format(path))
    if args.with_mcp and not args.dry_run:
        cfg = Path(args.project) / ".dv-agent" / "config.json"
        if not cfg.is_file():
            cfg = CONFIG_SRC
        path = write_mcp_config(args.project, cfg)
        if path:
            print("MCP 配置: {}".format(path))

    print("\n完成。重启宿主会话(或新建会话)后即可发现这些 skill。")
    print("提示: DSH 的 skill 目录变化需要重连才刷新, 见 README 的'生效方式'。")
    return 0


def cmd_check(args):
    print("== skill 源 ==")
    for src in discover_skills():
        print("  {}".format(src.name))
    print("\n== 部署目标 ==")
    for label, root in roots_for(args.target, args.scope, args.project):
        exists = "已存在" if root.is_dir() else "不存在(将创建)"
        print("  [{}] {}  {}".format(label, root, exists))
        for src in discover_skills():
            dest = root / src.name
            state = "installed" if is_ours(dest, src) else (
                "conflict" if (dest.exists() or dest.is_symlink()) else "-")
            print("      {:<18} {}".format(src.name, state))
    print("\n== 后端可用性 ==")
    tool = REPO_ROOT / "skills" / "dv-toolchain" / "scripts" / "dv_tool.py"
    if tool.is_file():
        import subprocess
        try:
            out = subprocess.run([sys.executable, str(tool), "doctor"],
                                 capture_output=True, text=True, timeout=60,
                                 encoding="utf-8", errors="replace")
            data = json.loads(out.stdout or "{}")
            for item in data.get("backends", []):
                if item.get("selected"):
                    print("  {:<12} {:<10} {}".format(
                        item["backend"], item["category"],
                        "available" if item.get("available") else "missing"))
        except Exception as exc:  # noqa: BLE001
            print("  后端检查失败: {}".format(exc))
    return 0


def cmd_uninstall(args):
    removed = 0
    for label, root in roots_for(args.target, args.scope, args.project):
        for src in discover_skills():
            dest = root / src.name
            if is_ours(dest, src):
                dest.unlink()
                removed += 1
                print("  removed {}".format(dest))
    print("共移除 {} 项(只移除本仓库部署的 skill, 不动用户自己的)".format(removed))
    return 0


def cmd_discover(args):
    """模拟宿主的 skill 发现流程: 扫描各根目录的一级 bundle 并解析 frontmatter。

    宿主规则: 只认 <root>/<name>/SKILL.md; 嵌套 SKILL.md 不发现;
    frontmatter 需 name(kebab-case) + description。
    """
    import re
    kebab = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
    found = []
    for label, root in roots_for(args.target, args.scope, args.project):
        if not root.is_dir():
            print("[{}] {}  (不存在)".format(label, root))
            continue
        print("[{}] {}".format(label, root))
        for entry in sorted(root.iterdir()):
            locator = entry / "SKILL.md" if entry.is_dir() else (
                entry if entry.is_file() and entry.name.endswith(".md") else None)
            if locator is None:
                continue
            raw = locator.read_text(encoding="utf-8")
            lines = raw.splitlines()
            if not lines or lines[0].strip() != "---":
                print("    SKIP {} (无 frontmatter)".format(locator.name))
                continue
            end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
            if end is None:
                print("    SKIP {} (frontmatter 未闭合)".format(locator.name))
                continue
            meta = {}
            for line in lines[1:end]:
                if ":" in line and not line.startswith((" ", "\t", "-")):
                    key, _, value = line.partition(":")
                    meta[key.strip()] = value.strip().strip("\"'")
            name = meta.get("name", "")
            desc = meta.get("description", "")
            ok = bool(name) and bool(desc) and bool(kebab.match(name))
            print("    {} name={} desc={}字 body={}字".format(
                "OK  " if ok else "SKIP", name or "-", len(desc), len("\n".join(lines[end + 1:]))))
            if ok:
                found.append({"root": str(root), "name": name, "description": desc})
    print("\n共发现 {} 个可用 skill".format(len(found)))
    return 0


def cmd_list(args):
    for src in discover_skills():
        print(src.name)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="dv-agent 安装器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--target", choices=list(TARGET_DIRS) + ["all"], default="all")
        p.add_argument("--scope", choices=["project", "user"], default="project")
        p.add_argument("--project", default=os.getcwd(), help="DV 项目根目录")

    p_install = sub.add_parser("install", help="部署 skills")
    common(p_install)
    p_install.add_argument("--mode", choices=["link", "copy"], default="link")
    p_install.add_argument("--with-mcp", action="store_true", help="生成 .mcp.json")
    p_install.add_argument("--with-config", action="store_true", help="生成 .dv-agent/config.json")
    p_install.add_argument("--force", action="store_true", help="覆盖同名 skill(先备份)")
    p_install.add_argument("--dry-run", action="store_true")

    p_check = sub.add_parser("check", help="检查部署状态与后端可用性")
    common(p_check)

    p_un = sub.add_parser("uninstall", help="移除本仓库部署的软链")
    common(p_un)

    sub.add_parser("list", help="列出可安装的 skill")
    p_discover = sub.add_parser("discover", help="模拟宿主扫描各根目录, 列出可发现的 skill")
    common(p_discover)

    args = parser.parse_args(argv)
    if args.cmd == "install":
        return cmd_install(args)
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "uninstall":
        return cmd_uninstall(args)
    if args.cmd == "list":
        return cmd_list(args)
    if args.cmd == "discover":
        return cmd_discover(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
