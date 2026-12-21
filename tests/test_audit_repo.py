# -*- coding: utf-8 -*-
"""audit_repo.py 的单元测试：在临时目录里搭最小仓库，验证结构不变量能被检出。"""
from __future__ import annotations


import importlib.util
import json
import shutil
import sys

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from audit_repo import FLOW_STAGES, audit  # noqa: E402
from gen_manifest import build as build_manifest  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import temp_dir

SHARED_FILES = ["workspace_layout.md", "evidence_rules.md", "tool_actions.md", "glossary.md"]


FLOW_BODY = """## 目标
- 示例

## 适用边界
- 不适用时交给别的 skill。

## 前置条件
- 示例输入。

## 工作流程
1. 做什么。判据：完成。

## Done 判据
- [ ] 示例

## 输出格式
- 示例输出。

## 常见陷阱
1. 现象 → 根因 → 做法。

## 参考
- `references/other.md`
"""


def write_skill(root, name, stage="infrastructure", order="1", body=None, extra_refs=None):
    path = Path(root) / "skills" / name
    (path / "references").mkdir(parents=True, exist_ok=True)
    if body is None:
        body = FLOW_BODY if stage in FLOW_STAGES else "## 目标\n- 示例\n\n## 参考\n- `references/other.md`\n"
    (path / "SKILL.md").write_text(
        "---\nname: {}\ndescription: 测试用 skill。\nwhenToUse: 测试。\n"
        "metadata:\n  stage: {}\n  order: {}\n---\n\n{}\n".format(
            name, stage, order, body), encoding="utf-8")
    (path / "references" / "other.md").write_text("占位", encoding="utf-8")
    for fname in extra_refs or []:
        (path / "references" / fname).write_text("占位", encoding="utf-8")
    return path


def build_mini_repo(root):
    """搭一个结构上干净的最小仓库（含路由、共享真源、manifest）。"""
    root = Path(root)
    shared = write_skill(root, "dv-shared", stage="shared", order="0")
    for fname in SHARED_FILES:
        (shared / "references" / fname).write_text("占位", encoding="utf-8")

    router_body = ("## 目标\n- 路由\n\n## 参考\n- `dv-other` skill 的 `references/other.md`\n"
                   "- `dv-shared` skill 的 `references/workspace_layout.md`\n")
    write_skill(root, "dv-agent", stage="entry", order="1", body=router_body)
    write_skill(root, "dv-other", stage="plan", order="2")

    manifest = build_manifest(root)
    (root / "dv-agent.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return root


class TestCleanRepo(unittest.TestCase):
    def test_clean_repo_has_no_errors(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            report = audit(root)
            self.assertEqual(report["errors"], [], "干净仓库不应有错误: {}".format(report["errors"]))
            self.assertGreaterEqual(report["skills"], 3)


class TestReferenceChecks(unittest.TestCase):
    def test_broken_local_reference_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            path = root / "skills" / "dv-other" / "references" / "other.md"
            path.write_text("见 `references/missing.md`", encoding="utf-8")
            report = audit(root)
            self.assertTrue(any("missing.md" in e for e in report["errors"]),
                            "应检出断链: {}".format(report["errors"]))

    def test_bare_cross_skill_path_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            path = root / "skills" / "dv-other" / "references" / "other.md"
            path.write_text("见 `dv-shared/references/glossary.md`", encoding="utf-8")
            report = audit(root)
            self.assertTrue(any("裸跨 skill 路径" in e for e in report["errors"]),
                            "应检出裸跨 skill 路径: {}".format(report["errors"]))

    def test_broken_cross_skill_reference_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            path = root / "skills" / "dv-other" / "references" / "other.md"
            path.write_text("见 `dv-shared` skill 的 `references/nope.md`", encoding="utf-8")
            report = audit(root)
            self.assertTrue(any("nope.md" in e for e in report["errors"]),
                            "应检出跨 skill 断链: {}".format(report["errors"]))

    def test_valid_cross_skill_reference_accepted(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            path = root / "skills" / "dv-other" / "references" / "other.md"
            path.write_text("见 `dv-shared` skill 的 `references/glossary.md`", encoding="utf-8")
            report = audit(root)
            self.assertEqual(report["errors"], [], report["errors"])


class TestRoutingAndMetadata(unittest.TestCase):
    def test_routing_gap_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            router = root / "skills" / "dv-agent" / "SKILL.md"
            router.write_text(
                router.read_text(encoding="utf-8").replace("`dv-other`", "dv-unknown"),
                encoding="utf-8")
            report = audit(root)
            self.assertTrue(any("路由表" in e for e in report["errors"]),
                            "应检出路由缺口: {}".format(report["errors"]))

    def test_duplicate_stage_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            write_skill(root, "dv-third", stage="plan", order="3")
            build_manifest(root)
            report = audit(root)
            self.assertTrue(any("stage 重复" in e for e in report["errors"]),
                            "应检出 stage 重复: {}".format(report["errors"]))

    def test_manifest_drift_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            path = root / "dv-agent.manifest.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["skills"][0]["stage"] = "tampered"
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            report = audit(root)
            self.assertTrue(any("manifest 与实际不一致" in e for e in report["errors"]),
                            "应检出 manifest 漂移: {}".format(report["errors"]))

    def test_missing_manifest_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            (root / "dv-agent.manifest.json").unlink()
            report = audit(root)
            self.assertTrue(any("manifest" in e for e in report["errors"]),
                            "应检出缺 manifest: {}".format(report["errors"]))


class TestSharedSingleton(unittest.TestCase):
    def test_duplicate_shared_file_detected(self):
        with temp_dir() as tmp:
            root = build_mini_repo(tmp)
            extra = write_skill(root, "dv-dup", stage="tooling", order="9")
            (extra / "references" / "workspace_layout.md").write_text("第二份真源", encoding="utf-8")
            report = audit(root)
            self.assertTrue(any("多份真源" in e for e in report["errors"]),
                            "应检出共享文件多份真源: {}".format(report["errors"]))


if __name__ == "__main__":
    unittest.main()
