# 工作区布局约定

dv-agent 在 DV 项目根维护 `.dv-agent/`，把「计划、证据、报告」与「代码」分开，避免污染 RTL/TB 目录，也方便跨项目复用模板。

```
.dv-agent/
├── config.json          # 工具链配置（安装器生成；用户可改）
├── plan/                # 各阶段的计划类产出
│   ├── vplan.md             # ①验证计划：功能点、层级、风险、里程碑
│   ├── testpoint_matrix.csv # ①测试点矩阵：id,feature,level,scenario,status,coverage_ref
│   ├── coverage_model.md    # ①覆盖模型初稿：功能点 ↔ coverpoint 映射
│   ├── env_design.md        # ②环境设计：层次、命名、agent 划分
│   ├── scenario_map.csv     # ③测试点 → 场景映射
│   ├── checker_spec.md      # ④检查维度与期望值来源说明
│   └── assertion_list.md    # ⑥断言清单与语义说明
├── regression/          # ⑦回归的运行期产物：按运行日期分目录
│   └── <日期>/
│       ├── runbook.md       # 命令、环境、版本、seed 规则
│       ├── manifest.csv     # 调度清单：本轮 test × seed
│       ├── logs/            # 每个 test×seed 一个日志
│       ├── waves/           # 失败用例的波形
│       ├── coverage/        # 合并覆盖率与文本快照
│       └── results/         # summary.csv / failures.csv / regression.json
├── evidence/            # 取证产物：按主题或用例分子目录
│   ├── <case>/              # ⑧调试证据
│   │   ├── repro.md         # 复现命令（仿真器、test、seed、plusargs）
│   │   ├── log_slice.txt    # 关键日志切片（已用 xloc 压缩时附 map）
│   │   ├── wave.txt         # 波形摘录：查了什么信号、什么时间窗、结论
│   │   └── root_cause.md    # 根因、证据链、修复建议、责任归属
│   ├── coverage/<日期>/     # ⑤覆盖率取证：未覆盖点清单与归因
│   ├── checker/<case>/      # ④检查器取证：误报分析、期望值来源核对
│   └── assertion/<case>/    # ⑥断言取证：触发波形与语义推导
├── knowledge/           # ⑩项目特定经验（不进 skill）
│   └── <主题>.md            # 见 knowledge_capture 的条目格式
├── schedule/            # ⑫项目排期：任务分解、人日估算、甘特
│   ├── tasks.csv            # WBS：task_id,phase,type,level,source_tp,owner,depends_on,unit_count,status
│   ├── effort_model.json    # 人日系数模型（calibrated 标记是否经项目校准）
│   ├── estimate.json        # 人日汇总：总量、buffer、按阶段/层级/类型/负责人分布、逐任务明细
│   ├── schedule.csv         # 排期：task_id,phase,level,type,owner,start,end,days,depends_on,is_critical,coefficient_source
│   └── schedule_gantt.md    # mermaid 甘特 + Markdown 表格降级 + 关键路径 + 里程碑对比
├── status/              # ⑫进度快照：回归/覆盖率/SPI/红黄绿
│   ├── status.json          # 机器可读进度快照（缺数据为 null，不填 0）
│   └── status_<日期>.md     # 面向管理者的进度摘要，数字带出处
├── issues/              # ⑪历史问题单分析：归一化数据、标注语料、时间线、报表
│   ├── config.json          # provider、字段映射、相似度阈值、限额（不含凭据）
│   ├── tickets.jsonl        # 归一化问题单（每行一条，schema 见 dv-issue-analysis skill）
│   ├── labels.jsonl         # 标注：model 初判 + review 人工确认，分字段存储
│   ├── timeline.csv         # 阶段里程碑时间线：phase,start,end,milestone,versions,note
│   ├── signals.json         # 线索命中表（关键词/正则 → 语义线索），可由用户增补
│   ├── cache/<provider>/<日期>.json  # 原始 API 分页快照（可复现、可重放）
│   └── reports/
│       ├── analysis_<日期>.md      # 总览 + 四维分布 + 明细索引 + 限制说明
│       ├── labels_<日期>.csv       # 四维标注明细（含证据列、置信度、状态）
│       ├── phase_<日期>.csv        # 阶段/时间点明细（含相对天数、冲突标记）
│       ├── calibration_<日期>.md   # 标签健康度与整改建议
│       └── latest.json             # 最新一次分析的快照（供插件面板读取）
├── reports/             # ⑨⑩报告类产出
│   ├── regression_<日期>.md    # 回归报告
│   ├── coverage_<日期>.csv     # 覆盖率快照
│   ├── metrics_<日期>.csv      # 报告引用的指标表（每个数字可追溯到这里）
│   ├── closure_<日期>.md       # 收敛报告
│   ├── stability_<日期>.md     # 稳定性评估
│   ├── open_items_<日期>.csv   # 遗留问题清单
│   └── signoff_<日期>.md       # 签核材料
└── log/                 # 可选：dv-agent 自己的执行日志
```

新增产物先落在这里并在本表登记；表里没有的目录说明是 dv-agent 之外的约定，不要自造。

## 命名规则

- 目录与文件名用小写 + 下划线（`testpoint_matrix.csv`），报告加日期前缀便于排序。
- 调试证据目录用**用例名**（`smoke_test/`），不用随机串；同名用例的多次调试用 `smoke_test_2/`。
- 证据文件里必须写明**采集方式与工具**（例如 `xwave value top.u_dut.valid @ 42us`），方便他人复现。

## 配置

`.dv-agent/config.json` 由 `dv-toolchain` 读取，字段定义与取值范围见 `dv-toolchain` skill 的 `references/config.md`；完整 schema 见仓库内 `config/dv-agent.config.schema.json`。最小可用：

```json
{
  "simulator": "vcs",
  "waveform": "xwave",
  "tools": { "log": "builtin", "coverage": "xcov", "design": "xdebug" },
  "project": { "make_targets": { "sim.compile": "compile", "sim.run": "run" } }
}
```

## 写入原则

- **证据先于结论**：先落证据文件，再在对话里给结论。
- **大文件不塞进上下文**：日志/波形摘录写文件，对话里只给路径 + 关键几行。
- **不改用户的既有结构**：`.dv-agent/` 是 dv-agent 自己的目录，不动用户项目的 `tb/`、`sim/` 布局。
- **经验分两层**：通用方法论进 skill 的 `references/`（需评审、进版本）；项目特定经验进 `.dv-agent/knowledge/`，不进共享 skill。
