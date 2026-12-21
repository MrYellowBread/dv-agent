# 回归目录结构、调度清单与 seed 策略

## 1. 目录结构

一轮回归 = `.dv-agent/regression/<日期>/`（日期用 `YYYY-MM-DD`，同日多轮追加 `-r2`）。

```
.dv-agent/regression/<日期>/
├── runbook.md          # 命令、环境、代码版本、仿真器版本、seed 规则、跑批人
├── manifest.csv        # 调度清单：本轮要跑的 test × seed
├── logs/<test>__seed<seed>.log
├── waves/<test>__seed<seed>.<ext>
├── coverage/           # 合并后的覆盖率数据库 + 文本快照 + 上轮基线副本
├── results/
│   ├── summary.csv     # 每行一个 test×seed 的结果
│   ├── failures.csv    # 失败清单（分类、签名、重跑命令）
│   └── regression.json # 机器可读汇总，CI 只读它
└── rerun/              # 重跑产物，与首轮隔离，禁止覆盖首轮证据
```

规则：

- 文件名必须含 `<test>` 与 `<seed>`；并发分片再拼 `<shard>`（如 `burst_rw__seed1007__s3.log`）。
- 波形默认只保留失败用例；通过用例的波形按需临时开、跑完即关（先确认磁盘余量）。
- `rerun/` 独立：重跑的日志写到 `rerun/logs/`，否则首轮证据会被污染，无法判断问题是否复现。
- 目录只带日期与轮次，不带随机串，便于按时间排序与归档。

## 2. 调度清单 manifest.csv

| 字段 | 说明 |
|---|---|
| `test` | UVM test 名（与 test 名保持一致，不要另起别名） |
| `seed` | 本条使用的 seed |
| `plusargs` | 额外参数（用 `+` 分隔，如 `+STRESS_MODE`） |
| `timeout_s` | 单条超时秒数，超时按 TIMEOUT 计入失败 |
| `group` | 用例分组（功能组/回归组/定向组），用于分组统计 |
| `expect_bins` | 该用例期望命中的覆盖点/断言 id，用于回归后核对「跑到了没」 |
| `shard` | 并发分片 id，单机串行填 `-` |

示例行（数值为示例）：

```csv
test,seed,plusargs,timeout_s,group,expect_bins,shard
smoke_reset,1,,300,smoke,CP_RESET_STATE,-
burst_rw,1007,,1800,regression,CP_BURST_LEN|AS_NO_OVERLAP,s1
```

`expect_bins` 为空表示该用例只做功能检查、不承担覆盖义务，但清单里要显式留空而不是省略该列。

## 3. seed 策略

| 场景 | seed 取法 | 记录位置 |
|---|---|---|
| 冒烟 | 固定单值（如 `1`） | manifest + summary + 日志首行 |
| 定向回归 | 每个 test 一个基准 seed，写死在 manifest | 同上 |
| 全量回归 | 基准 seed + 派生 seed | 同上 |
| 复现失败 | 直接取失败记录里的 seed | failures.csv 的 `rerun_cmd` 已含 seed |

派生规则：`<base> + index * <stride>`（示例：base=1000、stride=7 → 1000/1007/1014…）。stride 取与 base 互质的值，避免不同 index 落在同一随机序列相位上。同一 test 的 seed 集合跨轮次保持稳定，只有新增场景才扩展 seed 数——否则两轮之间不可比。

三处记录缺一不可：manifest.csv、results/summary.csv、日志首行。**必须由 wrapper 或 TB 把实际生效的 seed 打到日志首行**（仿真器本身可能不打印），否则「记录的 seed」与「实际 seed」可能不一致，失败不可复现。

批量 seed 的两种成本策略：

- 固定数量（如每 test 3 个 seed）：适合快速回归，结果稳定可比。
- 固定时间预算（如每 test 跑满 10 分钟）：适合长回归找低概率问题，但轮次之间不可比，只能做绝对值比较。

## 4. 结果汇总文件格式

### results/summary.csv

| 字段 | 说明 |
|---|---|
| `test` / `seed` | 与 manifest 对应 |
| `group` | 分组 |
| `status` | `PASS` / `FAIL` / `ERROR` / `TIMEOUT` / `SKIPPED` |
| `error_count` / `fatal_count` | `UVM_ERROR` / `UVM_FATAL` 条数 |
| `sim_time_s` / `runtime_s` | 仿真结束时间戳 / 墙钟耗时 |
| `log_path` / `wave_path` | 相对 `.dv-agent/` 的路径 |
| `rerun_cmd` | 可直接执行的重跑命令 |

`ERROR` 表示仿真自身异常退出（编译产物损坏、环境故障），`FAIL` 表示仿真跑完但报告了错误，两者区分开，不要合并。

### results/failures.csv

| 字段 | 说明 |
|---|---|
| `test` / `seed` | 失败定位 |
| `category` | `env` / `case` / `bug` / `flaky`（四类，判定见 SKILL.md） |
| `signature` | 错误签名：msg_id 或首条特征行（用于聚类） |
| `first_error_time` | 首条错误出现的时间戳 |
| `log_path` | 日志路径 |
| `rerun_cmd` | 重跑命令（模板由 `regression_analysis.rerun_command_template` 给出，需绝对路径与 workdir） |
| `owner` | 负责人 |
| `note` | 备注与转交去向（转 `dv-debug` 的写明 case 名） |

### results/regression.json

```json
{
  "round": "<日期>-r1",
  "generated_at": "<ISO 时间>",
  "total": 0, "passed": 0, "failed": 0, "timeout": 0, "skipped": 0,
  "by_category": {"env": 0, "case": 0, "bug": 0, "flaky": 0},
  "coverage": {"functional": 0.0, "delta": 0.0, "source": "<路径>"},
  "failures": [{"test": "<case>", "seed": 0, "category": "bug",
                "signature": "<签名>", "rerun_cmd": "<命令>"}]
}
```

CI 的判定只看这个文件：退出码、`by_category`、以及 `failures` 里 `category == "bug"` 的条目数。字段名固定，不要在轮次之间改名。
