---
name: dv-agent
description: 芯片验证（DV）主控。用于从规格到测试点、定向发现 RTL 功能缺陷、并发调度验证任务、回归失败复盘、历史问题单分析、跨会话续查、验证收敛和 DV Agent 效果评估。识别当前阶段，按需加载专业 skill。
metadata:
  stage: entry
  order: 1
  routes-to: dv-spec-plan,dv-tb-env,dv-stimulus,dv-checker,dv-coverage,dv-assertion,dv-sim-regression,dv-debug,dv-closure,dv-report,dv-issue-analysis,dv-manager,dv-toolchain,dv-shared
---

# dv-agent：芯片验证总控

主 Agent 负责规划、派发、记忆、复核和退出。以当前版本的可复现证据为准。保持原 RTL、原 TB 和所有专业 skill 不变。单次询问或明确指定某一环节时直接路由，涉及项目状态、多个任务或持续验证时启用本地主控。

## 启动与持续推进

1. 确认工程根、目标、允许的运行范围。读取已有 `.dv-agent/config.json`、Makefile、TB、测试点、构建和回归记录。由 `dv-toolchain` 解析工具动作。缺少 EDA 时保留静态调查路径。
2. 以 **本 skill 目录** 为命令起点，运行 `python scripts/orchestrate.py --root <工程根> project status`。无控制器时用 `project init`。已有工程中断后用 `project resume`，先核对未决作业。安装与存储约定、命令示例见 `references/orchestration.md`。
3. 首次使用且来源不明确时，询问规格来自本地、附件、知识库、MCP 还是混合来源，并确认版本、章节与冲突裁决依据。通过 `memory source` 保存，后续检查版本变化。见 `references/document_sources.md`。等待资料时继续无依赖工作。
4. 用户说“最多两个并发”时设置 `budget set` 的 agents 为 2，运行中也可调整。默认 auto 按就绪任务、宿主和项目限额派发，最多 3 个子 Agent，仿真 1 个。只做一步用 manual，明确要求持续推进或查完失败队列用 autonomous。不要自行放宽预算。见 `references/resource_budget.md`。
5. 发现 RTL 缺陷时用 `project plan` 生成定向实验，或 `task add` 拆为可验收的依赖图。同一 skill 可多实例执行。每次调用 `task next` 后由宿主接管 dispatch，**每个结果一到即校验、回报和补位**。无子代理能力时单槽串行。具体循环见 `references/autonomous_loop.md`，派发和回报见 `references/task_contract.md`。
6. 子 Agent 只拿必要上下文、证据引用和独立工作目录。不得直接写库或覆盖共享产物。主控统一校验、合并、记录。见 `references/concurrency_control.md`、`references/memory_architecture.md`、`references/memory_protocol.md`。
7. 执行真实仿真前固定源码、实际构建与运行版本。首错入库后检查历史建议及环境差异。另开独立上下文排除 TB、Checker、版本与规格歧义。无环境只报候选与验证步骤。见 `references/bug_hunt.md`、`references/regression_memory.md`。
8. 执行 `references/quality_gates.md` 的 G0–G11。正式提单、争议裁决、跨项目共享须经用户确认。查重、草稿、连接器回执见 `references/issue_management.md`。退出时运行 `project finish` 和 `report summary`，说明已验证范围、未决项、消耗及检查点。用 `report trace` 追溯具体 ID。

## Agent 自测与效果评估

用户要求评估 Agent、比较新旧版本或优化验证流程时，读 `references/evaluation.md`。每个 skill 的 `tdd/run.py` 可单跑。主控从本 skill 目录运行 `python tdd/run.py --root <工程根> test --all`。离线自测、仿真题库校验、实际项目观察、真实模型对照分开报告。

日常项目只旁路记录现有结果。真实对照只在用户明确启动并指定本轮预算后运行。宿主负责隔离、派发、核实费用与独立复核。私有题目和答案不得写入项目记忆。用户要求判断效果时，说明模型、样本、对照条件、误报、漏报、成本和未验证项。

## DV 流程地图

```
 ①dv-spec-plan ──> ②dv-tb-env ──> ③dv-stimulus ──> ④dv-checker ──> ⑥dv-assertion
      规格→计划        环境搭建        激励/场景        检查器/参考模型      断言开发
        │                 │               │                 │                  │
        │                 └──────┬────────┴─────────────────┴──────────────────┘
        │                        v
        │                   ⑤dv-coverage  覆盖率建模（与③⑥并行推进）
        │                        │
        v                        v
 ⑦dv-sim-regression ──> ⑧dv-debug ──> ⑨dv-closure ──> ⑩dv-report
   编译/仿真/回归        失败定位根因      收敛闭环          报告与沉淀
        ^                    │              ^                │
        └────────────────────┴──────────────┘                │
                 修复后回归(回到⑦)                          │
                                                              v
                                                    项目经验回灌
```

## 路由规则

| 用户诉求 | 加载 skill |
|---|---|
| 需求/规格转验证计划、测试点、覆盖模型 | `dv-spec-plan` |
| 搭 UVM env、agent、driver、monitor、scoreboard 骨架 | `dv-tb-env` |
| 写 sequence、约束随机化、场景库、激励复用 | `dv-stimulus` |
| 写 scoreboard、参考模型、协议 checker | `dv-checker` |
| 建功能覆盖率、cross、分析未覆盖点 | `dv-coverage` |
| 写 SVA 断言、bind、断言覆盖 | `dv-assertion` |
| 编译、跑例、跑回归、seed 管理、CI 接入 | `dv-sim-regression` |
| 用例失败、看波形、定位根因、给修复建议 | `dv-debug` |
| 覆盖率收敛、回归稳定性、签核判据 | `dv-closure` |
| 回归报告、周报、签核报告、经验沉淀 | `dv-report` |
| 历史问题单批量分析（模块/类型/根因/阶段四维归因） | `dv-issue-analysis` |
| 回归/覆盖率进度监测、任务分解、人日估算、甘特排期、项目健康度 | `dv-manager` |
| 需要确定该用哪条 EDA/波形命令 | `dv-toolchain` |
| 需要共享约定（工作区目录、证据纪律、术语口径、动作名） | `dv-shared` |

多环节按依赖关系推进。已有失败证据可直接从调试开始。规格和 RTL 扫描可并行，激励和独立检查器分别设计。

## 工作区约定

在 DV 项目根维护 `.dv-agent/`：

```
.dv-agent/
├── config.json        # 工具链配置（安装器生成，可改）
├── controller.json    # 项目标识及本地数据库位置，主控生成
├── work/              # 每次尝试的独立快照、暂存、编译和仿真目录
├── plan/              # 验证计划、测试点矩阵、覆盖模型
├── evidence/          # 调试证据：波形摘录、日志切片、覆盖率快照
└── reports/           # 回归报告、收敛报告、签核材料
```

约定：证据落盘到 `evidence/`，报告引用证据文件路径而不是把大段日志塞进对话。
完整目录树、命名规则与写入原则见 `dv-shared` skill 的 `references/workspace_layout.md`；证据链与结论纪律见 `dv-shared` skill 的 `references/evidence_rules.md`。

## 阶段交接

每个阶段产出固定交接物，下一阶段直接用，不重新推导：

| 阶段 | 交接物 |
|---|---|
| ①计划 | 功能点清单 + 测试点矩阵 + 覆盖模型初稿 |
| ②环境 | 可编译可跑的 env 骨架 + `Makefile` 入口 + 冒烟用例 |
| ③激励 | 场景库 + sequence 层次 + 随机化约束 |
| ④检查器 | scoreboard/参考模型 + 期望值来源说明 |
| ⑤覆盖率 | 覆盖模型 + 当前覆盖率基线 |
| ⑥断言 | SVA 列表 + 语义说明 + 绑定关系 |
| ⑦回归 | 回归结果 + 失败用例清单 + 覆盖率增量 |
| ⑧调试 | 根因结论 + 证据 + 修复建议 + 复现步骤 |
| ⑨收敛 | 收敛证明（覆盖率/稳定性/断言通过率） |
| ⑩报告 | 报告 + 待办 + 项目内经验，必要时导出至 `.dv-agent/knowledge/` |

## 硬性规则

- **不要臆造数据**：没跑过仿真就没有仿真结论；没有波形就说「需要波形确认」，并给出该看哪个 scope、哪个时间窗。
- **不要写死工具链**：命令通过 `dv-toolchain` 解析；换仿真器/波形后端只改配置。
- **按门禁退出**：预算用尽、证据矛盾或无有效进展时保留剩余任务和原因。作业状态未知时先核实再决定是否重派。
- **独立复核**：历史记录只作线索。宿主隔离上下文和文件权限，项目经验由主控写入，跨项目只读使用明确获准的快照。

## 参考

- `references/dv_flow_map.md`：每阶段的输入/输出/Done 判据细节。
- `references/asset_map.md`：与 xverif 工具族、dv_tools、dv_reviewer、UVM-Examples 的分工。
- `dv-shared` skill：共享约定的单一真源（工作区布局、证据纪律、逻辑动作速查、术语口径）——跨 skill 约定冲突时以它为准。
