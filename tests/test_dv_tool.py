# -*- coding: utf-8 -*-
"""dv_tool.py 的单元测试。"""
from __future__ import annotations


import importlib.util
import json
import sys

import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import temp_dir

REPO_ROOT = Path(__file__).resolve().parent.parent
DV_TOOL_PATH = REPO_ROOT / "skills" / "dv-toolchain" / "scripts" / "dv_tool.py"


def load_dv_tool():
    spec = importlib.util.spec_from_file_location("dv_tool_under_test", str(DV_TOOL_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dv = load_dv_tool()


class TestValidateConfig(unittest.TestCase):
    def test_valid_config_has_no_errors(self):
        config = json.loads((REPO_ROOT / "config" / "dv-agent.config.example.json")
                            .read_text(encoding="utf-8"))
        errors, _ = dv.validate_config(config)
        self.assertEqual(errors, [], "样例配置应通过校验: {}".format(errors))

    def test_unknown_top_level_key(self):
        errors, _ = dv.validate_config({"oops": 1})
        self.assertTrue(any("oops" in e for e in errors), errors)

    def test_unknown_nested_key(self):
        errors, _ = dv.validate_config({"tools": {"covrage": "xcov"}})
        self.assertTrue(any("covrage" in e for e in errors), errors)

    def test_wrong_type(self):
        errors, _ = dv.validate_config({"paths": {"top": 42}})
        self.assertTrue(any("应为字符串" in e for e in errors), errors)

    def test_bad_enum_value(self):
        errors, _ = dv.validate_config({"simulator": "questa"})
        self.assertFalse(any("simulator" in e for e in errors),
                         "questa 是合法仿真器: {}".format(errors))
        errors, _ = dv.validate_config({"simulator": "not_a_sim"})
        self.assertTrue(any("simulator" in e for e in errors), errors)

    def test_bad_make_target_key(self):
        errors, _ = dv.validate_config({"project": {"make_targets": {"sim.nope": "x"}}})
        self.assertTrue(any("sim.nope" in e for e in errors), errors)

    def test_empty_config_is_valid(self):
        errors, _ = dv.validate_config({})
        self.assertEqual(errors, [], errors)


class TestFindConfig(unittest.TestCase):
    def test_reads_utf8_bom_file(self):
        with temp_dir() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"simulator": "questa"}), encoding="utf-8-sig")
            raw, source = dv.find_config(str(path))
            self.assertEqual(raw["simulator"], "questa", "带 BOM 的配置应能正确读取")
            self.assertEqual(source, str(path))

    def test_missing_file_falls_back_to_default(self):
        raw, source = dv.find_config("/definitely/not/here.json")
        self.assertIsInstance(raw, dict)
        self.assertEqual(source, "<default>")


class TestMergeConfig(unittest.TestCase):
    def test_nested_dicts_are_merged_not_replaced(self):
        base = {"tools": {"log": "xloc", "bit": "xbit"}, "simulator": "vcs"}
        override = {"tools": {"log": "dv_tools"}}
        merged = dv.merge_config(base, override)
        self.assertEqual(merged["tools"]["log"], "dv_tools")
        self.assertEqual(merged["tools"]["bit"], "xbit", "未覆盖的键不应丢失")
        self.assertEqual(merged["simulator"], "vcs")

    def test_base_is_not_mutated(self):
        base = {"tools": {"log": "xloc"}}
        dv.merge_config(base, {"tools": {"log": "dv_tools"}})
        self.assertEqual(base["tools"]["log"], "xloc")


class TestFill(unittest.TestCase):
    def test_known_placeholders_replaced(self):
        out = dv.fill("vcs -f {file_list} -top {top}", {"file_list": "f.f", "top": "tb"})
        self.assertEqual(out, "vcs -f f.f -top tb")

    def test_unknown_placeholders_are_preserved(self):
        out = dv.fill("value {sig} at {time}", {"sig": "s"})
        self.assertEqual(out, "value s at {time}")


class TestResolve(unittest.TestCase):
    def test_unknown_backend_is_reported(self):
        config = dv.merge_config(dv.DEFAULT_CONFIG, {})
        result = dv.resolve("sim.compile", config, backend_override="no_such_sim")
        self.assertFalse(result["available"])
        self.assertIn("hint", result)
        self.assertIn("no_such_sim", result["error"])

    def test_backend_command_is_filled(self):
        config = dv.merge_config(dv.DEFAULT_CONFIG, {})
        result = dv.resolve("sim.run", config, backend_override="vcs")
        self.assertTrue(result["command"].startswith("{simv}") or "UVM_TESTNAME" in result["command"])
        self.assertEqual(result["backend"], "vcs")

    def test_project_make_target_wins(self):
        with temp_dir() as tmp:
            Path(tmp, "Makefile").write_text("compile:\n\techo hi\n", encoding="utf-8")
            config = dv.merge_config(dv.DEFAULT_CONFIG, {
                "project": {"root": tmp, "make_targets": {"sim.compile": "compile",
                                                         "sim.run": "run"}},
                "paths": {"test": "smoke", "seed": "7"},
            })
            result = dv.resolve("sim.compile", config)
            self.assertEqual(result["kind"], "project")
            self.assertTrue(result["command"].startswith("make compile"), result["command"])

            run = dv.resolve("sim.run", config)
            self.assertIn("TEST=smoke", run["command"])
            self.assertIn("SEED=7", run["command"])

    def test_missing_backend_gives_actionable_hint(self):
        config = dv.merge_config(dv.DEFAULT_CONFIG, {})
        result = dv.resolve("wave.value", config, backend_override="xwave")
        self.assertFalse(result["available"])
        self.assertTrue(result["hint"])


class TestBuiltinLogBackend(unittest.TestCase):
    """builtin 日志后端随 skill 分发，必须在任何机器上可用。"""

    def test_is_default_log_backend(self):
        config = dv.merge_config(dv.DEFAULT_CONFIG, {})
        self.assertEqual(dv.select_backend("log", config), "builtin")

    def test_script_exists_and_is_available(self):
        backend = dv.TOOL_BACKENDS["builtin"]
        self.assertEqual(backend["kind"], "builtin")
        self.assertTrue(Path(backend["binary"]).is_file(), backend["binary"])
        self.assertTrue(dv.binary_available(backend))

    def test_all_log_actions_resolve_to_builtin(self):
        config = dv.merge_config(dv.DEFAULT_CONFIG, {})
        for action in ("log.triage", "log.stats", "log.regression"):
            result = dv.resolve(action, config)
            self.assertEqual(result["backend"], "builtin", action)
            self.assertTrue(result["available"], action)
            self.assertIn("dv_log.py", result["command"], action)

    def test_builtin_not_offered_for_non_log_actions(self):
        config = dv.merge_config(dv.DEFAULT_CONFIG, {})
        for action in ("sva.list", "cov.metrics", "sim.compile"):
            result = dv.resolve(action, config, backend_override="builtin")
            self.assertFalse(result["available"], action)

    def test_builtin_script_is_runnable(self):
        """自带脚本必须能跑起来并返回 JSON（selftest 不需要外部日志）。"""
        import subprocess
        backend = dv.TOOL_BACKENDS["builtin"]
        proc = subprocess.run(
            [sys.executable, backend["binary"], "--help"],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("triage", proc.stdout)


class TestMain(unittest.TestCase):
    @staticmethod
    def _run(argv):
        """跑 main 并吞掉它打印的内容，保持测试输出干净。"""
        import contextlib
        import io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = dv.main(argv)
        return code, buffer.getvalue()

    def test_validate_ok_returns_zero(self):
        with temp_dir() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps({"simulator": "xcelium"}), encoding="utf-8")
            code, _ = self._run(["validate", "--config", str(path)])
            self.assertEqual(code, 0)

    def test_validate_bad_returns_nonzero(self):
        with temp_dir() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps({"simulator": "nope"}), encoding="utf-8")
            code, _ = self._run(["validate", "--config", str(path)])
            self.assertNotEqual(code, 0)

    def test_config_flag_accepted_before_and_after_subcommand(self):
        with temp_dir() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps({"simulator": "questa"}), encoding="utf-8")
            self.assertEqual(self._run(["--config", str(path), "validate"])[0], 0)
            self.assertEqual(self._run(["validate", "--config", str(path)])[0], 0)

    def test_resolve_fails_fast_on_invalid_config(self):
        with temp_dir() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps({"bad_key": 1}), encoding="utf-8")
            code, _ = self._run(["--config", str(path), "resolve", "--action", "sim.run"])
            self.assertNotEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
