---
name: dv-manager
description: 验证项目全流程监控与排期：监测回归进度、覆盖率进度与覆盖情况，从测试点分解任务、估算人日、排甘特图，并与里程碑对比判断项目健康度（红黄绿）。触发场景：用户问「回归跑到哪了」「覆盖率涨到多少了、什么时候能收敛」「这周该干什么」「出个排期/甘特图」「这个项目要多少人日」「按测试点估个工作量」「项目进度健康吗」「能不能按时签核」；或需要从项目开始到结束做持续监控。
whenToUse: 需要**跨阶段的项目级视角**——进度、工作量、排期、健康度——而不是某个技术环节怎么做时使用。技术环节本身交给对应的流程 skill。
metadata:
  stage: management
  order: 13
  upstream: dv-spec-plan
  downstream: dv-report
---

# dv-manager：验证项目全流程监控与排期

其余 skill 各管一个技术环节，本 skill 管**整个项目**：现在健康吗、还剩多少活、什么时候能结束。

它只读既有产物、做统计与排期。**不替代任何流程 skill 做技术判断**——覆盖率怎么算、根因是什么、能不能签核，都由对应 skill 决定，这里只汇总与投影。

## 目标

- 把项目全流程划成 6 个管理层阶段（M1~M6），每阶段的输入件、输出件、门禁判据可核对。
- 把测试点矩阵拆成可排期的 WBS 任务，给出人日估算与甘特排期，并**强制标注系数来源**。
- 持续监测回归进度、覆盖率进度、覆盖情况与计划偏差，输出红黄绿健康度。
- 任何数字都能指到源文件行；数据不足就标 `n/a`，**不估算缺失数据**。

## 适用边界

不要用它的情况：

- 判「覆盖率这个缺口是激励不足还是模型缺失」→ `dv-coverage`；本 skill 只统计五类归因各多少条，不重新归因。
- 判「能不能签核」→ `dv-closure`；本 skill 只把三条腿的现状投影成进度，不拍板。
- 定位某条失败用例的根因 → `dv-debug`；本 skill 只用 `failures.csv` 的分类计数。
- 写回归报告 / 周报正文 → `dv-report`；本 skill 的产物是排期与进度快照，报告引用它们。
- 从规格拆功能点与测试点 → `dv-spec-plan`；**没有测试点矩阵就没有任务分解的输入**。
- 不做：不做技术判断；不改 `plan/`、`regression/`、`reports/` 下任何文件；不给未经确认的人日承诺。

## 前置条件

| 输入 | 路径 | 缺失时 |
|---|---|---|
| 测试点矩阵 | `.dv-agent/plan/testpoint_matrix.csv` | **拒绝任务分解**，提示先去 `dv-spec-plan` |
| 里程碑时间线 | `.dv-agent/issues/timeline.csv` | 排期照做，但不算 slack、不判阶段延期 |
| 回归结果 | `.dv-agent/regression/<日期>/results/summary.csv`、`manifest.csv` | 回归进度标 `n/a` |
| 覆盖率快照 | `.dv-agent/reports/coverage_<日期>.csv` | 覆盖率指标标 `n/a` |
| 系数模型 | `.dv-agent/schedule/effort_model.json` | 用内置默认系数，**首屏标待确认** |

需要的工具：本 skill 自带 `scripts/mgr_tool.py`（仅标准库，五个子命令）；覆盖率与回归数据的具体指标口径由 `dv-coverage` 与 `dv-sim-regression` 定义，本工具只汇总不重算。

## 工作流程

1. **定项目阶段与基线**
   - 做：按 `references/phase_io_matrix.md` 确认当前处于 M1~M6 哪个阶段；读里程碑时间线记下各阶段目标日。
   - 判据：能说出「当前阶段代号 + 该阶段门禁判据 + 最近的里程碑与目标日」。

2. **分解任务**
   - 做：`mgr_tool.py tasks` 读测试点矩阵，按 `references/task_breakdown.md` 的规则拆成 WBS（类型、层级、依赖）。
   - 判据：每个非 `deprecated` 测试点都有对应任务；`tasks.csv` 的 `depends_on` 无悬空引用；`status=deprecated` 的已跳过。

3. **估算人日**
   - 做：`mgr_tool.py estimate`。没有项目校准系数时用内置默认，**必须把免责声明原样带到报表里**。
   - 判据：所有任务都有系数（无 `MISSING`）；总量 = 各分项之和；报表首屏有免责声明。

4. **排期与甘特**
   - 做：`mgr_tool.py schedule` 产出 mermaid 甘特 + Markdown 表格 + `schedule.csv` 三形态；有里程碑时算 slack。
   - 判据：三种形态数据同源（同一份任务行生成）；关键路径已标出；负 slack 的项已单列。

5. **监测进度**
   - 做：`mgr_tool.py status` 收集回归进度、通过率、覆盖率、任务完成度、SPI，输出红黄绿。
   - 判据：每个指标都有数据源路径；缺数据的标 `n/a` 并说明缺哪个文件；红黄绿有明确触发原因。

6. **给管理结论**
   - 做：把进度、偏差、关键路径风险整理成「当前状态 → 差多少 → 下一步动作 → 谁负责」四段；阶段门禁不满足时明确指出卡在哪条判据。
   - 判据：结论里每个数字带出处；建议动作是动词开头且落到人。

## Done 判据

- [ ] 当前阶段（M1~M6）已确定，并列出该阶段门禁判据的逐条满足情况。
- [ ] `schedule/tasks.csv` 已生成，非 `deprecated` 测试点全部有任务，依赖无悬空。
- [ ] `schedule/estimate.json` 已生成，无 `MISSING` 系数；总量与分项之和一致。
- [ ] 人日为默认系数时，报表首屏有免责声明原文。
- [ ] `schedule/schedule_gantt.md` 含 mermaid 块 + 表格，`schedule.csv` 与它们数据一致。
- [ ] 关键路径已列出；与里程碑对比的 slack 已算（或无时间线时明确说明为何不算）。
- [ ] `status` 的每个指标都有数据源路径，缺数据的标 `n/a` 而非填 0 或猜。
- [ ] 红黄绿判定给出触发原因，不是只给一个颜色。

## 输出格式

只写这两个目录，**不动** `plan/`、`regression/`、`reports/`（目录约定见 `dv-shared` skill 的 `references/workspace_layout.md`）：

| 文件 | 内容 |
|---|---|
| `schedule/tasks.csv` | WBS：`task_id,phase,type,level,source_tp,owner,depends_on,unit_count,status` |
| `schedule/effort_model.json` | 系数模型（首次运行可落一份默认值供用户改） |
| `schedule/estimate.json` | 人日汇总：总量、buffer、按阶段/层级/类型/负责人分布、逐任务明细 |
| `schedule/schedule.csv` | `task_id,phase,level,type,owner,start,end,days,depends_on,is_critical,coefficient_source` |
| `schedule/schedule_gantt.md` | mermaid 甘特 + Markdown 表格降级 + 关键路径 + 里程碑对比 |
| `status/status.json` | 进度快照：回归/覆盖率/任务/SPI/红黄绿 |
| `status/status_<日期>.md` | 面向管理者的进度摘要（数字带出处） |

对话里给：当前阶段 + 红黄绿 + 三个关键数字（回归进度、覆盖率达成、SPI）+ 关键路径风险 + 下一步动作；细节指文件。

## 常见陷阱

- 现象：报表里一个人日数字都没有出处 → 根因：把估算当事实写 → 正确做法：人日必须带 `coefficient_source`，默认系数必须带免责声明。
- 现象：承诺了交付日期却延期 → 根因：把人日当自然日排、忽略关键路径与并行上限 → 正确做法：按工作日排、按 FTE 并行、先看关键路径浮动。
- 现象：`tasks.csv` 里有任务依赖一个不存在的 id → 根因：手工改动或矩阵中途改 id → 正确做法：重跑 `tasks` 生成，不手改；矩阵 id 分配后不复用。
- 现象：覆盖率进度显示 0% 但其实在涨 → 根因：找不到 `coverage_<日期>.csv` 就填了 0 → 正确做法：缺数据标 `n/a` 并说明缺哪个文件。
- 现象：SPI 长期为 1 但从没完成 → 根因：`tasks.csv` 的 status 没人更新 → 正确做法：进度以测试点矩阵 status 为准，定期回填。
- 现象：甘特图与 CSV 两份数据对不上 → 根因：两处分别手填 → 正确做法：三形态必须同源生成，改数据只改一处再重新生成。
- 现象：把「不可达」「激励不足」的覆盖缺口算成延期 → 根因：只看覆盖率数值不看归因 → 正确做法：先按 `dv-coverage` 的五类归因区分，真实 bug 才计入风险。

## 参考

- `references/phase_io_matrix.md`：6 个阶段的输入件/输出件/门禁判据/常见卡点，含阶段×产物总览表。定阶段与做交接时读。
- `references/task_breakdown.md`：测试点 → WBS 的分解规则、任务类型判定、依赖规则、字段定义。分解任务前读。
- `references/effort_model.md`：人日模型结构、系数含义与理由、计算公式、校准方法、已知局限。估算前读。
- `references/schedule_and_gantt.md`：排期算法、日历模型、mermaid 甘特模板、关键路径、里程碑 slack。排期前读。
- `references/progress_monitoring.md`：各进度指标定义与公式、ETA、SPI、红黄绿阈值、阶段巡检清单。监测进度前读。
