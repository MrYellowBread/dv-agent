#!/usr/bin/env bash
# dv-agent 安装器 (Linux / macOS / LSF)
#
# 用法:
#   ./install.sh                                  # 装到当前项目的 .dsh/.agents/.claude skill 目录
#   ./install.sh --scope user                     # 装到用户级目录 (~/.dsh, ~/.agents, ~/.claude)
#   ./install.sh --target claude --mode copy      # 只装 Claude Code, 用复制而非软链
#   ./install.sh --with-config --with-mcp         # 同时生成 .dv-agent/config.json 与 .mcp.json
#   ./install.sh --check                          # 只检查不安装
#
# 真实逻辑在 scripts/dv_install.py, 本脚本只负责找 python 并转发参数。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

find_python() {
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
        echo "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

if ! PY="$(find_python)"; then
  echo "错误: 需要 Python 3.8 及以上版本 (python3 或 python)。" >&2
  exit 1
fi

exec "$PY" "$SCRIPT_DIR/scripts/dv_install.py" "$@"
