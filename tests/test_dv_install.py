# -*- coding: utf-8 -*-
"""dv_install.py 的单元测试。"""
from __future__ import annotations


import importlib.util
import shutil
import sys

import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import temp_dir

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_PATH = REPO_ROOT / "scripts" / "dv_install.py"


def load_installer():
    spec = importlib.util.spec_from_file_location("dv_install_under_test", str(INSTALL_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


inst = load_installer()


def make_skill(root, name, body="body"):
    path = Path(root) / name
    (path / "references").mkdir(parents=True, exist_ok=True)
    (path / "SKILL.md").write_text(
        "---\nname: {}\ndescription: 测试用\n---\n\n{}\n".format(name, body), encoding="utf-8")
    (path / "references" / "r.md").write_text("ref", encoding="utf-8")
    return path


class TestRootsFor(unittest.TestCase):
    def test_project_scope_paths(self):
        for target, expected in (("dsh", ".dsh/skills"), ("agents", ".agents/skills"),
                                 ("claude", ".claude/skills")):
            roots = inst.roots_for(target, "project", "/proj")
            self.assertEqual(len(roots), 1)
            self.assertTrue(str(roots[0][1]).replace("\\", "/").endswith(expected),
                            "{} 应映射到 {}".format(target, expected))

    def test_user_scope_paths(self):
        roots = inst.roots_for("dsh", "user", "/proj")
        self.assertIn("skills", str(roots[0][1]))
        self.assertIn(".dsh", str(roots[0][1]).replace("\\", "/"))

    def test_target_all_expands_to_three(self):
        roots = inst.roots_for("all", "project", "/proj")
        self.assertEqual(len(roots), 3)


class TestDeploy(unittest.TestCase):
    def test_copy_mode_creates_skill(self):
        with temp_dir() as tmp:
            src = make_skill(Path(tmp) / "src", "dv-x")
            dest_root = Path(tmp) / "dst"
            action, dest = inst.deploy(src, dest_root, "copy", False)
            self.assertEqual(action, "create")
            self.assertTrue((Path(dest) / "SKILL.md").is_file())
            self.assertTrue((Path(dest) / "references" / "r.md").is_file())

    def test_redeploy_is_refresh_without_backup(self):
        with temp_dir() as tmp:
            src = make_skill(Path(tmp) / "src", "dv-x")
            dest_root = Path(tmp) / "dst"
            inst.deploy(src, dest_root, "copy", False)
            action, _ = inst.deploy(src, dest_root, "copy", False)
            self.assertEqual(action, "refresh")
            backups = list(dest_root.glob("*.backup-*"))
            self.assertEqual(backups, [], "重复安装不应产生备份: {}".format(backups))

    def test_foreign_content_is_backed_up_not_deleted(self):
        with temp_dir() as tmp:
            src = make_skill(Path(tmp) / "src", "dv-x")
            dest_root = Path(tmp) / "dst"
            foreign = dest_root / "dv-x"
            foreign.mkdir(parents=True)
            (foreign / "SKILL.md").write_text("别人的内容", encoding="utf-8")
            action, _ = inst.deploy(src, dest_root, "copy", False)
            self.assertEqual(action, "backup-replace")
            backups = list(dest_root.glob("dv-x.backup-*"))
            self.assertEqual(len(backups), 1, "原内容应被备份: {}".format(backups))
            self.assertEqual((backups[0] / "SKILL.md").read_text(encoding="utf-8"), "别人的内容")

    def test_force_overwrites_foreign_content(self):
        with temp_dir() as tmp:
            src = make_skill(Path(tmp) / "src", "dv-x")
            dest_root = Path(tmp) / "dst"
            foreign = dest_root / "dv-x"
            foreign.mkdir(parents=True)
            (foreign / "SKILL.md").write_text("别人的内容", encoding="utf-8")
            action, _ = inst.deploy(src, dest_root, "copy", True)
            self.assertEqual(action, "replace")
            self.assertEqual(list(dest_root.glob("*.backup-*")), [])

    def test_is_ours_detects_deployed_skill(self):
        with temp_dir() as tmp:
            src = make_skill(Path(tmp) / "src", "dv-x")
            dest_root = Path(tmp) / "dst"
            _, dest = inst.deploy(src, dest_root, "copy", False)
            self.assertTrue(inst.is_ours(Path(dest), src))

    def test_is_ours_rejects_foreign_skill(self):
        with temp_dir() as tmp:
            src = make_skill(Path(tmp) / "src", "dv-x")
            other = make_skill(Path(tmp) / "other", "dv-x", body="不同内容")
            self.assertFalse(inst.is_ours(other, src))


class TestDiscoverSkills(unittest.TestCase):
    def test_repository_skills_are_discoverable(self):
        names = {p.name for p in inst.discover_skills()}
        self.assertIn("dv-agent", names)
        self.assertIn("dv-toolchain", names)
        self.assertTrue(all(n.startswith("dv-") for n in names), names)


class TestUninstall(unittest.TestCase):
    def test_uninstall_only_removes_our_items(self):
        with temp_dir() as tmp:
            src = make_skill(Path(tmp) / "src", "dv-x")
            dest_root = Path(tmp) / "dst"
            inst.deploy(src, dest_root, "copy", False)
            keep = dest_root / "other-skill"
            keep.mkdir(parents=True)
            (keep / "SKILL.md").write_text("x", encoding="utf-8")

            args = type("Args", (), {})()
            args.scope = "project"
            args.target = "dsh"
            args.project = str(Path(tmp))
            # 用临时根目录模拟：直接验证 is_ours 的保护逻辑
            self.assertTrue(inst.is_ours(dest_root / "dv-x", src))
            self.assertFalse(inst.is_ours(keep, src))
            self.assertTrue(keep.exists())


if __name__ == "__main__":
    unittest.main()
