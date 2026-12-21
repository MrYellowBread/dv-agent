# 管理层 6 阶段：输入 / 输出 / 门禁

`dv-manager` 只读既有产物做统计与排期，不替代流程 skill 做技术判断，不改 `plan/`、`regression/`、`reports/`。路径相对 `.dv-agent/`，见 `dv-shared` skill 的 `references/workspace_layout.md`。

**阶段 ≠ skill**：M1~M6 是管理层的时间分段（到哪一步、剩多少活），流程 skill 是技术环节。二者**多对多**——M4 横跨三 skill，`dv-spec-plan` 跨 M1 尾与 M2，`dv-closure` 跨 M5/M6。

| 代号 | 阶段 | 映射 skill |
|---|---|---|
| M1 | 立项与冻结 | `dv-spec-plan` 尾部 |
| M2 | 验证计划 | `dv-spec-plan` |
| M3 | 环境搭建 | `dv-tb-env` |
| M4 | 开发：激励+检查+断言 | `dv-stimulus`/`dv-checker`/`dv-assertion` |
| M5 | 回归与收敛 | `dv-sim-regression`/`dv-coverage`/`dv-debug`/`dv-closure` |
| M6 | 签核归档 | `dv-closure`/`dv-report` |

## M1 立项与冻结

| 输入件 | 关键字段 | 缺失时怎么办 |
|---|---|---|
| `config.json` | `simulator`/`make_targets` | 停，先跑 `dv-toolchain` |
| `plan/vplan.md` | 范围段、`FP-<block>-<NNN>`、里程碑 | 标 `blocked`，只排 M2 |

| 输出件 | 格式 | 谁消费 |
|---|---|---|
| `plan/vplan.md` | md | M2/M3 |
| `schedule/tasks.csv` | csv | `references/effort_model.md` |

门禁：`config.json` 有 `sim.compile` 与 `sim.run`；vplan 首段含「本次验证 X 的 Y，不含 Z」；功能点 id 唯一。

- 缺 `config.json`→工期不可比→先建
- 里程碑只在口头→算不出结束日→落 `issues/timeline.csv`
- RTL 未交付→M3 起不来→标 `blocked`+owner

## M2 验证计划

| 输入件 | 关键字段 | 缺失时怎么办 |
|---|---|---|
| `plan/testpoint_matrix.csv` | `id`/`level`/`stimulus`/`status`/`coverage_ref` | 停，不能拆 WBS |
| `plan/coverage_model.md` | coverpoint/cross/illegal bin | 降级，不排 |

| 输出件 | 格式 | 谁消费 |
|---|---|---|
| `plan/testpoint_matrix.csv` | csv，9 字段 | M4/M5 |
| `plan/coverage_model.md` | md | M4 |
| `schedule/tasks.csv` | csv | `references/task_breakdown.md` |

门禁：`level` 为 ST/IT/BT/UT 之一；`coverage_ref` 非空（`NA` 须有理由）；`deprecated` 行的取代 id 存在

- `passing` 无 `evidence_ref`→进度虚高→退 `planned`
- `coverage_ref` 与模型名不一致→覆盖率缺项→核对后再拆
- 矩阵未分级→WBS 拆不动→按 `level` 分

## M3 环境搭建

| 输入件 | 关键字段 | 缺失时怎么办 |
|---|---|---|
| `plan/env_design.md` | agent 划分、接口需求 | 降级，按接口名生成 |
| `config.json` | `project.make_targets` | 停，编译命令不确定 |

| 输出件 | 格式 | 谁消费 |
|---|---|---|
| `tb/`+`filelist.f`+`Makefile` | SV/文本 | M4/M5 |
| `plan/env_design.md` | md | M4 |

门禁：`sim.compile` 返回 0 且有可执行产物；`sim.run` 跑 `smoke_test` 退出码 0 且日志有 UVM 结束段；topology 无悬空 port。

- 冒烟零事务→通路未通→先修 item 类型
- 接口反复变→`env_build` 返工→记 `unit_count` 增量
- filelist 顺序错→天天编译失败→package 最前

## M4 开发：激励+检查+断言

| 输入件 | 关键字段 | 缺失时怎么办 |
|---|---|---|
| `plan/testpoint_matrix.csv` | `id`/`level`/`stimulus`/`expected` | 缺 `stimulus` 只排 `checker_dev` |
| `plan/checker_spec.md` | 检查维度、期望值来源 | 降级标 `blocked` |
| `plan/assertion_list.md` | 断言 id 与语义 | 不阻断，不排任务 |

| 输出件 | 格式 | 谁消费 |
|---|---|---|
| `plan/scenario_map.csv` | csv | M5 |
| `plan/checker_spec.md` | md | M5 |
| `plan/assertion_list.md` | md | M5 |
| `status/status.json` | json | `dv-manager` |

门禁：每 `planned` 测试点在 `scenario_map.csv` 至少一行且 `tp_id` 可回查；三件齐备。

- 只做激励不做检查器→M5 跑通也判不对→不可跳过 `checker_dev`
- `distinguish_by` 只差 seed→场景重复→去重后重算 `unit_count`
- 断言晚于 RTL 定型→改不动→前移 M3

## M5 回归与收敛

| 输入件 | 关键字段 | 缺失时怎么办 |
|---|---|---|
| `regression/<日期>/manifest.csv` | `test`/`seed`/`timeout_s`/`group` | 降级，不计稳定性 |
| `regression/<日期>/results/summary.csv` | `status`（PASS/FAIL/ERROR/TIMEOUT/SKIPPED）、`log_path` | 停，算不出率 |
| `regression/<日期>/results/failures.csv` | `category`（env/case/bug/flaky）、`signature` | 降级，`owner` 空不算归因 |
| `reports/coverage_<日期>.csv` | 覆盖点/命中/百分比 | 判数据不足 |

| 输出件 | 格式 | 谁消费 |
|---|---|---|
| `reports/closure_<日期>.md` | md | M6 |
| `reports/open_items_<日期>.csv` | csv | M6 |
| `status/status_<日期>.md` | md | 管理层 |

门禁：连续 N 轮 `regression.json` 的 `failed` 增量=0 或新增失败全有 `owner`；`bug` 条有单号。

- 一轮就报稳定→N 轮判据不成立→补轮
- 分类全是「其它」→稳定性失真→用 `signature` 锚定
- 重跑覆盖首轮→难判复现→独立落盘

## M6 签核归档

| 输入件 | 关键字段 | 缺失时怎么办 |
|---|---|---|
| `reports/closure_<日期>.md` | 结论（通过/有条件通过/不通过） | 停，不排 M6 |
| `reports/open_items_<日期>.csv` | `owner`/理由/风险/期限 | 退回补齐四要素 |
| `knowledge/<主题>.md` | 经验条目 | 不阻断，标不完整 |

| 输出件 | 格式 | 谁消费 |
|---|---|---|
| `reports/signoff_<日期>.md` | md | 项目经理 |
| `reports/metrics_<日期>.csv` | csv | 复核者 |
| `schedule/estimate.json` | json | 下项目基线 |

门禁：`open_items` 每行四要素非空；结论为三选一；`metrics_<日期>.csv` 数字都有证据路径。

- 遗留项写「待后续优化」→没法交接→退补 owner 期限
- 签核材料与收敛结论不一致→只引用 `closure_<日期>.md`
- 经验停在会话里→归档不全→落 `knowledge/`

## 阶段 × 产物总览

| 产物 | 产生于 | 消费于 |
|---|---|---|
| `config.json` | M1 | M2~M5 |
| `plan/vplan.md` | M1 | M2/M3 |
| `plan/testpoint_matrix.csv` | M2 | M1/M4/M5 |
| `plan/coverage_model.md` | M2 | M4/M5 |
| `plan/env_design.md` | M3 | M4 |
| `tb/` | M3 | M4/M5 |
| `scenario_map`/`checker_spec`/`assertion_list` | M4 | M5 |
| `regression/` `evidence/` `reports/` | M5 | M6 |
| `schedule/` `status/` | M1~M6 | 管理层 |
