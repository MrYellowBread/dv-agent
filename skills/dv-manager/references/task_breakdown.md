# 测试点矩阵 → 可排期 WBS

落盘：`.dv-agent/schedule/tasks.csv`。`.dv-agent/plan/` 属 `dv-spec-plan`，`dv-manager` 只写 `schedule/` 与 `status/`。

本文只产出**任务与依赖**，不算人日——人日由 `references/effort_model.md` 按 `unit_count` × 系数算出，本文件刻意不出现 days 列。

列顺序固定（与 `scripts/mgr_tool.py` 的 `TASKS_COLUMNS` 一致）：

```
task_id,phase,type,level,source_tp,owner,depends_on,unit_count,status
```

## 任务类型枚举

7 个，逐字符等价于 `mgr_tool.py` 的 `TASK_TYPES` 与 `effort_model.md` 的 `task_type_multiplier` 键，可直接当 join 键。

| type | 判定条件 |
|---|---|
| `env_build` | 来源是环境本身（agent 骨架、filelist、Makefile、冒烟通路），不来自单个测试点 |
| `stimulus_dev` | 需要造激励：sequence、约束随机、边界/错误/复位场景 |
| `checker_dev` | 需要写比对逻辑或参考模型，且期望值来源合法 |
| `coverage_model` | 需要建 covergroup/coverpoint/cross 或补 bin 划分 |
| `debug` | 已有失败需定位根因，输入是 `failures.csv` 与波形 |
| `regression_only` | 只跑不造：调度、seed、结果收集、覆盖率合并 |
| `report` | 收敛材料、签核材料、周期报告 |

## 分解规则：规划意图 vs 当前实现

**规划意图**（长期目标，按测试点属性细分）：一行 = 一个测试点 → 依 `level` 与 `stimulus` 与 `coverage_ref` 决定拆几类任务：

| 线索 | 意图 |
|---|---|
| `level` ∈ UT/BT/IT/ST | 决定 `unit_count` 基准与人力档位，不改变任务类型 |
| `stimulus` = 寄存器配置/地址-数据组合/时序插入/复位插入 | 各出 1 个 `stimulus_dev` |
| `stimulus` = 错误注入 | 出 `stimulus_dev` + 可能追加 `debug` |
| `coverage_ref` ≠ `NA` | 该测试点承担覆盖义务，可追加 `coverage_model` |
| 有 `expected` 需比对 | 追加 `checker_dev` |

**当前实现的简化（如实说明，勿当已实现）**：`derive_tasks` 把所有非 `deprecated` 测试点一律归为 `stimulus_dev`，`task_type_for` 只有 `stimulus_dev` 一个出口；`phase` 一律 `M4`；`unit_count` 一律 1；`status` 除 `deprecated` 外原样透传。`env_build` 与 `coverage_model` 不由测试点派生，而由 `--with-infra` 单独生成（`--no-infra` 关闭），`source_tp` 记 `INFRA`、`level` 记 `BT`，`phase` 分别为 `M3` 与 `M2`。上表其余规则属待实现意图，写进度结论时不得据此声称任务已细分。

## 字段定义

| 字段 | 定义与填写规则 |
|---|---|
| `task_id` | `<前缀><三位序号>`，不复用不重排。前缀：`T-<LEVEL>-`（如 `T-BT-001`）、`T-ENV-`、`T-CVG-`；序号按生成顺序从 001 起 |
| `phase` | `M1`~`M6`，取值见 `references/phase_io_matrix.md`。当前实现：测试点任务全为 `M4`，infra 为 `M3`/`M2` |
| `type` | 上表 7 个之一 |
| `level` | `UT`/`BT`/`IT`/`ST`，取自矩阵 `level`；不合法时告警并按 `BT` 落 |
| `source_tp` | 回查矩阵 `id` 的唯一线索；infra 任务填 `INFRA` |
| `owner` | 默认取 `--owner`，为空则留空待指派；空 `owner` 的 `bug` 类不可计入已归因 |
| `depends_on` | 逗号或 `\|` 分隔的 `task_id` 列表，无依赖留空 |
| `unit_count` | 工作量单位数（当前恒 1），是 `effort_model` 的乘数输入，勿手改小数 |
| `status` | 见下节 |

## 依赖规则

以 `mgr_tool.py` 的 `DEPENDS_BY_TYPE` 为准，子依赖父：

| type | 依赖 |
|---|---|
| `env_build` | 无 |
| `stimulus_dev` | `env_build` |
| `checker_dev` | `env_build` |
| `coverage_model` | `env_build` |
| `regression_only` | `stimulus_dev`, `checker_dev` |
| `debug` | `regression_only` |
| `report` | `debug`, `regression_only` |

落地方式：每个依赖只连向该类型的**第一个**任务（`by_type[want][0]`），避免扇出爆炸；类型不存在则跳过该依赖。因此 `depends_on` 表达的是「必须等这类活起来」，不是逐条硬绑定。

## status 取值

与矩阵 `status` 对应，字典同源：

| 值 | 含义 | 任务侧 |
|---|---|---|
| `planned` | 未开工 | 新建任务的默认值 |
| `implemented` | 已有实现 | 透传 |
| `passing` | 回归通过 | 透传，需 `evidence_ref` 支撑 |
| `failing` | 回归失败 | 透传，须有 issue 单号 |
| `blocked` | 外部依赖未解 | 透传，须有阻塞原因与 owner |
| `deprecated` | 已合并/删除 | **不生成任务** |

禁止把「理论上对」写成 `passing`。

## 不生成任务的情况

- `status=deprecated`：跳过并记入 `skipped`，原因 `status=deprecated`。
- 矩阵缺 `id`：跳过该行并告警「第 N 行缺 id」。
- `level` 缺失或非法：**不跳过**，告警后按 `BT` 处理（层级只影响人日，不影响任务存在性）。
- `coverage_ref=NA`：仍生成 `stimulus_dev`（覆盖义务缺失不等于不造激励）；仅当实现细分后才影响 `coverage_model`。
- 矩阵为空或缺 `id` 列：整体拒绝产出，退出非零——不允许产出空 `tasks.csv` 冒充完成。

## 常见错误

| 错误做法 | 后果 | 正确做法 |
|---|---|---|
| 把 `deprecated` 也生成任务 | 工时虚高、排期永远算不完 | 按 `SKIP_STATUS` 跳过，理由写进 `skipped` |
| `phase` 取 `issues/timeline.csv` 的 `phase` 列 | 该列是事后里程碑阶段，与 M1~M6 两义混用 | `phase` 固定 `M1`~`M6` |
| 在 `tasks.csv` 里加 `days` 列 | 人日出现两个真源，改系数不联动 | 只留 `unit_count`，人日由 `references/effort_model.md` 算 |
| 依赖连到同类每一个任务 | 扇出爆炸，关键路径失真 | 按 `DEPENDS_BY_TYPE` 连首个同类任务 |
| 缺 `level` 就丢行 | 任务凭空消失，进度偏乐观 | 告警并按 `BT` 落，保留可追溯 |
| `owner` 留空还标 `passing` | 无人负责的绿灯 | 空 `owner` 不计入已归因 |
| 手改 `task_id` 序号 | 重算依赖与甘特时对不上 | 由工具生成，重跑用 `--matrix` 覆盖 |

示例行（示例数据，非真实项目）：

```csv
task_id,phase,type,level,source_tp,owner,depends_on,unit_count,status
T-ENV-001,M3,env_build,BT,INFRA,<owner>,,1,planned
T-CVG-001,M2,coverage_model,BT,INFRA,<owner>,,1,planned
T-BT-001,M4,stimulus_dev,BT,<block>_BT_001,<owner>,T-ENV-001,1,planned
```
