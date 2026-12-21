# -*- coding: utf-8 -*-
"""dv_log.py（log.* 的 builtin 后端）单元测试：用合成 UVM 风格日志覆盖关键路径。"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import temp_dir

REPO_ROOT = Path(__file__).resolve().parent.parent
DV_LOG_PATH = REPO_ROOT / "skills" / "dv-toolchain" / "scripts" / "dv_log.py"


def load_dv_log():
    spec = importlib.util.spec_from_file_location("dv_log_under_test", str(DV_LOG_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dl = load_dv_log()

# 一段典型的 UVM 默认报告格式日志：
#   - 行 1-2 是正常 INFO
#   - 行 3 是第一个 UVM_ERROR（AXI 握手超时）@1000ns
#   - 行 4 是 WARNING（非致命）
#   - 行 5 是连带错误（同一 sequence 的 timeout）@1050ns，应与行 3 归到同一签名
#   - 行 6 是数据比对错误 @1100ns，另一个签名
#   - 行 7 是 FATAL @1200ns
#   - 行 8 含 UVM_ 但格式自定义，解析不了 → unparsed
SAMPLE = """UVM_INFO @ 0.0 ns [tb_top] RNTST Running test axi_smoke_test...
UVM_INFO @ 10.0 ns [tb_top.env.agent] UVMAgent agent is active
UVM_ERROR @ 1000.0 ns [tb_top.env.agent.sequencer] SEQTIMEOUT [tb_top.env.agent.sequencer] timeout waiting for item 5 in sequence axi_write_seq
UVM_WARNING @ 1010.0 ns [tb_top.env.agent.monitor] UVMWARN [tb_top.env.agent.monitor] observed AWVALID without AWREADY for 10 cycles
UVM_ERROR @ 1050.0 ns [tb_top.env.agent.sequencer] SEQTIMEOUT [tb_top.env.agent.sequencer] timeout on item 6
UVM_ERROR @ 1100.0 ns [tb_top.env.scoreboard] SCBDATA [tb_top.env.scoreboard] packet mismatch: expected 0xdeadbeef got 0xfeedface at addr 0x100
UVM_FATAL @ 1200.0 ns [tb_top] UVMFATAL [tb_top] too many errors, aborting
UVM_ERROR custom-format-line-without-standard-fields
"""

CLEAN_LOG = """UVM_INFO @ 0.0 ns [tb_top] RNTST Running test...
UVM_INFO @ 500.0 ns [tb_top] RNTST test passed
"""

NO_TIME_LOG = """UVM_ERROR [tb_top.env] ID10 something mismatch at address 0x40
"""


def write_log(tmp, name, text):
    p = Path(tmp) / name
    p.write_text(text, encoding="utf-8")
    return str(p)


class TestParseLine(unittest.TestCase):
    def test_full_uvm_format(self):
        rec = dl.parse_line("UVM_ERROR @ 1000.0 ns [tb_top.env] SEQTIMEOUT [tb_top.env] timeout", 3)
        self.assertEqual(rec["severity"], "UVM_ERROR")
        self.assertEqual(rec["time_ps"], 1_000_000.0)
        self.assertEqual(rec["path"], "tb_top.env")
        self.assertEqual(rec["id"], "SEQTIMEOUT")
        self.assertIn("timeout", rec["msg"])

    def test_missing_time_and_path(self):
        rec = dl.parse_line("UVM_FATAL abort!", 9)
        self.assertEqual(rec["severity"], "UVM_FATAL")
        self.assertIsNone(rec["time_ps"])
        self.assertEqual(rec["msg"], "abort!")

    def test_non_uvm_line_returns_none(self):
        self.assertIsNone(dl.parse_line("// random compiler noise", 1))
        self.assertIsNone(dl.parse_line("", 1))

    def test_time_units(self):
        self.assertEqual(dl.parse_time_ps("100 ns"), 1e5)
        self.assertEqual(dl.parse_time_ps("2.5 us"), 2.5e6)
        self.assertIsNone(dl.parse_time_ps("not a time"))
        self.assertIsNone(dl.parse_time_ps(None))


class TestSignature(unittest.TestCase):
    def test_timeout_signature_with_object(self):
        rec = dl.parse_line("UVM_ERROR @ 100 ns [a] timeout waiting for item 5 in tb_top.env.agent", 1)
        name, obj = dl.signature_of(rec)
        self.assertEqual(name, "SEQ_TIMEOUT")
        self.assertEqual(obj, "tb_top.env.agent")

    def test_mismatch_signature(self):
        rec = dl.parse_line("UVM_ERROR @ 1 ns [a] packet mismatch expected 0x1 got 0x2", 1)
        name, _ = dl.signature_of(rec)
        self.assertEqual(name, "PKT_MISMATCH")

    def test_x_prop(self):
        rec = dl.parse_line("UVM_ERROR @ 1 ns [a] X detected on data bus", 1)
        name, _ = dl.signature_of(rec)
        self.assertEqual(name, "X_PROP")

    def test_other_when_no_rule_matches(self):
        rec = dl.parse_line("UVM_ERROR @ 1 ns [a] something weird happened", 1)
        name, _ = dl.signature_of(rec)
        self.assertEqual(name, "OTHER")

    def test_generalize_numbers(self):
        self.assertEqual(dl.generalize("expected 0xdeadbeef got 0xfeedface at 0x100"),
                         "expected N got N at N")
        self.assertEqual(dl.generalize("a   b\t c"), "a b c")


class TestTriage(unittest.TestCase):
    def test_first_error_and_signatures(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "axi_smoke_1.log", SAMPLE)
            r = dl.triage(path)
            # 首个错误是行 3（最早的 UVM_ERROR）
            self.assertEqual(r["first_error"]["line"], 3)
            self.assertEqual(r["first_error"]["time_ps"], 1e6)
            self.assertEqual(r["summary"]["UVM_FATAL"], 1)
            self.assertEqual(r["summary"]["UVM_ERROR"], 3)
            self.assertEqual(r["summary"]["UVM_WARNING"], 1)
            # 两个 SEQTIMEOUT 归到同一签名；mismatch 和 FATAL 各一条 → 3 个签名
            sigs = {c["signature"] for c in r["signatures"]}
            self.assertEqual(len([c for c in r["signatures"] if c["signature"] == "SEQ_TIMEOUT"]), 1)
            seq = [c for c in r["signatures"] if c["signature"] == "SEQ_TIMEOUT"][0]
            self.assertEqual(seq["count"], 2)
            self.assertEqual(seq["first_line"], 3)
            # 签名按首个时间排序：SEQ_TIMEOUT(1000) 在 PKT_MISMATCH(1100) 之前
            order = [c["signature"] for c in r["signatures"]]
            self.assertLess(order.index("SEQ_TIMEOUT"), order.index("PKT_MISMATCH"))
            # unparsed 行被计数但不进统计
            self.assertEqual(r["log"]["unparsed_uvm_lines"], 1)
            # 上下文切片包含首个错误行
            self.assertTrue(any(row["line"] == 3 for row in r["context"]))

    def test_clean_log_has_note(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "pass.log", CLEAN_LOG)
            r = dl.triage(path)
            self.assertIsNone(r["first_error"])
            self.assertTrue(any("未找到" in n for n in r["notes"]))

    def test_no_time_log_still_works(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "nt.log", NO_TIME_LOG)
            r = dl.triage(path)
            self.assertEqual(r["first_error"]["line"], 1)
            self.assertIsNone(r["first_error"]["time_ps"])

    def test_text_output_is_human_readable(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "a.log", SAMPLE)
            text = dl.triage_text(dl.triage(path))
            self.assertIn("首个错误", text)
            self.assertIn("SEQ_TIMEOUT", text)
            self.assertIn(">>", text)  # 标记首个错误行


class TestStats(unittest.TestCase):
    def test_by_severity_and_signature(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "a.log", SAMPLE)
            r = dl.stats(path)
            self.assertEqual(r["by_severity"]["UVM_ERROR"], 3)
            self.assertEqual(r["by_severity"]["UVM_FATAL"], 1)
            self.assertEqual(r["by_severity"]["UVM_WARNING"], 1)
            # stats 把 WARNING 也归入签名
            sigs = {c["signature"] for c in r["by_signature"]}
            self.assertIn("SEQ_TIMEOUT", sigs)
            self.assertIn("PKT_MISMATCH", sigs)


class TestRegression(unittest.TestCase):
    def test_parse_test_seed(self):
        self.assertEqual(dl.parse_test_seed("axi_smoke_1.log"), ("axi_smoke", 1))
        self.assertEqual(dl.parse_test_seed("axi_smoke_seed42.log"), ("axi_smoke", 42))
        self.assertEqual(dl.parse_test_seed("axi_smoke.log"), ("axi_smoke", None))
        self.assertEqual(dl.parse_test_seed("foo-bar-7.log"), ("foo-bar", 7))

    def test_always_fail_flaky_pass(self):
        with temp_dir() as tmp:
            # test_a: 两个 seed 都失败 → ALWAYS_FAIL
            write_log(tmp, "test_a_1.log", SAMPLE)
            write_log(tmp, "test_a_2.log", SAMPLE)
            # test_b: seed1 失败，seed2 通过 → FLAKY
            write_log(tmp, "test_b_1.log", SAMPLE)
            write_log(tmp, "test_b_2.log", CLEAN_LOG)
            # test_c: 全通过 → PASS
            write_log(tmp, "test_c_1.log", CLEAN_LOG)
            write_log(tmp, "test_c_2.log", CLEAN_LOG)
            r = dl.regression(tmp)
            self.assertEqual(r["total"], 6)
            # 6 个日志里 3 个含 SAMPLE（失败：test_a_1/2、test_b_1），3 个含 CLEAN_LOG
            self.assertEqual(r["fail"], 3)
            self.assertEqual(r["pass"], 3)
            kinds = {t["test"]: t["kind"] for t in r["by_test"]}
            self.assertEqual(kinds["test_a"], "ALWAYS_FAIL")
            self.assertEqual(kinds["test_b"], "FLAKY")
            self.assertEqual(kinds["test_c"], "PASS")
            # ALWAYS_FAIL 排在 FLAKY 前面，PASS 最后
            order = [t["kind"] for t in r["by_test"]]
            self.assertEqual(order, ["ALWAYS_FAIL", "FLAKY", "PASS"])
            flaky = [t for t in r["by_test"] if t["test"] == "test_b"][0]
            self.assertEqual(flaky["fail_seeds"], [1])
            # 失败行的代表签名
            row = [x for x in r["rows"] if x["file"] == "test_a_1.log"][0]
            self.assertEqual(row["signature"], "SEQ_TIMEOUT")

    def test_rerun_commands(self):
        with temp_dir() as tmp:
            write_log(tmp, "t_1.log", SAMPLE)
            write_log(tmp, "t_2.log", CLEAN_LOG)
            r = dl.regression(tmp, rerun_template="make run TEST={test} SEED={seed}")
            self.assertEqual(r["rerun_commands"], ["make run TEST=t SEED=1"])

    def test_csv_output(self):
        with temp_dir() as tmp:
            write_log(tmp, "t_1.log", SAMPLE)
            r = dl.regression(tmp)
            csv_path = Path(tmp) / "failures.csv"
            dl.write_csv(r["rows"], str(csv_path))
            text = csv_path.read_text(encoding="utf-8")
            self.assertIn("file,test,seed,status", text)
            self.assertIn("t_1.log,t,1,FAIL", text)

    def test_empty_dir_note(self):
        with temp_dir() as tmp:
            r = dl.regression(tmp)
            self.assertEqual(r["total"], 0)
            self.assertTrue(r["notes"])


class TestMain(unittest.TestCase):
    @staticmethod
    def _run(argv):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = dl.main(argv)
        return code, buf.getvalue()

    def test_triage_json_roundtrip(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "a.log", SAMPLE)
            code, out = self._run(["triage", "--log", path])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["backend"], "builtin")
            self.assertEqual(data["first_error"]["line"], 3)

    def test_triage_out_file(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "a.log", SAMPLE)
            out_path = Path(tmp) / "sub" / "triage.json"
            code, _ = self._run(["triage", "--log", path, "--out", str(out_path)])
            self.assertEqual(code, 0)
            self.assertTrue(out_path.is_file())

    def test_missing_log_returns_2(self):
        code, _ = self._run(["triage", "--log", "/definitely/not/here.log"])
        self.assertEqual(code, 2)

    def test_text_flag(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "a.log", SAMPLE)
            code, out = self._run(["triage", "--log", path, "--text"])
            self.assertEqual(code, 0)
            self.assertIn("首个错误", out)
            self.assertNotIn("{", out.splitlines()[0])

    def test_signature_subcommand(self):
        with temp_dir() as tmp:
            path = write_log(tmp, "a.log", SAMPLE)
            # argparse 的 argv 必须是字符串列表；传 int 会在解析阶段就崩
            code, out = self._run(["signature", "--log", path, "--line", "3"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["signature"], "SEQ_TIMEOUT")

    def test_no_cmd_returns_1(self):
        self.assertEqual(self._run([])[0], 1)


if __name__ == "__main__":
    unittest.main()
