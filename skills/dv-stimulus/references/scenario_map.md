# 测试点 → 场景映射表

落盘：`.dv-agent/plan/scenario_map.csv`（UTF-8，首行表头）。它与 `.dv-agent/plan/testpoint_matrix.csv` 通过 `tp_id` 关联，两者互补：矩阵管「要验什么」，映射表管「怎么打、怎么复现」。

## 字段定义

| 字段 | 必填 | 含义 | 填写规则 |
|---|---|---|---|
| `tp_id` | 是 | 测试点 id | 必须存在于 `testpoint_matrix.csv` 的 `id` 列 |
| `scenario` | 是 | 场景类名 | 与代码里的 sequence 类名逐字符一致（不含包名） |
| `level` | 是 | 层级 | `ST`/`IT`/`BT`/`UT`，与矩阵 `level` 一致 |
| `kind` | 是 | 场景类型 | `feature` / `directed` / `virtual` |
| `category` | 是 | 场景族 | `normal` / `boundary` / `error` / `stress` / `reset` |
| `distinguish_by` | 是 | 与其它场景的差异点 | 写清变量/时序/观测点三选一以上的具体差异，例如「len==16」「addr 未对齐」「读返回 SLVERR」 |
| `seed` | 是 | 复现用 seed | 计划期填 `-`；回归后填实际使用的 seed |
| `status` | 是 | 状态 | `planned` / `implemented` / `passing` / `failing` / `blocked` |
| `evidence_ref` | 否 | 证据路径 | 形如 `.dv-agent/evidence/<case>/log_slice.txt` |

## 填写示例（示例数据，非真实项目）

```csv
tp_id,scenario,level,kind,category,distinguish_by,seed,status,evidence_ref
<block>_BT_001,<block>_scn_wr_rd_seq,BT,directed,normal,读写同址一次事务,-,planned,
<block>_BT_002,<block>_scn_wr_disabled_seq,BT,directed,normal,WR_EN=0 时写被忽略,-,planned,
<block>_BT_003,<block>_scn_wr_allones_seq,BT,directed,boundary,data 全 1,-,planned,
<block>_IT_001,<block>_scn_slverr_seq,IT,directed,error,读通道返回 SLVERR,-,planned,
<block>_IT_002,<block>_scn_slverr_recover_seq,IT,directed,error,错误后紧跟一次正常读完成恢复,-,planned,
<block>_UT_001,<block>_scn_fifo_full_seq,UT,directed,boundary,FIFO 满后写入被拒,-,planned,
<block>_UT_002,<block>_vseq_fifo_reset_mid,UT,virtual,reset,传输中途拉复位后首拍丢弃,-,planned,
```

## 命名规则

| 对象 | 规则 | 示例 |
|---|---|---|
| 场景类 | `<block>_scn_<语义>_seq` | `<block>_scn_wr_disabled_seq` |
| feature 场景 | `<block>_feat_<功能>_seq` | `<block>_feat_burst_seq` |
| virtual 场景 | `<block>_vseq_<编排语义>` | `<block>_vseq_fifo_reset_mid` |
| 语义词 | 小写下划线，取自测试点意图 | `unaligned` `max_len` `slverr` `fifo_full` `reset_mid` |

要求：类名一读就知道打的是什么场景；不允许出现 `seq1`、`test_a` 这类无语义名。

## 与 testpoint_matrix.csv 的关联规则

- 双向一一：矩阵里每条 `planned`/`implemented` 的测试点，在映射表里至少有一行；映射表里每行 `tp_id` 都在矩阵中。
- 层级一致：两边 `level` 相同，不一致说明矩阵被改过没同步。
- 状态一致：矩阵 `status=implemented` 要求映射表 `status=implemented`，且矩阵 `evidence_ref` 已填。
- `coverage_ref` 只写在矩阵里；映射表通过 `tp_id` 间接关联覆盖点，避免两处各写一份。

## 去重判据

两条场景被判为重复，当且仅当它们的 `distinguish_by` 在「取值域 + 时序形态 + 观测点」三个维度上都没有差异——此时只留一条，其余测试点标记为 `deprecated` 并在矩阵里写明被哪条取代。

## 自检清单

- [ ] 每条测试点都有场景，场景名与代码一致
- [ ] 四个场景族（boundary / error / stress / reset）都有条目，不是只有 normal
- [ ] 每条 `distinguish_by` 都写出具体差异，不是「随机」「多次」
- [ ] 错误场景后面跟了恢复场景，且恢复场景是独立测试点
- [ ] 回归后 `seed` 与 `evidence_ref` 已回填，可复现
