---
name: dv-toolchain
description: 解析 dv-agent 工具链配置，把「逻辑动作」映射成当前选定的仿真器（VCS/Xcelium/Questa/iverilog）、波形工具（xwave/xdebug/wave-mcp/verdi）与调试工具（xverif 工具族、dv_tools）的实际命令，并检查后端可用性。触发场景：要跑仿真/查波形/调覆盖/分析日志时不确定该用哪条命令；切换仿真器或波形后端；生成 .mcp.json 配置。
whenToUse: 在写出任何 EDA、波形、日志、覆盖率命令之前，先用它确定实际命令与参数，避免把某一家的命令写死。
metadata:
  stage: infrastructure
  order: 0
  provides: toolchain-resolution
---

# dv-agent 工具链解析

dv-agent 的所有 skill 都只说**逻辑动作**（如 `wave.value`、`sim.compile`），具体命令由本 skill 按配置解析。这样同一套流程能跑在 VCS、Xcelium、Questa 上，波形能换成 xwave / xdebug / wave-mcp。

## 核心原则：三级优先级

解析一个逻辑动作时，按以下顺序取第一个可用项：

1. **项目原生入口**（最优先）：项目 `Makefile` 里的 target（配置 `project.make_targets`）。DV 项目通常已经封装了编译、跑例、回归，**永远优先用它**，不要绕过。
2. **选定后端的原生命令**：按 `simulator` / `waveform` / `tools.*` 配置查映射表。
3. **降级提示**：两者都不可用时，返回 `available: false` 与降级建议（读日志文件、看已有波形、查 RTL 源码），**不要臆造命令**。

## 怎么用

```bash
# 看全部逻辑动作与各后端命令
python <skill_dir>/scripts/dv_tool.py list

# 解析单个动作（自动按配置选后端）
python <skill_dir>/scripts/dv_tool.py resolve --action wave.value

# 指定后端
python <skill_dir>/scripts/dv_tool.py resolve --action wave.value --backend wave-mcp

# 检查各后端在本机是否可用
python <skill_dir>/scripts/dv_tool.py doctor

# 生成 .mcp.json 片段（xverif-mcp / wave-mcp）
python <skill_dir>/scripts/dv_tool.py mcp-config
```

输出是 JSON，字段含义：

| 字段 | 含义 |
|---|---|
| `action` | 逻辑动作名 |
| `backend` | 实际选中的后端 |
| `kind` | `project` / `cli` / `mcp` / `unavailable` |
| `command` | 可直接执行的命令或 MCP 调用形式 |
| `available` | 本机是否可用 |
| `hint` | 不可用时该做什么 |

`<skill_dir>` 指本 SKILL.md 所在目录；`scripts/` 与 `references/` 相对它解析。

## 配置文件

优先读取 `--config` 指定路径，其次 `$DV_AGENT_CONFIG`，再次项目根的 `.dv-agent/config.json`，都没有则用内置默认。完整字段见 `references/config.md`。

最小配置：

```json
{
  "simulator": "vcs",
  "waveform": "xdebug",
  "tools": { "log": "builtin", "coverage": "xcov" },
  "project": { "make_targets": { "sim.compile": "compile", "sim.run": "run" } }
}
```

## 逻辑动作清单

| 类别 | 动作 | 后端来源 |
|---|---|---|
| 仿真 | `sim.compile` `sim.run` `sim.regression` `sim.wave` `sim.clean` | `simulator` |
| 波形 | `wave.open` `wave.value` `wave.scope` `wave.list` `wave.txn` `wave.event` `wave.changes` | `waveform` |
| 设计库 | `db.driver` `db.load` | `tools.design` |
| 覆盖率 | `cov.tests` `cov.metrics` `cov.scope` `cov.holes` | `tools.coverage` |
| 日志 | `log.triage` `log.stats` `log.regression` | `tools.log` |
| 位运算 | `bit.eval` `bit.slice` `bit.conv` | `tools.bit` |
| 断言 | `sva.list` `sva.explain` | `tools.assertion` |
| 执行 | `eda.run` | `tools.eda` |

各后端的命令细节见 `references/simulators.md`、`references/waveform.md`、`references/tools.md`。

## 与其它 skill 的关系

- `dv-debug` 用 `wave.*` / `db.*` / `log.*` / `bit.*`。
- `dv-sim-regression` 用 `sim.*` / `eda.run`。
- `dv-coverage` 用 `cov.*`。
- `dv-assertion` 用 `sva.*`。
- `dv-agent`（总控）在每次跨后端操作前先调用本 skill。

## 注意

- 命令模板里的 `{top}` `{test}` `{seed}` `{wave}` `{log}` `{simv}` `{file_list}` 会被配置 `paths` 里的同名项替换；`{plusargs}` 是用户额外参数。
- 波形后端为 `wave-mcp` 时，`command` 字段是 **MCP 调用形式**（`mcp:<server>.<tool>(args)`），不是 shell 命令；调用前先确认该 server 已注册。
- 所有后端都可能不存在（本机通常没有 VCS/Verdi），此时按 `hint` 走降级路径，并在报告里写明「该结论来自日志/波形文件，而非工具查询」。
