# Changelog

本文件记录 dv-agent 的结构性变更。约定语义的变化会影响所有 skill，因此共享层与工具层的改动必须在此登记。

## 0.3.1 — 内置日志后端

### 新增

- **`skills/dv-toolchain/scripts/dv_log.py`**：dv-agent 自带的日志分析器，纯标准库，
  不依赖 xloc / dv_tools，作为 `log.triage` / `log.stats` / `log.regression` 的
  `builtin` 后端。**这是唯一随包分发、在任何机器上都可用的日志后端**，因此成为
  `tools.log` 的默认值；`xloc` 与 `dv_tools` 保留为可选增强。
  - `triage`：首个错误（行/时间/路径/ID）+ 按签名聚类 + 上下文切片
  - `stats`：`UVM_FATAL/ERROR/WARNING/INFO` 计数 + 按签名分布
  - `regression`：逐日志明细 + 按 test 判 `ALWAYS_FAIL`/`FLAKY`/`PASS` + 重跑命令 + `failures.csv`
  - `signature`：解释某行归到哪个签名（调试用）
- **`docs/research/dv_ai_agent_feasibility_2026-12-01.md`**：AI Agent 开发调研与可行性分析。

### 修复

- **`dv_log.py` 解析器把消息首词当成 ID**：`UVM_FATAL abort!` 被解析成 id=`abort`、
  msg=`!`，导致签名规则全部失配（timeout/X 类错误一律落到 `OTHER`）、统计计数偏多。
  ID 改为只认「全大写且≥2 字符」（`SEQTIMEOUT`/`ID10`/`SCBDATA`）。
- **自定义 report 格式行被当成一条错误**：三要素（时间/`[path]`/ID）全无且消息是
  单个含连字符的长 token 时判为未解析，计入 `unparsed_uvm_lines` 而不进统计。
- **`triage_text` 键名错误**：格式化模板用 `{sev}` 而记录字段是 `severity`，`--text` 直接 `KeyError`。
- **`parse_test_seed` 认不出 `_seed42`**：`<test>_seed42.log` 把整串当 test 名、seed 丢失，
  导致同 test 的不同 seed 无法聚类。
- **`signature` 子命令缺 `--text` 参数**：统一取 `getattr(args, "text", False)`，避免
  `AttributeError`。
- **`dv_tool.py list` 与 `doctor` 的后端归属错误**：`backend_table()` 对工具类返回全表，
  于是 `xbit` 出现在 `log.*` 的候选里、`builtin` 出现在 `assertion` 下，误导选型与可用性判断。
  现在只列**真正声明了该动作**的后端，`doctor` 亦按类别过滤。
- **`run_tests.py --pattern` 过滤失效**：`discover()` 返回嵌套套件，直接迭代拿到的是
  `TestSuite` 而非叶子 `TestCase`，按 id 过滤永远命不中。改为递归展开叶子用例。

### 变更

- `config/dv-agent.config.example.json` 的 `tools.log` 默认改为 `builtin`；
  配置 schema 的 `tools.log` 枚举增加 `builtin`。
- 同步 `README.md`、`dv-toolchain` 的 `SKILL.md` 与 `references/config.md`、`references/tools.md`、
  `dv-debug`、`dv-agent/references/asset_map.md`、`dv-shared/references/workspace_layout.md`
  中关于日志后端的表述。

## 0.3.0 — 项目管理视角

### 新增

- **`dv-manager` skill**（第 15 个）：验证项目全流程监控与排期。把项目划成 6 个管理层阶段
  （M1 立项冻结 / M2 验证计划 / M3 环境搭建 / M4 开发 / M5 回归收敛 / M6 签核归档），
  每阶段有输入件、输出件与可核对的门禁判据。
  - 任务分解：`plan/testpoint_matrix.csv` → WBS，按 level/type 建依赖
  - 人日估算：内置默认系数，**强制标注「未经项目校准」**，支持用历史实际人日反算校准
  - 排期与甘特：mermaid gantt + Markdown 表格 + CSV 三形态同源；关键路径与里程碑 slack
  - 进度监测：回归进度、通过率、覆盖率达成与收敛速度、ETA、SPI、红黄绿
  - 自带 `scripts/mgr_tool.py`（仅标准库，五个子命令 + selftest）
- **`.dv-agent/schedule/` 与 `.dv-agent/status/`** 两个工作区目录，已在
  `dv-shared` skill 的 `references/workspace_layout.md` 登记。

### 变更

- `dv-agent` 路由表新增一行；`references/dv_flow_map.md` 补 ⑫ 段。
- skill 总数 14 → 15；流程 skill 11 → 12（`dv-manager` 与 `dv-issue-analysis` 同为横切阶段，
  不计入 `FLOW_STAGES`，因此不参与流程 order 连续性检查）。

### 纪律

- 人日为默认系数时，报表首屏必须原样带免责声明。
- 任何指标缺数据标 `n/a` 并说明缺哪个文件，**不估算缺失数据、不填 0**。
- 只写 `schedule/` 与 `status/`，不修改 `plan/`、`regression/`、`reports/`。

## 0.2.0 — 结构优化

### 新增

- **`dv-shared` skill**：跨 skill 共享约定的单一真源，承载
  `references/workspace_layout.md`（工作区布局）、`references/evidence_rules.md`（证据与结论纪律）、
  `references/tool_actions.md`（逻辑动作速查）、`references/glossary.md`（术语与口径）。
  此前这些约定散落在各 skill，措辞容易漂移。
- **`scripts/audit_repo.py`**：跨 skill 结构审计，把不变量变成机器检查——
  引用可达性、禁止裸跨 skill 路径、路由覆盖、stage/order 唯一、共享真源唯一、
  流程 skill 小节齐全、manifest 一致、schema 一致、脚本可编译。
- **`scripts/gen_manifest.py`** + **`dv-agent.manifest.json`**：机器可读 skill 索引，
  由各 SKILL.md 的 frontmatter 与路由表生成，供审计与外部工具消费。
- **`scripts/gen_schema.py`**：配置 schema 由 `dv_tool.py` 的 `CONFIG_SCHEMA` 生成，
  编辑器提示与运行时校验不会漂移。
- **`config/dv-agent.config.schema.json`**：配置字段、类型与取值的权威定义。
- **`tests/`** + **`scripts/run_tests.py`**：五个工具的单元测试（stdlib unittest）。
- **`docs/architecture.md`**：分层、目录职责、依赖关系、机器可校验的不变量、扩展规则。
- **`docs/skill-authoring.md`**：skill 写作规范与引用规则。
- **`VERSION`** / **`CHANGELOG.md`**：版本与变更记录。

### 修复

- **5 处跨 skill 断链引用**：原先写成 `` `dv-xxx/references/y.md` `` 的裸路径，
  宿主只把当前加载 skill 的基目录交给模型，这些路径必然解析失败。
  统一改为 `` `dv-xxx` skill 的 `references/y.md` ``。
- **共享文件重复定义**：`workspace_layout.md` 同时存在于 `dv-agent` 与 `dv-shared`，收敛为单一真源。
- **配置拼错静默失效**：`dv_tool.py` 增加 schema 校验，未知键、类型错误、非法取值现在显式报错
  （`dv_tool.py validate` 可单独校验），此前会被忽略并回退到默认值。
- **`--config` 位置敏感**：`dv_tool.py --config X resolve` 与 `dv_tool.py resolve --config X`
  现在都可用。
- **Windows 目录联接无法刷新**：重复安装时 `shutil.rmtree` 拒绝删除 junction，改为 `os.rmdir`。

### 变更

- **经验回灌改为两级落点**：项目私有经验默认写 `.dv-agent/knowledge/`，
  只有满足「通用」三判定（跨项目成立 / 无项目私有信息 / 可直接照做）的条目才提升到 skill 的 `references/`。
  此前默认直接写入共享 skill，会造成污染与分叉。
- **审计器区分流程 skill 与基础设施 skill**：流程 skill 强制 8 个固定小节；
  入口、工具链、共享三类基础设施 skill 不套用该模板。
- 打包器在打包前执行 `validate_skills.py` 与 `audit_repo.py`，不通过则中止。

## 0.1.0 — 初始版本

- 12 个 skill（总控入口 + 工具链 + 10 个流程阶段），中文正文 + 英文标识符。
- 工具链层：逻辑动作 → 仿真器（VCS/Xcelium/Questa/iverilog）与波形后端（xwave/xdebug/wave-mcp/verdi）可配置映射；
  项目 Makefile 原生 target 优先于仿真器原生命令。
- 分发：安装器部署到 `.dsh/skills`、`.agents/skills`、`.claude/skills`，含校验、发现、卸载与打包。
