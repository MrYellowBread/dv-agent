# dv-agent 结构说明

本文说明 dv-agent 的分层、目录职责、依赖关系与扩展规则。**结构不变量的机器校验**见 `scripts/audit_repo.py`。

## 分层

```
┌─────────────────────────────────────────────────────────────┐
│ 入口层    dv-agent                                          │  路由：识别阶段 → 派活 → 管交接
├─────────────────────────────────────────────────────────────┤
│ 基础设施  dv-toolchain   逻辑动作 → 真实命令、配置校验      │  可被任意 skill 调用
│           dv-shared      共享约定的单一真源                 │  只被引用，不产出交付物
├─────────────────────────────────────────────────────────────┤
│ 流程层    ①plan ②env ③stimulus ④checker ⑤coverage         │
│           ⑥assertion ⑦simulation ⑧debug ⑨closure ⑩report │
└─────────────────────────────────────────────────────────────┘
```

四层的分工边界：

| 层 | 职责 | 不做什么 |
|---|---|---|
| 入口 | 判断「现在该做哪一步」、转交、维持阶段交接物 | 不写代码、不给技术结论 |
| 基础设施 | 提供可复用的机制（命令解析、共享约定） | 不做具体 DV 任务 |
| 流程 | 给出该阶段的方法论、判据、产出格式 | 不重复定义共享约定 |
| 共享 | 目录/证据/术语/动作名的权威定义 | 不产出任何交付物 |

## 目录职责

| 路径 | 职责 | 随安装分发 |
|---|---|---|
| `skills/<name>/SKILL.md` | 一个 skill 的说明书：frontmatter + 固定小节 | 是 |
| `skills/<name>/references/*.md` | 该 skill 的模板、清单、模式库 | 是 |
| `skills/<name>/scripts/*.py` | 随 skill 分发的可执行工具 | 是 |
| `skills/dv-shared/references/` | 共享约定真源（布局/证据/动作/术语） | 是 |
| `plugins/<name>/` | DSH 插件 bundle：宿主工具 + 客户端界面。**不随 skill 安装**，用插件管理器安装其目录 | 否（单独安装） |
| `scripts/` | 仓库维护工具：校验、审计、生成、安装、打包 | 否（仅开发用） |
| `tests/` | 单元测试 | 否 |
| `config/` | 配置样例 + 配置 schema（生成物） | 样例随包 |
| `docs/` | 结构与写作规范 | 是 |
| `dv-agent.manifest.json` | 机器可读 skill 索引（生成物） | 是 |
| `VERSION` / `CHANGELOG.md` | 版本与变更记录 | 是 |

**关键区分**：`skills/*/scripts/` 是**运行时**（skill 被加载后模型会调用它）；仓库根 `scripts/` 是**维护时**（人改仓库时用）。两者刻意同名不同位置，文档里一律写全路径避免混淆。

## 依赖关系

```
                    ┌──────────────┐
                    │  dv-agent    │  路由表必须覆盖全部 skill
                    └──────┬───────┘
             ┌─────────────┼─────────────┐
             ▼             ▼             ▼
      ┌────────────┐ ┌───────────┐ ┌──────────────┐
      │ dv-toolchain│ │ dv-shared │ │ 12 个流程 skill │
      └────────────┘ └───────────┘ └──────────────┘
             │             ▲               │
             └─────────────┴───────────────┘
                    流程 skill 引用基础设施
```

- 流程 skill **不得**引用其它流程 skill 的资源文件（那是跨 skill 依赖，会断链）；要协作就写「加载 X skill 后读它的 references/…」。
- 共享约定只允许在 `dv-shared` 定义一次，其它 skill 引用而不复制。
- 工具能力只允许在 `dv-toolchain` 定义（命令映射、配置 schema），其它 skill 只说逻辑动作。
- **插件是可选加速器，不是前提**：每个插件都必须有一条 skill 侧的可执行降级路径（自带的 `scripts/` 离线工具 + 手工规则），这样插件未安装、凭据缺失或不兼容时流程仍然走得通，且结论里能标明哪些步骤未经工具辅助。

## 机器可校验的不变量

`scripts/audit_repo.py` 逐条检查，全部为 ERROR（影响退出码）：

| 不变量 | 说明 |
|---|---|
| 无裸跨 skill 路径 | 正文里不得出现 `` `<skill>/references/x.md` `` 形式（宿主无法解析） |
| 跨 skill 引用可达 | `` `<skill>` skill 的 `references/x.md` `` 指向的文件必须存在 |
| 同 skill 引用可达 | `` `references/x.md` `` 必须存在于本 skill 内 |
| 路由覆盖 | `dv-agent` 的路由表必须列出除自身外的每个 skill |
| stage/order 唯一 | 流程 skill 之间 stage 与 order 不得重复 |
| 共享真源唯一 | `workspace_layout.md` 等只允许存在于 `dv-shared` |
| 小节齐全 | 流程 skill 必须有 8 个固定小节 |
| manifest 一致 | `dv-agent.manifest.json` 与实际 frontmatter 一致 |
| schema 一致 | `config/dv-agent.config.schema.json` 与代码里的 `CONFIG_SCHEMA` 一致 |
| 脚本可编译 | skill 内 Python 脚本语法正确 |

`scripts/validate_skills.py` 负责单 skill 合规：frontmatter 必填项、`name` 为 kebab-case 且与目录名一致、正文 ≤ 8192 字符（宿主的工具结果裁剪阈值）。

## 生成物

以下文件**不要手改**，改源头后重新生成：

| 文件 | 生成命令 |
|---|---|
| `dv-agent.manifest.json` | `python scripts/gen_manifest.py --write` |
| `config/dv-agent.config.schema.json` | `python scripts/gen_schema.py --write` |

两者都有 `--check` 模式，供 CI 判断是否过期。

## 扩展规则

### 加一个流程 skill

1. 建 `skills/<name>/SKILL.md`，frontmatter 写 `name` / `description`（含具体触发场景）/ `whenToUse` / `metadata{stage,order,upstream,downstream}`。
2. 正文按 8 个固定小节写：`目标 → 适用边界 → 前置条件 → 工作流程 → Done 判据 → 输出格式 → 常见陷阱 → 参考`。
3. 细节写进 `references/*.md`，SKILL.md 正文控制在 3000~6000 字符。
4. 在 `dv-agent/SKILL.md` 的路由表加一行；需要共享约定就引用 `dv-shared`，**不要复制正文**。
5. 在 `skills/dv-agent/references/dv_flow_map.md` 补该阶段段落。
6. 跑 `python scripts/validate_skills.py && python scripts/audit_repo.py && python scripts/gen_manifest.py --write`。

### 加一个工具后端

1. 在 `skills/dv-toolchain/scripts/dv_tool.py` 的对应表里加后端定义（命令模板 + 可用性判定方式）。
2. 在 `skills/dv-toolchain/references/` 对应映射文档里补一行说明。
3. 若新增了配置项，同步改 `CONFIG_SCHEMA` 并重新生成 schema 文件。

### 加一条共享约定

1. 先判断是否真的跨 skill 复用——只在一个 skill 用就写进那个 skill。
2. 写进 `skills/dv-shared/references/` 对应文件。
3. 引用方改成 `` `dv-shared` skill 的 `references/<file>.md` `` 形式。

## 变更影响面

改动共享层（`dv-shared`）会影响全部 skill；改动 `dv-toolchain` 会影响所有涉及工具调用的 skill。因此：

- 共享层与工具层的改动**必须**跑完整审计与测试；
- 措辞类改动进 `CHANGELOG.md`；
- 约定语义变更要在被引用的 skill 里同步措辞，避免口径漂移。
