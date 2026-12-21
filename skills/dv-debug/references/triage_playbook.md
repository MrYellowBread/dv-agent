# 日志 triage 手册

目标：把一份几十 MB 的仿真日志，变成「3 个错误签名 + 首个错误时间点」。

## 步骤 1：先看统计再看细节

用 `dv-toolchain` 解析 `log.stats` 得到错误分布；或用 `dv_tools` 的 `regression_analysis.py` 做批量目录分析。

```bash
# dv_tools: 批量回归日志分类 + 生成重跑命令
python log_analysis.py -c config.json -f <case>.log
python regression_analysis.py -c config.json -d <logs_dir>
```

`config.json` 的 `log_analysis.patterns` 定义匹配正则与上下文行数，例如 `UVM_ERROR` 抽 5 行、`UVM_FATAL` 抽 10 行；`regression_analysis.error_categories` 把错误归入 `syntax` / `logic` 等类别。

## 步骤 2：压缩路径噪声（长日志必做）

UVM 日志里每个文件路径重复上百次，是 token 浪费的主要来源。

```bash
# xloc: 位置压缩 + 统计
xloc compress --input <case>.log --output <case>.log.xloc.jsonl
xloc stats <case>.log
# 需要时还原单个位置
xloc resolve L_00000001 --map <case>.log.xloc.jsonl
xloc context L_00000001 --map <case>.log.xloc.jsonl
```

压缩后报错变成 `UVM_ERROR L_00000001 @ 100ns: packet mismatch`，只在真正需要看某个位置时才 `resolve`。

## 步骤 3：错误签名归并

同一根因常引发多条不同报错。按「报错类型 + 涉及对象 + 关键标识」归并：

| 签名 | 归并依据 | 典型同源报错 |
|---|---|---|
| `PKT_MISMATCH@<信号/地址>` | 同一个被比错的字段或地址 | `expected mismatch` + `unexpected transaction` + `timeout waiting for ...` |
| `SEQ_TIMEOUT` | 等待的同一个 sequence/事务 | `timeout on item` + `scoreboard queue empty` |
| `ASSERT_FAIL@<property>` | 同一条断言 | 该断言的多处触发 |
| `X_PROP` | 同一个信号传播出的 X | `X detected` + `!=` 比较失败 |

归并后按**首个出现时间**排序，最早的那条是因，其余是果。归并结果写进 `log_slice.txt`，每条附首个时间点与出现次数。

## 步骤 4：识别报错类别

| 类别 | 特征 | 下一步 |
|---|---|---|
| 编译/链接期 | 仿真根本没起来 | 交 `dv-sim-regression` 的编译排查 |
| 环境类 | NPI/文件权限/超时、工具报错 | 先修环境，结论作废重跑 |
| 期望模型类 | scoreboard 期望值算错 | 查期望值来源，不是查 DUT |
| 功能类 | DUT 行为与协议/规格不符 | 走波形取证主流程 |
| 超时类 | 长时间无进展 | 先看是不是激励没发出去（激励问题），再看 DUT 是否卡死 |

## 步骤 5：记录

`log_slice.txt` 至少包含：仿真器与版本、命令与 seed、test 名、错误签名列表（类型/次数/首个时间点）、日志文件路径与大小、被压缩时的 map 文件路径。

## 速查：纯 shell 降级（无工具时）

```bash
grep -c 'UVM_ERROR' <case>.log
grep -n 'UVM_FATAL' <case>.log | head -20
grep -oE 'UVM_ERROR +[^:]+' <case>.log | sort | uniq -c | sort -rn | head -20
grep -n 'UVM_ERROR' <case>.log | head -1        # 首个错误行号
```
