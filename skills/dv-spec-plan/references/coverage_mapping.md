# 功能点 ↔ 覆盖点映射

落盘：`.dv-agent/plan/coverage_model.md`（阶段①草稿；阶段⑤ `dv-coverage` 在此文件上定稿并补覆盖率基线）。

## 覆盖手段选择

| 覆盖手段 | 适用 | 命名 |
|---|---|---|
| coverpoint | 单一可观测量的取值切分（枚举 / 区间 / 等值） | `cp_<feature>_<aspect>` |
| cross | 两个或三个 feature 的组合 | `cp_<a>x<b>` |
| transition | 状态机 / 工作模式迁移 | `cp_<fsm>_trans` |
| SVA 属性 | 「必须发生 / 禁止发生」类行为（安全属性、协议属性） | `assert_<fsm>_<rule>` |

原则：**能用 coverpoint 表达的用 coverpoint；「不允许发生」用 illegal bin 或 SVA；跨拍顺序用 SVA。**

## 映射步骤

1. 从功能点的「可观测判据」抽出可观测量与取值集合。
2. 判维度形态：枚举/区间/等值 → coverpoint bin；顺序/禁止 → SVA；组合 → cross（≤3 维）。
3. 指定 owner 功能点：一个 coverpoint 可服务多个功能点，但每个功能点至少要被一个 coverpoint 或一条 SVA 命中。
4. 写 bin 定义：正常 bin / 边界 bin / illegal bin。
5. 回写 `testpoint_matrix.csv` 的 `coverage_ref`。
6. 双向交叉检查：功能点→覆盖点无孤儿，覆盖点→功能点无空引用。

## 映射表模板

```markdown
| 功能点 id | 覆盖手段 | 名称 | bin 切分 | 覆盖的测试点 | 备注 |
|---|---|---|---|---|---|
| FP-<block>-001 | coverpoint | cp_data_match | match / mismatch | <block>_BT_001, <block>_BT_003 | mismatch 视为 illegal |
| FP-<block>-002 | coverpoint | cp_write_ignored | ignored / not_ignored | <block>_BT_002 | |
| FP-<block>-003 | SVA | assert_cfg_sync_latency | 写入后 3 拍内同步完成 | （待 dv-assertion 补） | CDC 类 |
| FP-<block>-010 | coverpoint | cp_err_recovery | err_then_ok / err_stuck | <block>_IT_001 | err_stuck 为 illegal |
| FP-<block>-021 | coverpoint | cp_fifo_full | not_full / full / overflow | <block>_UT_001 | overflow 为 illegal |
```

## 映射缺失时的处理

| 情形 | 判断 | 处理 |
|---|---|---|
| 功能点找不到可观测量 | 该功能点不可观测（典型：内部 CDC 正确性） | 降级成 SVA / 断言项，或标 `Blocked` 要求设计补可观测点；不许留空 |
| coverpoint 找不到测试点 | 覆盖点与测试点脱节 | 补测试点或删 coverpoint；不允许长期挂「先埋点后补用例」 |
| 一个功能点映射到 5 个以上 coverpoint | 过度切分 | 合并 bin；cross 维数压到 ≤3 |
| bin 永远打不到 | 不可达 bin | 按「激励不足 / 模型缺失 / 真 bug / 设计不可达」四选一归因（归 `dv-closure`），不要直接加 ignore |
| 功能点一条测试点都没有 | 覆盖漏洞 | 补测试点后才允许冻结 vplan |

## 自检清单

- [ ] 每个功能点至少命中 1 个 coverpoint 或 SVA
- [ ] 每个 coverpoint 至少被 1 条测试点引用
- [ ] cross 维数 ≤ 3
- [ ] illegal bin 已定义（错误响应、溢出、协议违例）
- [ ] `coverage_ref` 与本文件名称逐字符一致
- [ ] 无「只标 coverpoint 名、没有 bin 定义」的条目

## 与后续阶段的关系

- 阶段④ `dv-checker` 消费 `expected` 字段，转成 scoreboard 比对逻辑或断言。
- 阶段⑤ `dv-coverage` 消费本文件的 bin 定义，建 covergroup / coverpoint，并回填覆盖率基线。
- 阶段⑧ `dv-debug` 用 `coverage_ref` 反查失败用例本应命中却没命中的 bin。
