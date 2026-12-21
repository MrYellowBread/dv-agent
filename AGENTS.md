# dv-agent — 芯片验证 agent 入口

本仓库是 **dv-agent** 的分发源：芯片验证全流程的 skill 包。宿主（DeepSeek Harness / Claude Code / Codex 等）从 `<root>/.dsh/skills`、`<root>/.agents/skills` 或 `<root>/.claude/skills` 发现这些 skill。

## 怎么用

安装后，agent 侧不需要特殊配置：遇到芯片验证任务时，先加载 `dv-agent`（总控入口），它会判断当前处于 DV 流程的哪一步，再路由到对应 skill。

未安装 skill 的宿主也可以直接读本文件获得同样的路由逻辑。

## 路由表

| 用户诉求 | skill |
|---|---|
| 需求/规格转验证计划、测试点、覆盖模型 | `dv-spec-plan` |
| 搭 UVM env、agent、driver、monitor、scoreboard | `dv-tb-env` |
| 写 sequence、约束随机化、场景库 | `dv-stimulus` |
| 写 scoreboard、参考模型、协议 checker | `dv-checker` |
| 建功能覆盖率、cross、分析未覆盖点 | `dv-coverage` |
| 写 SVA 断言、bind、断言覆盖 | `dv-assertion` |
| 编译、跑例、跑回归、seed 管理 | `dv-sim-regression` |
| 用例失败、看波形、定位根因 | `dv-debug` |
| 覆盖率收敛、回归稳定性、签核 | `dv-closure` |
| 回归报告、周报、签核报告、经验沉淀 | `dv-report` |
| 历史问题单批量分析（模块/类型/根因/阶段四维归因） | `dv-issue-analysis` |
| 回归/覆盖率进度监测、任务分解、人日估算、甘特排期、项目健康度 | `dv-manager` |
| 需要共享约定（工作区目录、证据纪律、术语口径、动作名） | `dv-shared` |
| 确定该用哪条 EDA/波形命令 | `dv-toolchain` |

## 通用规则

1. **先读配置再动手**：读 `.dv-agent/config.json`（仿真器、波形后端、Makefile target、MCP servers）。
2. **不写死工具链**：命令经 `dv-toolchain` 的逻辑动作解析（`sim.compile`、`wave.value`、`cov.metrics`…）。
3. **证据先于结论**：结论要指到日志行、波形时间点、RTL 行或覆盖率条目；工具不可用时按降级提示走，并标注证据来源。
4. **项目编排**：由 `dv-agent` 主控按任务依赖、证据和预算推进。manual 逐次确认，auto 按就绪任务派发，autonomous 持续分析失败队列。默认并发上限 3，可调整。宿主实际启动子任务。
5. **经验回灌**：项目私有证据经主控入库，复核后优先使用。跨项目共享、争议裁决、正式提单须用户确认。保留专业 skill 原样。
6. **跨 skill 引用用 skill 名**：需要别的 skill 的资源时，加载那个 skill 后读它的 `references/…`；不要写裸相对路径。

## 维护 Agent 的 TDD 流程

变更行为前，先在对应 skill 的 `tdd/` 补一个能复现问题的用例和反例，保存旧版失败原因。改动后跑单项测试、全量回归和集成交接，重构后再复跑。修改公共逻辑只改主控的 `tdd/framework/`。不要用关键词匹配替代可观察行为，不要为通过测试删除有效反例。评测入口和门禁见 `dv-agent` skill 的 `references/evaluation.md`。保留集与项目数据不得放在打包目录内。

## 目录约定

DV 项目根维护 `.dv-agent/`：`config.json`、`plan/`、`regression/`、`evidence/`、`schedule/`、`status/`、`issues/`、`knowledge/`、`reports/`。证据落盘、报告引用路径，不把大段日志塞进对话。详见 `dv-shared` skill 的 `references/workspace_layout.md`。

## 安装

```bash
./install.sh --with-config --with-mcp     # Linux / LSF
.\install.ps1 --with-config --with-mcp    # Windows
```

历史问题单分析插件（`plugins/dv-issue-analysis/`）不随 skill 安装，用 DSH 的插件管理器安装该目录。维护检查：`python scripts/validate_skills.py`、`python scripts/audit_repo.py`、`python scripts/gen_manifest.py --check`、`python scripts/run_tests.py`、`<node> plugins/dv-issue-analysis/test/smoke.mjs`
