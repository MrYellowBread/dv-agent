# 进度监测与偏差判定

## 0. 核心纪律

1. **任何数字必须能指到源文件字段**，不许写「见回归结果」。
2. **数据不足标 `n/a`**：输出 `null` + `missing_data` 写明缺哪个路径；**不填 0、不用上一轮、不外推**。
3. 阈值全是**示例默认值，可配置**（`effort_model.json` 的 `red_amber_green`）。
4. 快照落 `.dv-agent/status/status.json`（机器读）与 `status/status_<日期>.md`（人读），同源。

## 1. 指标定义

### 1.1 回归进度

- 定义：已执行 test×seed 组合占计划总数的比例。
- 公式：`进度% = 已执行条数 / 计划条数 × 100`
- 数据源：已执行 = `.dv-agent/regression/<日期>/results/summary.csv` 行数；计划 = 同轮 `manifest.csv` 行数（一行 = 一个 test×seed）。
- 数据不足：任一缺失 → `n/a` 并注明缺哪个；`manifest.csv` 为 0 行 → `n/a`（分母 0 不是 0%）。
- 注意：`regression/<日期>/rerun/` 是重跑隔离产物，**不计入首轮分子**；取最近轮次按目录名倒序（`-r2` 比同日 `-r1` 新）。

### 1.2 通过率

- 定义：已执行里 `status == PASS` 的占比。
- 公式：`通过率% = PASS 条数 / 已执行条数 × 100`
- 数据源：`results/summary.csv` 的 `status`，取值 `PASS`/`FAIL`/`ERROR`/`TIMEOUT`/`SKIPPED`。
- 数据不足：`summary.csv` 不存在或 0 行 → `n/a`。
- 口径：`ERROR`（仿真自身异常退出）不算功能失败，但**不从分母剔除**；要剔除须单列条数。

### 1.3 失败分类分布

- 定义：失败按 `env`/`case`/`bug`/`flaky` 四类计数（口径见 `dv-shared` skill 的 `references/glossary.md`）。
- 公式：`各类 = count(category == 该类)`
- 数据源：`results/failures.csv` 的 `category`；机器可读副本见 `results/regression.json` 的 `by_category`。
- 数据不足：`failures.csv` 缺失 → `n/a`；`category` 为空的行进「未归因」单列，**不许并进四类**。
- 现况：`mgr_tool.py status` 读 `results/failures.csv` 的 `category` 列输出 `by_category`；该文件缺失时 `by_category` 为 `null` 并附 `category_note` 说明，**不按 `summary.csv` 的 status 猜分类**。

### 1.4 覆盖率达成度

- 定义：当前功能覆盖率相对项目门槛的达成情况。
- 公式：`达成度% = 当前% / 门槛% × 100`，同时报绝对差 `门槛% − 当前%`。
- 数据源：`.dv-agent/reports/coverage_<日期>.csv`（取最新），百分比列与 ignore 数列；门槛来自项目约定，**不得自定**（与 `dv-closure` 同源）。
- 数据不足：无 `coverage_*.csv` → `n/a` 并注明；门槛未确认 → 达成度 `n/a`，只报绝对值。

### 1.5 覆盖率收敛速度

- 定义：功能覆盖率的时间增长率。
- 公式：取最近 N 份快照 `(日期_i, cov_i)`，对 `cov` 关于「距最新轮天数」最小二乘，斜率即 `Δ%/天`；N 建议 3~5（示例默认值）。
- 数据源：`reports/coverage_<日期>.csv` 时间序列（文件名日期即时间轴），配合 `regression/<日期>/results/regression.json` 的 `coverage.functional` / `coverage.delta`。
- 数据不足：**快照少于 3 份不给速度**，标 `n/a` 并写「仅 <k> 份」；两份之间跨过覆盖模型改动（新增 coverpoint、改 bin 边界）时也不给，标「分母变更，速度不可比」。

### 1.6 ETA

- 定义：按当前速度达到门槛所需天数。
- 公式：`ETA 天 = (门槛% − 当前%) / 速度`，再按日历模型折算到日期。
- 数据源：1.4 的当前值、1.5 的速度、项目门槛。
- 数据不足：速度或当前值 `n/a`，或 `当前% ≥ 门槛%` → `n/a`（已达标写「已达标」，不算成 0 或负数）。
### 1.7 计划偏差 SPI

- 定义：实际完成百分比 ÷ 计划完成百分比。
- 公式：`SPI = 实际完成% / 计划完成%`
  - 实际完成% = `schedule/tasks.csv` 中 `status ∈ {passing, implemented}` 行数 / 总行数
  - 计划完成% = `schedule/schedule.csv` 中 `end ≤ 今天` 行数 / 有起止日期行数
- 数据源：`tasks.csv` 的 `status`；`schedule.csv` 的 `end`。
- 数据不足：任一缺失 → `n/a`；计划完成% 为 0 → `n/a`（除零不兜底为 0）。
- 陷阱：`status` 无人回填时 SPI 会长期贴着 1，见第 4 节。

### 1.8 未覆盖点归因分布

- 定义：未覆盖点按「激励不足 / 模型缺失 / 真实 bug / 不可达 / 不可激励」五类计数（规则见 `dv-coverage` skill 的 `references/hole_analysis.md`；本 skill 只计数**不重新归因**）。
- 公式：`各类 = count(归因 == 该类)`，另报「未归因」与「已 ignore」两列。
- 数据源：`.dv-agent/evidence/coverage/<日期>/` 下最新未覆盖点清单，字段为「位置/归因/依据/动作/归属/责任截止」。
- 数据不足：目录不存在或无清单 → `n/a`，注明缺哪一天。
- 已知缺口：文档只规定了清单**字段**，未规定文件名与格式（md 还是 csv）；最新文件不唯一时先问用户，**不许猜**。

### 1.9 红黄绿判定

| 判定 | 条件 | 含义 |
|---|---|---|
| 绿 | `SPI ≥ 0.9` **且** 无负 slack | 按计划推进 |
| 黄 | `0.7 ≤ SPI < 0.9` **或** 负 slack 且 `|slack| ≤ 3 天` | 需干预但可追 |
| 红 | `SPI < 0.7` **或** 负 slack `> 3 天` | 交期有实质风险 |

- `0.9` / `0.7` / `3` 均为**示例默认值，可配置**：`effort_model.json` 的 `red_amber_green` 的 `green_spi` / `amber_spi` / `amber_slack_days`。
- slack 取各阶段最小值；`timeline.csv` 缺失时 slack 为 `n/a`，此时**只按 SPI 判色**，结论注明「无里程碑，未判延期风险」。
- `SPI == n/a` 不自动判绿，标「无法判定」并写缺哪个文件；必须输出**触发原因**，只给颜色不算结论。

## 2. 快照结构（`status/status.json`）

```json
{
  "generated_at": "<ISO 时间>",
  "metrics": {
    "regression": {"round": "<日期>", "planned": 0, "executed": 0, "passed": 0,
                   "progress_pct": 0.0, "pass_rate_pct": 0.0, "by_status": {},
                   "source": "regression/<日期>/results/summary.csv"},
    "coverage": {"source": "reports/coverage_<日期>.csv"},
    "tasks": {"total": 0, "done": 0, "done_pct": 0.0},
    "spi": null
  },
  "missing_data": ["reports/coverage_<日期>.csv"],
  "red_amber_green": {"level": "amber", "reasons": ["SPI=0.80 ∈ [0.70, 0.90)"]}
}
```

数值全为占位；`null` 是**数据缺失**，`0` 是**实测为 0**。## 3. 阶段巡检清单（M1~M6）

阶段代号是管理层时间分段（M1 立项与冻结 / M2 验证计划 / M3 环境搭建 / M4 开发 / M5 回归与收敛 / M6 签核归档），与技术环节多对多映射，见 `references/phase_io_matrix.md`。

| 阶段 | 必看指标 | 异常判据 | 升级路径 |
|---|---|---|---|
| M1 | `testpoint_matrix.csv` 是否存在 | 矩阵缺失或功能点无测试点 | 退回 `dv-spec-plan`，不排期 |
| M2 | 1.8 模型缺失条数、任务覆盖度 | 模型缺失 > 0 或有测试点无任务 | 补覆盖模型 / 重跑 `tasks` |
| M3 | 1.1 进度、1.3 `env` 类占比 | 冒烟不通过；`env` > 5%（示例阈值） | 先修环境，`env` 不计功能失败 |
| M4 | 1.7 SPI、1.4 达成度、1.8 分布 | 黄/红；真实 bug 项无 owner | 定级到 `dv-debug` |
| M5 | 1.2 通过率、1.3 四类、1.5 速度、1.6 ETA、1.9 | 速度 `n/a` 超 2 周；负 slack；`flaky` 超阈值 | 查快照断档；稳定性交 `dv-closure` |
| M6 | 1.4 对门槛、1.7 SPI、遗留项关闭率 | 达成度 < 门槛且无风险接受单 | 不签核 |

节奏：每轮回归后跑一次 `status`；M4~M5 至少每周一次并留存 `status_<日期>.md`，**趋势至少 3 期才谈趋势**。

## 4. 常见误判

| 误判 | 现象 | 正确做法 |
|---|---|---|
| 缺数据填 0 | 覆盖率显示 0% 但实际在涨 | 填 `null` 并写缺哪个文件 |
| `SPI == n/a` 判绿 | 一片绿，实际没数据 | 标「无法判定」 |
| 用 `status` 分布冒充四类 | 说 env/case/bug/flaky 却没读 `failures.csv` | 直读 `category` |
| 两轮快照就外推趋势 | ETA 剧烈跳变 | < 3 份或分母变更不给速度 |
| 已达标仍报 ETA 为 0 | 读者以为还有 0 天要干 | 写「已达标」，ETA 用 `n/a` |
| 重跑产物混进进度 | 首轮 80%、重跑后显示 100% | 分子只取首轮 `summary.csv` |
| 阶段名强行映射 | M4 被塞进时间线的 `integration` | `phase` 固定 M1~M6 |
