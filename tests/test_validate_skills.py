# -*- coding: utf-8 -*-
"""validate_skills.py 的单元测试。"""
from __future__ import annotations


import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from validate_skills import validate_all, validate_skill_dir  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import temp_dir

VALID = """---
name: {name}
description: 用于测试的 skill 描述。
---

# 标题

正文内容。
"""


def make_skill(root, name, frontmatter=None, body=None):
    path = Path(root) / name
    path.mkdir(parents=True, exist_ok=True)
    if frontmatter is None:
        frontmatter = VALID.format(name=name)
        if body is not None:
            frontmatter = frontmatter.replace("正文内容。\n", body)
    path.joinpath("SKILL.md").write_text(frontmatter, encoding="utf-8")
    return path


class TestValidSkill(unittest.TestCase):
    def test_valid_skill_passes(self):
        import tempfile
        with temp_dir() as tmp:
            make_skill(tmp, "dv-good")
            result = validate_skill_dir(Path(tmp) / "dv-good", 8192)
            self.assertEqual(result["errors"], [], "合法 skill 不应有错误: {}".format(result["errors"]))
            self.assertEqual(result["name"], "dv-good")
            self.assertGreater(result["body_chars"], 0)

    def test_name_must_be_kebab_case(self):
        import tempfile
        with temp_dir() as tmp:
            make_skill(tmp, "dv-Bad_Name", VALID.format(name="dv-Bad_Name"))
            result = validate_skill_dir(Path(tmp) / "dv-Bad_Name", 8192)
            self.assertTrue(any("kebab-case" in e for e in result["errors"]),
                            "应报 kebab-case 错误: {}".format(result["errors"]))

    def test_name_must_match_dir(self):
        import tempfile
        with temp_dir() as tmp:
            make_skill(tmp, "dv-dir", VALID.format(name="dv-other"))
            result = validate_skill_dir(Path(tmp) / "dv-dir", 8192)
            self.assertTrue(any("不一致" in e for e in result["errors"]),
                            "应报目录名不一致: {}".format(result["errors"]))

    def test_description_required(self):
        import tempfile
        with temp_dir() as tmp:
            make_skill(tmp, "dv-nodesc", "---\nname: dv-nodesc\n---\n\n正文\n")
            result = validate_skill_dir(Path(tmp) / "dv-nodesc", 8192)
            self.assertTrue(any("description" in e for e in result["errors"]),
                            "应报缺 description: {}".format(result["errors"]))

    def test_frontmatter_must_close(self):
        import tempfile
        with temp_dir() as tmp:
            make_skill(tmp, "dv-open", "---\nname: dv-open\ndescription: x\n\n正文\n")
            result = validate_skill_dir(Path(tmp) / "dv-open", 8192)
            self.assertTrue(result["errors"], "frontmatter 未闭合应有错误")

    def test_oversized_body_fails(self):
        import tempfile
        with temp_dir() as tmp:
            body = "正文内容。" * 100
            make_skill(tmp, "dv-big", VALID.format(name="dv-big").replace("正文内容。\n", body))
            result = validate_skill_dir(Path(tmp) / "dv-big", 100)
            self.assertTrue(any("超过上限" in e for e in result["errors"]),
                            "超长正文应报错: {}".format(result["errors"]))

    def test_nested_skill_warns(self):
        import tempfile
        with temp_dir() as tmp:
            path = make_skill(tmp, "dv-nest")
            nested = path / "references" / "inner"
            nested.mkdir(parents=True, exist_ok=True)
            (nested / "SKILL.md").write_text("x", encoding="utf-8")
            result = validate_skill_dir(path, 8192)
            self.assertTrue(any("嵌套" in w for w in result["warnings"]),
                            "嵌套 SKILL.md 应告警: {}".format(result["warnings"]))

    def test_legacy_invocation_key_rejected(self):
        import tempfile
        with temp_dir() as tmp:
            make_skill(tmp, "dv-legacy",
                       "---\nname: dv-legacy\ndescription: x\ndisableModelInvocation: true\n---\n\n正文\n")
            result = validate_skill_dir(Path(tmp) / "dv-legacy", 8192)
            self.assertTrue(any("旧字段" in e for e in result["errors"]),
                            "旧字段应报错: {}".format(result["errors"]))

    def test_validate_all_returns_per_skill_results(self):
        import tempfile
        with temp_dir() as tmp:
            make_skill(tmp, "dv-a")
            make_skill(tmp, "dv-b", VALID.format(name="dv-b").replace("dv-b", "dv-B"))
            results = validate_all(Path(tmp))
            self.assertEqual(len(results), 2)
            self.assertEqual(sum(1 for r in results if not r["errors"]), 1)

    def test_missing_skills_dir_reports_error(self):
        import tempfile
        with temp_dir() as tmp:
            results = validate_all(Path(tmp) / "nope")
            self.assertTrue(results and results[0]["errors"])


if __name__ == "__main__":
    unittest.main()
