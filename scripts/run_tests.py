#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dv-agent 测试入口：发现 tests/ 下的 test_*.py 并用 unittest 跑。

用法:
    python scripts/run_tests.py            # 跑全部
    python scripts/run_tests.py -v         # 详细输出
    python scripts/run_tests.py test_dv_tool   # 只跑名字匹配的模块
"""
from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = REPO_ROOT / "tests"

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="运行 dv-agent 单元测试")
    parser.add_argument("pattern", nargs="?", default="", help="只跑名字包含该串的测试模块")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    if not TESTS_DIR.is_dir():
        print("找不到 tests/ 目录: {}".format(TESTS_DIR))
        return 1

    sys.path.insert(0, str(REPO_ROOT))
    sys.path.insert(0, str(TESTS_DIR))

    loader = unittest.TestLoader()
    suite = loader.discover(str(TESTS_DIR), pattern="test_*.py", top_level_dir=str(TESTS_DIR))
    if args.pattern:
        # discover 返回嵌套套件；用 _tests 展开到叶子 TestCase 再按 id 过滤
        def leaves(s):
            for t in s:
                if isinstance(t, unittest.TestSuite):
                    yield from leaves(t)
                else:
                    yield t
        filtered = unittest.TestSuite()
        for test in leaves(suite):
            if args.pattern in test.id():
                filtered.addTest(test)
        suite = filtered

    if not suite.countTestCases():
        print("没有匹配的测试用例")
        return 1

    runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
    result = runner.run(suite)
    print("\n共 {} 个用例, 失败 {} 个, 错误 {} 个, 跳过 {} 个".format(
        result.testsRun, len(result.failures), len(result.errors), len(result.skipped)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
