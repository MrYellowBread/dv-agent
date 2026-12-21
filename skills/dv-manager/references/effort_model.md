# 人日估算模型

## 1. 纪律先行

- 本文件的**每一个系数都是示例默认值**，没有一个来自真实项目数据。`calibrated` 为 `false` 时必须带第 6 节免责声明。
- 估算只回答「多少人日」，不回答「自然日」；换算见 `references/schedule_and_gantt.md`。
- 落盘 `.dv-agent/schedule/effort_model.json`（见 `dv-shared` skill 的 `references/workspace_layout.md`）。

## 2. effort_model.json 结构

```json
{
  "version": 1,
  "calibrated": false,
  "source": "内置默认系数，未经项目校准",
  "unit_days": { "UT": 0.5, "BT": 1.0, "IT": 2.0, "ST": 3.0 },
  "task_type_multiplier": {
    "env_build": 1.0, "stimulus_dev": 1.0, "checker_dev": 1.2,
    "coverage_model": 1.0, "debug": 1.5, "regression_only": 0.3, "report": 0.5
  },
  "risk_buffer_pct": 20,
  "staffing": { "default_fte": 1 }
}
```

| 字段 | 含义 |
|---|---|
| `version` | 模型版本；系数改动 +1，便于回溯 |
| `calibrated` | 是否已用历史实际人日校准，见第 5 节 |
| `source` | 系数出处一句话；未校准时**禁止**写项目名或「经验值」 |
| `unit_days` | 每层级一个「单元」的基准人日，见 3.1 |
| `task_type_multiplier` | 任务类型相对基准的难度倍率，见 3.2 |
| `risk_buffer_pct` | 缓冲百分比，加在合计上，见 3.3 |
| `staffing.default_fte` | 默认投入人力（全职当量） |

## 3. 系数含义与取值理由

### 3.1 unit_days（按验证层级）

层级口径取自 `dv-shared` skill 的 `references/glossary.md`。以 **BT = 1.0 人日为锚点**，其余按构造与定位成本放大。

| level | 示例默认值 | 取值理由 |
|---|---|---|
| `UT` | 0.5 | 无握手、无多 agent 协同，单条用例构造最短 |
| `BT` | 1.0 | **锚点**：单模块功能、边界、错误注入 |
| `IT` | 2.0 | 需多 agent 同步与时序对齐，定位成本翻倍 |
| `ST` | 3.0 | 场景长、仿真慢、依赖多模块先就绪 |

### 3.2 task_type_multiplier（按任务类型）

**键集合必须与 `references/task_breakdown.md` 的任务类型枚举逐字符一致**：`env_build` / `stimulus_dev` / `checker_dev` / `coverage_model` / `debug` / `regression_only` / `report`。少键、多键或改名一律按第 8 节报错，**不许临时补默认值**。

| type | 示例默认值 | 取值理由 |
|---|---|---|
| `env_build` | 1.0 | 一次性投入，可被后续任务摊薄 |
| `stimulus_dev` | 1.0 | **锚点**：一次成型、返工少 |
| `checker_dev` | 1.2 | 期望值须独立于 RTL，设计成本高于激励 |
| `coverage_model` | 1.0 | 与激励同量级，但迭代次数多 |
| `debug` | 1.5 | 不可预知性最高，含取证与假设验证往返 |
| `regression_only` | 0.3 | 机时为主、人力为辅 |
| `report` | 0.5 | 数据已有，主要是整理与写作 |

### 3.3 risk_buffer_pct、staffing 与 red_amber_green

- `risk_buffer_pct: 20` 加在**合计**上，不逐任务加（逐任务加会重复计风险）。
- `staffing.default_fte: 1` 是 1 人满投入；实际并行按 `references/schedule_and_gantt.md` 的 FTE 规则分配。
- 同文件可带 `red_amber_green`（`green_spi` / `amber_spi` / `amber_slack_days`），口径见 `references/progress_monitoring.md`；它不影响人日。

## 4. 计算公式

```
单任务人日   = unit_days[level] × task_type_multiplier[type] × unit_count
合计人日     = Σ 单任务人日
含缓冲人日   = 合计人日 × (1 + risk_buffer_pct / 100)
```

`unit_count` 由 `references/task_breakdown.md` 给出（测试点/用例/场景条数），不由估算器猜。

### 算例（示例）

| 任务 | level | type | unit_count | 计算 | 人日 |
|---|---|---|---|---|---|
| A | `UT` | `stimulus_dev` | 12 | 0.5 × 1.0 × 12 | 6.0 |
| B | `BT` | `checker_dev` | 8 | 1.0 × 1.2 × 8 | 9.6 |
| C | `IT` | `debug` | 3 | 2.0 × 1.5 × 3 | 9.0 |
| D | `ST` | `report` | 1 | 3.0 × 0.5 × 1 | 1.5 |

合计 26.1 人日 → 含 20% 缓冲 = **31.32 人日**（示例）。

## 5. 校准方法（用历史实际人日反算）

1. **收集样本**：从 `.dv-agent/reports/metrics_<日期>.csv` 与完工任务记录里取每条任务的 `level`、`type`、估算人日与**实际人日**。实际人日必须来自工时记录或实际起止日期，不许凭感觉倒填。
2. **分组反算**：在同一 `level × type` 组合内 `k = Σ实际人日 / Σ默认估算人日`；把 `unit_days[level] × task_type_multiplier[type]` 乘 `k` 写回。
3. **最少样本数**（不满足不许校准）：

   | 范围 | 最少样本 | 附加要求 |
   |---|---|---|
   | 单个 `level × type` 组合 | ≥ 5 条已完工任务 | 不含返工重做的重复计数 |
   | 全表校准 | ≥ 20 条已完工任务 | 覆盖 ≥ 3 个 level、≥ 2 个项目阶段 |

4. **异常判据**（按偏离幅度 `|k − 1|`）：

   | 偏离幅度 | 判定 | 动作 |
   |---|---|---|
   | ≤ 0.15 | 与默认一致 | 不校准，保留默认值 |
   | 0.15 ~ 0.30 | 可接受偏差 | 可校准，`source` 写明样本数与日期区间 |
   | > 0.30 | **异常** | 不校准；先查样本是否混入返工/等待时间、是否归错 `type`、是否缺 `unit_count` |

5. **写回与撤标记**：置 `calibrated: true` 并补 `calibrated_at`、`calibration_samples`（形如 `{"level":"BT","type":"stimulus_dev","n":5,"k":1.12}`）。**撤「待确认」标记的条件是该任务所属 `level × type` 组合被校准过，不是全局 `calibrated: true`**——只校准了 `BT × stimulus_dev` 时，`IT × debug` 仍标待确认。

### 5.1 与 `scripts/mgr_tool.py` 当前实现的差距

`estimate --calibrate` 的分组粒度是 `level × type`，比例回写到该 type 的 `task_type_multiplier`；单组样本 < 5 条时退化到同 level 聚合并注明，全表 < 20 条直接拒绝校准并保持原系数。校准后置 `calibrated: true`，`source` 写入样本数。**撤某类任务的待确认标记仍要求其组合样本 ≥ 5 条**，全局 `calibrated: true` 不等于每类都已被可靠校准。样本且偏离 ≤ 0.30。

## 6. 免责声明（未校准时原文照抄，供代码打印）

> 以下人日为内置默认系数估算，未经本项目校准，须由负责人确认后才可用于承诺。

渠道：`schedule_gantt.md` 页首、`schedule.csv` 的 `coefficient_source` 列、报表正文。三处须逐字一致，不许改写或缩短。

## 7. 已知局限

1. **不含非产出时间**：会议、评审、培训、休假、等待机时未计入，实际可用人日通常低于名义值。
2. **不含跨团队依赖阻塞**：等 RTL、等 spec、等 license 的时间只能在 slack 里体现（见 `references/schedule_and_gantt.md`）。
3. **不区分新人与熟手**：同一系数对 3 年经验与 3 个月经验一视同仁，偏差可达数倍。
4. **不含 RTL 反复改动引起的返工**：TB 与期望值重做只能进 `risk_buffer_pct`，`debug` 倍率吸收不了。
5. **不可用于对外承诺**：未校准时只是量级参考。

## 8. 拒绝估算的情形（一律报错，不猜）

| 情形 | 处理 |
|---|---|
| 缺 `.dv-agent/plan/testpoint_matrix.csv`，或 `unit_count` 无来源 | 报错 `E_NO_TESTPOINTS`，提示先用 `dv-spec-plan` 的测试点矩阵 |
| `type` 不在 `task_type_multiplier` 键集合内 | 报错 `E_UNKNOWN_TYPE`，打印该值与合法枚举，不回退 1.0 |
| `level` 为空或不在 `{ST,IT,BT,UT}` | 报错 `E_NO_LEVEL`，按 `dv-shared` skill 的 `references/glossary.md` 补层级 |
| `unit_count` 为 0 或负数 | 报错 `E_BAD_UNIT_COUNT`，不按 1 兜底 |
| 模型缺 `unit_days` / `task_type_multiplier` 任一键 | 报错 `E_INCOMPLETE_MODEL`，打印缺失键清单 |

报错时输出任务 `task_id`、缺失字段、修法一句话；**任何「先按 1 算」的兜底都算数据造假**。现况：`mgr_tool.py` 对缺系数只打 `coefficient_source: MISSING` 并置 `ok:false`、不中断整批——见 `MISSING` 即视为该批不可用，不许只挑有值的几条出总量。
