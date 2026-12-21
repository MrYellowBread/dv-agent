# -*- coding: utf-8 -*-
"""测试公共辅助。

临时目录优先建在仓库内的 .tmp/ 下（沙箱与只读环境里系统 temp 可能不可清理），
清理失败一律忽略——测试残留不影响结论。
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_TMP = REPO_ROOT / ".tmp"


class _TempDir:
    """最小化的临时目录上下文管理器（容忍清理权限错误）。"""

    def __init__(self, prefix="dv-agent-test-"):
        self.prefix = prefix
        self.path = None

    def __enter__(self):
        try:
            LOCAL_TMP.mkdir(parents=True, exist_ok=True)
            self.path = LOCAL_TMP / "{}{}-{}".format(self.prefix, os.getpid(), next(_counter))
            self.path.mkdir(parents=True, exist_ok=True)
            return str(self.path)
        except OSError:
            self.path = Path(tempfile.mkdtemp(prefix=self.prefix))
            return str(self.path)

    def __exit__(self, *exc_info):
        if self.path:
            shutil.rmtree(str(self.path), ignore_errors=True)
        return False


def _counter_gen():
    value = 0
    while True:
        value += 1
        yield value


_counter = _counter_gen()


def temp_dir(prefix="dv-agent-test-"):
    """返回临时目录上下文管理器。"""
    return _TempDir(prefix)
