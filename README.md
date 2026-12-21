# dv-agent

**芯片验证 agent —— 把 DV 全流程固化成可复用的 skill，并以仓库形式分发。**

dv-agent 由「1 个总控入口 + 2 个基础设施层 + 12 个流程 skill」组成。每个 skill 是一个自包含的任务说明书（SKILL.md + references），让 coding agent 在芯片验证的每个阶段都有明确的**动作、判据和证据要求**，而不是凭通用知识自由发挥。

![dv-agent 技能路由架构图](docs/images/dv-agent-skill-architecture.png)

## 它解决什么

| 痛点 | dv-agent 的做法 |
|---|---|
| 每个阶段要重新交代一遍「怎么做、做到什么程度算完」 | 每个阶段一个 skill，带固定的 Done 判据与输出格式 |
| agent 不知道该跑哪条命令，换仿真器就得重写 | 逻辑动作 + 可配置后端（仿真器/波形工具都能多选） |
| 结论没有依据，凭印象说「应该没问题」 | 强制证据链：每个结论要指到日志行、波形时间点或 RTL 行 |
| 上下文被大日志撑爆 | 日志压缩（xloc）、证据落盘、报告只引用路径 |
| 经验留在一次会话里 | 阶段⑩强制把经验回灌进对应 skill 的 `references/` |

## 先检查 Agent 能做什么

每个 skill 都带有独立的 `tdd/`。在仓库根目录运行以下离线检查，报告写入当前目录的 `.dv-agent/evaluation/`，不调用模型。

```bash
python skills/dv-debug/tdd/run.py
python skills/dv-agent/tdd/run.py test --all
python skills/dv-agent/tdd/run.py integration
python skills/dv-agent/tdd/run.py corpus
python skills/dv-agent/tdd/run.py report --history
```

`corpus` 需要 Icarus Verilog 和 vvp。正常设计、已知缺陷、检查器错误会分开验证，工具缺失时结果为未完成。比较同模型有无 DV-Agent 的检出率、误报率、时间和费用，使用[评测指南](skills/dv-agent/references/evaluation.md)中的按需对照流程。公开样例通过率不能推算模型检出率。

## 快速开始

```bash
# Linux / LSF
./install.sh                                  # 装到当前项目的 .dsh/.agents/.claude skill 目录
./install.sh --scope user --mode copy        # 装到用户级，复制而非软链
./install.sh --with-config --with-mcp        # 同时生成 .dv-agent/config.json 与 .mcp.json
./install.sh --check                         # 只检查不安装
```

```powershell
# Windows
.\install.ps1
.\install.ps1 --scope user --mode copy
.\install.ps1 --with-config --with-mcp
```

安装后重启会话即可发现这些 skill（DSH 需要重连，skill 目录的变化不会热更新到已打开的会话）。

### 部署模式

| 模式 | 行为 | 适用 |
|---|---|---|
| `link`（默认） | 软链；Windows 无软链权限时自动改用**目录联接(junction)**，源目录改动即时生效 | 开发 dv-agent 本体 |
| `copy` | 复制快照 | 目标机器无软链权限，或要冻结版本 |

安装器只移除/覆盖**本仓库部署的项**；遇到同名但不是本仓库的 skill 会先备份为 `<name>.backup-<时间戳>` 再替换，不会直接删除你的文件。

### 验证部署结果

```bash
python scripts/dv_install.py check       # 部署状态 + 后端可用性
python scripts/dv_install.py discover     # 模拟宿主扫描规则，列出真正会被发现的 skill
```

`discover` 按宿主规则（只认一级 `<root>/<name>/SKILL.md`、校验 kebab-case 名称与 description）逐个根目录扫描，是「装完到底能不能被加载」的直接答案。

### 目标目录

| 目标 | 项目级 | 用户级 |
|---|---|---|
| DeepSeek Harness | `<project>/.dsh/skills` | `~/.dsh/skills` |
| agents 通用标准（Claude Code 2.x / Codex / DSH 共用） | `<project>/.agents/skills` | `~/.agents/skills` |
| Claude Code | `<project>/.claude/skills` | `~/.claude/skills` |

宿主只识别**一级目录 bundle**（`<root>/<name>/SKILL.md`），嵌套的 `**/SKILL.md` 不会被发现——安装器已按此规则部署。

## DV 流程与 skill 映射

| # | 阶段 | skill | 产出 |
|---|---|---|---|
| ① | 规格 → 验证计划 | `dv-spec-plan` | 功能点清单、测试点矩阵、覆盖模型初稿 |
| ② | UVM 环境搭建 | `dv-tb-env` | env/agent/scoreboard 骨架、filelist、Makefile、冒烟用例 |
| ③ | 激励与场景 | `dv-stimulus` | sequence 层次、约束随机化、场景库 |
| ④ | 检查器与参考模型 | `dv-checker` | scoreboard、黄金模型、协议检查维度 |
| ⑤ | 覆盖率建模 | `dv-coverage` | covergroup/cross、覆盖率基线、未覆盖归因 |
| ⑥ | 断言开发 | `dv-assertion` | SVA 列表、语义说明、bind 与复位处理 |
| ⑦ | 仿真与回归 | `dv-sim-regression` | 回归结果、失败分类、覆盖率增量 |
| ⑧ | 失败调试 | `dv-debug` | 根因结论、证据链、修复建议 |
| ⑨ | 收敛与签核 | `dv-closure` | 收敛证据表、签核结论、遗留项 |
| ⑩ | 报告与沉淀 | `dv-report` | 报告、待办、回灌进 skill 的经验 |
| ⑪ | 历史问题单分析（横切） | `dv-issue-analysis` | 模块/错误类型/根因/阶段四维标注、分布报表、标签校准 |
| ⑫ | 项目全流程监控与排期（横切） | `dv-manager` | 任务分解、人日估算、甘特排期、回归/覆盖率进度、红黄绿健康度 |

另有三个基础设施 skill：

| skill | 职责 |
|---|---|
| `dv-agent` | 总控路由：判断阶段、派活、管阶段交接物 |
| `dv-toolchain` | 工具链解析：逻辑动作 → 真实命令；配置校验与后端可用性检查 |
| `dv-shared` | 共享约定单一真源：工作区布局、证据纪律、逻辑动作速查、术语口径 |

## 工具链：仿真器与波形工具都可多选

所有 skill 只写**逻辑动作**（`sim.compile`、`wave.value`、`cov.metrics`…），由 `dv-toolchain` 按配置解析成真实命令。

```json
{
  "simulator": "vcs",
  "waveform": "xwave",
  "tools": { "design": "xdebug", "coverage": "xcov", "log": "builtin", "bit": "xbit", "assertion": "xsva", "eda": "xeda-runner" }
}
```

可选值：

- **仿真器**：`vcs` / `xcelium` / `questa` / `iverilog`
- **波形后端**：`xwave` / `xdebug` / `wave-mcp`（MCP 服务）/ `verdi`
- **工具后端**：设计库 `xtrace`/`xdebug`；覆盖 `xcov`；日志 `builtin`（默认，随包分发）/`xloc`/`dv_tools`；位运算 `xbit`；断言 `xsva`；命令执行 `xeda-runner`

```bash
python skills/dv-toolchain/scripts/dv_tool.py list                    # 全部逻辑动作
python skills/dv-toolchain/scripts/dv_tool.py resolve --action wave.value
python skills/dv-toolchain/scripts/dv_tool.py resolve --action wave.value --backend wave-mcp
python skills/dv-toolchain/scripts/dv_tool.py doctor                  # 后端可用性
python skills/dv-toolchain/scripts/dv_doctor.py --project .           # 环境自检
```

解析优先级：**项目 Makefile 原生 target > 选定后端的原生命令 > 降级提示**。工具不可用时不会臆造命令，而是给出可执行的降级路径（读日志导出、grep 统计、人工确认）。

## 与已有资产的关系

dv-agent 不重复造轮子，工具交给已有仓库，知识复用已有 skill：

| 资产 | 职责 |
|---|---|
| xverif / xwave / xtrace | 波形、设计库、覆盖、断言、日志、位运算、EDA 命令执行（后端） |
| dv_tools | 日志分析、回归分析与失败聚类、SV 依赖分析 |
| chip-verif-reviewer（`dv_reviewer`） | 测试点分层评审细则与协议 checklist（阶段①复用） |
| UVM-Examples-master | UVM TB 实例参考（阶段②对齐结构与命名） |

详见 `skills/dv-agent/references/asset_map.md`。

## 目录结构

```
dv-agent/
├── VERSION                            # 版本号（打包与 manifest 引用）
├── CHANGELOG.md
├── dv-agent.manifest.json             # 机器可读 skill 索引（生成物）
├── install.sh / install.ps1           # 安装器（薄封装，真实逻辑在 scripts/dv_install.py）
├── AGENTS.md                          # 给读 AGENTS.md/CLAUDE.md 的宿主用的入口提示
├── README.md
├── config/
│   ├── dv-agent.config.example.json
│   └── dv-agent.config.schema.json    # 配置 schema（生成物，真源在 dv_tool.py）
├── docs/
│   ├── architecture.md                # 分层、依赖、不变量、扩展规则
│   └── skill-authoring.md             # skill 写作规范与引用规则
├── scripts/                           # 仓库维护工具（不随安装分发）
│   ├── validate_skills.py             # 单 skill 合规校验
│   ├── audit_repo.py                  # 跨 skill 结构审计（引用/路由/真源/manifest）
│   ├── gen_manifest.py                # 生成 manifest
│   ├── gen_schema.py                  # 生成配置 schema
│   ├── dv_install.py                  # 部署 / 检查 / 卸载 / 发现
│   ├── package_dv_agent.py            # 打包分发件
│   └── run_tests.py                   # 测试入口
├── tests/                             # 单元测试（stdlib unittest）
├── plugins/                           # DSH 插件包（不随 skill 安装，用插件管理器安装）
│   └── dv-issue-analysis/             # 历史问题单分析：宿主工具 + 会话卡片 + 右侧栏报表页
│       ├── index.js                   # 宿主半：九个模型工具
│       ├── client.js                  # 客户端半：分布卡片与报表页
│       ├── lib/                       # 归一化、相似度、阶段、校准、provider、报表
│       ├── locale/ docs/ icon.svg
│       └── test/smoke.mjs             # 端到端自检
└── skills/                            # 15 个 skill（入口 + 2 基础设施 + 12 流程）
    ├── dv-agent/                      # 总控路由
    ├── dv-toolchain/                  # 工具链解析（自带 scripts/ 运行时工具）
    ├── dv-shared/                     # 共享约定单一真源
    └── dv-<阶段>/                     # 12 个流程 skill
        ├── SKILL.md
        ├── references/
        └── scripts/                   # 按需
```

安装后在 DV 项目里会生成 `.dv-agent/`（计划、回归、证据、报告、经验、问题单分析），约定见 `dv-shared` skill 的 `references/workspace_layout.md`。

## 插件：历史问题单分析

`plugins/dv-issue-analysis/` 是一个 DSH bundle，把 `dv-issue-analysis` skill 的机械部分做成工具与界面：

| 形态 | 提供什么 |
|---|---|
| 模型工具（9 个） | `issue_ingest` / `issue_evidence` / `issue_similar` / `issue_label_write` / `issue_label_confirm` / `issue_phase_locate` / `issue_aggregate` / `issue_calibration` / `issue_reports` |
| 会话内卡片 | `issue_reports` 的结算结果渲染成四维分布卡片，替代原始 JSON |
| 右侧栏页面 | 读取 `.dv-agent/issues/reports/latest.json`，展示最新一次分析的分布、口径与置信度提示 |

安装走插件管理器（**不要**手抄进 profile）：

```
plugin_manager  action=install_bundle  target=<仓库绝对路径>/plugins/dv-issue-analysis
```

插件不随 skill 自动安装；未安装时 skill 按 `references/plugin_usage.md` 的降级流程用 `skills/dv-issue-analysis/scripts/issue_tool.py` 离线完成入库与报表。详见 [plugins/dv-issue-analysis/README.md](plugins/dv-issue-analysis/README.md)。

## 开发

四个检查项，提交前全绿：

```bash
# 1) 单 skill 合规（frontmatter、命名 kebab-case、长度上限 8192 字符）
python scripts/validate_skills.py

# 2) 跨 skill 结构自洽（引用可达、路由覆盖、共享真源唯一、manifest 一致）
python scripts/audit_repo.py

# 3) 生成物与实际一致（CI 用 --check 判过期）
python scripts/gen_manifest.py --write
python scripts/gen_schema.py --write

# 4) 单元测试
python scripts/run_tests.py

# 5) 插件自检（无网络，临时工作区跑完整链路）
<node> plugins/dv-issue-analysis/test/smoke.mjs
<node> plugins/dv-issue-analysis/test/calibration-scale.mjs

# 安装器自检与宿主发现模拟
python scripts/dv_install.py check
python scripts/dv_install.py discover
```

约定：

- `name` 必须 kebab-case 且与目录名一致；`description` 必须含**具体触发场景**，否则模型不会在正确时机加载它。
- SKILL.md 正文（不含 frontmatter）不超过 **8192 字符**（宿主的工具结果裁剪阈值），目标 3000~6000；细节推到 `references/`。
- **禁止裸跨 skill 路径**（`` `dv-xxx/references/y.md` ``）：宿主只把当前加载 skill 的基目录交给模型，裸路径必然断链。跨 skill 引用写成 `` `dv-xxx` skill 的 `references/y.md` ``。
- 共享约定只定义在 `dv-shared`，其它 skill 引用而不复制。
- 新增 skill：建 `skills/<name>/SKILL.md` → 写 frontmatter → 在 `dv-agent` 路由表加一行 → 在 `references/dv_flow_map.md` 补一段 → 跑四个检查 → 重装。详见 `docs/skill-authoring.md`。

## 许可

本项目使用 MIT 许可证，详见 [LICENSE](LICENSE)。
