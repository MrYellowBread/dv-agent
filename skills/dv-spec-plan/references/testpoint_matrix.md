# 测试点矩阵

落盘路径：`.dv-agent/plan/testpoint_matrix.csv`（UTF-8，首行表头，逗号分隔；字段内含逗号时用双引号包裹）。

## 字段定义

| 字段 | 必填 | 含义 | 填写规则 |
|---|---|---|---|
| `id` | 是 | 测试点唯一 id | `<block>_<LAYER>_<NNN>`（示例：`<block>_BT_001`）；分配后不复用、不重排 |
| `feature` | 是 | 归属功能点 id | 必须是 `vplan.md` 里已存在的功能点 id（示例：`FP-<block>-001`） |
| `level` | 是 | 验证层级 | `ST` / `IT` / `BT` / `UT`，取自 `verify_levels.md` 口径 |
| `scenario` | 是 | 场景一句话 | 触发条件 + 期望行为，不写实现细节 |
| `stimulus` | 是 | 激励手段 | 怎么打：寄存器配置 / 地址-数据组合 / 时序插入 / 错误注入 / 复位插入 |
| `expected` | 是 | 期望结果 | 可判定的结果 + 观测位置；能落到 coverpoint bin 或断言就写出来 |
| `status` | 是 | 状态 | 取值见下表 |
| `coverage_ref` | 是 | 覆盖点引用 | `cp_<name>` 或 `cp_<a>x<b>`；确无覆盖点写 `NA` 并在 vplan 说明理由 |
| `evidence_ref` | 否 | 证据引用 | 回归后填，形如 `.dv-agent/evidence/<case>/log_slice.txt`；计划阶段留空 |

## status 取值约定

| 值 | 含义 | 迁移条件 |
|---|---|---|
| `planned` | 已规划，尚无实现 | — |
| `implemented` | 已有对应 sequence / 用例 | sequence 名登记进场景映射表 |
| `passing` | 回归中通过 | 必须有 `evidence_ref` 指向日志或覆盖率快照 |
| `failing` | 回归中失败 | 必须有 issue 单号，`evidence_ref` 指向失败日志 |
| `blocked` | 被外部依赖卡住 | vplan 写明阻塞原因与 owner |
| `deprecated` | 已合并或删除 | vplan 写明被哪条 id 取代 |

禁止用 `passing` 表示「理论上对」——没跑过只能是 `planned` / `implemented`。

## 填写示例（示例数据，非真实项目）

```csv
id,feature,level,scenario,stimulus,expected,status,coverage_ref,evidence_ref
<block>_BT_001,FP-<block>-001,BT,写32位后读回一致,寄存器配置后写DATA再读DATA,RDATA等于WRDATA,planned,cp_data_match,
<block>_BT_002,FP-<block>-002,BT,WR_EN关闭时写被忽略,先清WR_EN再写DATA,读回值等于写前值,planned,cp_write_ignored,
<block>_BT_003,FP-<block>-001,BT,写全1后读回全1,配置后写DATA全1再读回,读回值为全1,planned,cp_data_match,
<block>_IT_001,FP-<block>-010,IT,读通道返回SLVERR后总线可继续用,注入SLVERR后再发一次正常读,先返回SLVERR且后续读正常完成,planned,cp_err_recovery,
<block>_UT_001,FP-<block>-021,UT,FIFO满时拒收新写入,填满FIFO后写一次,写被拒绝且FIFO不溢出,planned,cp_fifo_full,
```

## 填写规则

- 一行 = 一个可独立判定的场景；同一功能点可有多行（正常 / 边界 / 错误各一条）。
- `scenario` 不写「随机」「多次」「基本正确」这类不可判定的词。
- `expected` 必须能被 `dv-checker` 翻译成比对逻辑或断言条件。
- `coverage_ref` 与 `coverage_model.md` 的名称逐字符一致（大小写敏感）。
- 矩阵里出现的 feature id 必须在 `vplan.md` 存在；`vplan.md` 里的功能点也必须在矩阵里出现（双向可追溯）。
- 回归后统一把 `evidence_ref` 填成能直接打开的路径，不写「见日志」这种描述。

## 常见错误

| 错误 | 后果 | 修正 |
|---|---|---|
| 一个场景塞三种期望 | 失败时定位不到具体行为 | 拆成多行，每行一个期望 |
| 同一功能点的多条测试点只有 seed 不同 | 等于一条，等于没覆盖 | 改场景变量（长度/地址/时序）而非 seed |
| `expected` 写「正常返回」 | 无法自动化比对 | 写具体数值关系或状态位 |
| `coverage_ref` 写 `cp_xxx` 但覆盖模型里没有 | 覆盖率统计缺项 | 补进 `coverage_model.md` 或改引用 |
