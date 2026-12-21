# Cross 策略：建、不建、建几个

## 成本模型

cross 的代价 ≈ 各维度 bin 数之积。命中率随维度增加指数下降。

| 维度数 | bin 组合数（示例：4×4×4） | 命中率估算 |
|---|---|---|
| 1 | 4 | 每次采样约 1/4 命中一个 bin |
| 2 | 16 | 约 1/16 |
| 3 | 64 | 约 1/64 |
| 4 | 256 | 约 1/256，实际需要采样量成倍上升 |

**采样量估算**：要让 cross 的每个 bin 至少命中一次，采样次数大致按 `bin 组合数 × K`（K 取 3~5）估。3 维 64 bin、一次仿真 1000 次事务采样 → 期望命中 ~15 次/bin，离「稳定命中」差很远；而 4 维 256 bin 几乎不可能收敛。

## 建 cross 的判据（三条全满足才建）

1. **维度之间正交**：两个维度之间存在语义上的独立组合价值。
   - 正交例：`BURST_TYPE × ERR_CODE`（突发类型与错误码可以任意组合）。
   - 不正交例：`ADDR_LOW2 × ADDR_LOW2`、或两个都是同一地址的切片（组合出来没有新语义）。
2. **该组合有验证价值**：组合出来的 bin 对应一种真实需要跑过的场景或一个易错点。
   - 反例：`X_VALID × X_READY`——单看各自已足够，组合只是笛卡尔积。
3. **采样量够**：按上式估算的采样量在现有回归预算内。

任一条不满足 → 不建 cross。

## 维度上限

- 单个 covergroup 内 **cross 维度 ≤ 3**；超过 3 维一律拆成多个 2 维 cross。
- 拆法：`A×B×C` 拆为 `A×B` 与 `B×C`（保留中间维度），或拆为 `A×B` 与 `A×C`。
- 跨 covergroup 的 cross 同样受此约束，且额外注意 `option.per_instance` 会让每个实例各算一遍，容易超预期。

## 常见无效 cross 形态

| 形态 | 为什么无效 | 改成 |
|---|---|---|
| 同一信号的切片互相 cross | 组合无新语义，bin 数翻倍 | 单个 coverpoint 内分 bin |
| X_VALID × X_READY | 两个布尔维度组合出 4 格，其中 2 格没意义 | 各自 coverpoint；用 coverpoint 表达式 `valid && ready` 代替 |
| 错误码 × 任意无关字段 | 错误码在其他场景下是常量 | 只在错误路径场景下采样该 coverpoint |
| 数据字段 × 任意字段 | 数据字段有 2^N 组合，永远打不满 | 数据字段不做覆盖，交给 checker 比对 |
| cross 了一个恒为默认值的字段 | 该维度只有 1 个 bin，cross 退化成单维 | 先确认字段真的会变 |

## cross 的实现注意

```systemverilog
  // 2 维 cross + 显式 bin 命名，便于读报告
  X_MODE_X_ERR : cross CP_MODE, CP_ERR {
    bins ok_incr    = {INCR}  intersect {OKAY};
    bins err_fixed  = {FIXED} intersect {SLVERR};
    ignore_bins rest = default;
  }
```

- `ignore_bins ... = default` 在 cross 里用于消掉无意义的组合，能显著减少 hole 数量——但每一条 ignore 都要写理由（见 `hole_analysis.md`）。
- cross 的 bin 名称要能自解释（`err_fixed` 而不是 `bin_7`），否则报告读起来没法 triage。
- 采样同一个 covergroup 时，相关维度不要在不同时间点被采样（例如 mode 在事务开始采、err 在事务结束采），否则 cross 组合的是两个不同时刻的快照。

## 评审清单

- [ ] 每个 cross 维度 ≤ 3。
- [ ] 每个 cross 有一句存在理由（正交 + 有验证价值 + 采样量够）。
- [ ] 每个 cross 的组合数与预期采样量已估算并写在文档里。
- [ ] cross 内每条 ignore bin 有理由。
- [ ] 已确认没有「数据字段参与 cross」这类无效组合。
