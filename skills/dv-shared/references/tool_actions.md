# 逻辑动作速查

skill 里只说**逻辑动作**，具体命令由 `dv-toolchain` 按配置解析成真实命令（仿真器与波形后端都可换）。完整后端映射见 `dv-toolchain` skill。

## 仿真

| 动作 | 含义 | 谁常用 |
|---|---|---|
| `sim.compile` | 编译 + elaborate | dv-tb-env, dv-sim-regression |
| `sim.run` | 跑单条 test（可带 seed） | dv-sim-regression |
| `sim.regression` | 跑一轮回归 | dv-sim-regression |
| `sim.wave` | 打开波形采集 | dv-sim-regression |
| `sim.clean` | 清理编译与波形产物 | dv-sim-regression |

## 波形

| 动作 | 含义 | 谁常用 |
|---|---|---|
| `wave.open` | 打开波形文件建立 session | dv-debug |
| `wave.value` | 查某时刻某信号的值 | dv-debug |
| `wave.scope` | 列出 scope 下的信号 | dv-debug |
| `wave.list` | 批量信号列表：建表、加信号、取值、diff | dv-debug |
| `wave.txn` | 协议事务解析（AXI/APB 等） | dv-debug |
| `wave.event` | valid/ready 握手事件检测 | dv-debug |
| `wave.changes` | 信号跳变检测 | dv-debug |

## 设计库

| 动作 | 含义 | 谁常用 |
|---|---|---|
| `db.driver` | 追信号的驱动源（落到 RTL 行） | dv-debug |
| `db.load` | 追信号的负载端 | dv-debug |

## 覆盖率

| 动作 | 含义 | 谁常用 |
|---|---|---|
| `cov.tests` | 列出回归中的 test | dv-coverage, dv-closure |
| `cov.metrics` | 覆盖率指标汇总 | dv-coverage, dv-closure |
| `cov.scope` | scope 层级概览 | dv-coverage |
| `cov.holes` | 子 scope 明细（定位未覆盖点） | dv-coverage, dv-closure |

## 日志

| 动作 | 含义 | 谁常用 |
|---|---|---|
| `log.triage` | 压缩/提取日志关键段 | dv-debug, dv-sim-regression |
| `log.stats` | 错误签名统计 | dv-debug, dv-sim-regression |
| `log.regression` | 批量回归日志聚类 + 生成重跑命令 | dv-sim-regression |

## 位运算 / 断言 / 执行

| 动作 | 含义 | 谁常用 |
|---|---|---|
| `bit.eval` | 按 SV 语义求值（表达式/变量） | dv-debug, dv-checker |
| `bit.slice` | 取位段 | dv-debug |
| `bit.conv` | 字面量格式转换（含有符号） | dv-debug |
| `sva.list` | 列出文件里的属性 | dv-assertion |
| `sva.explain` | 解释某条属性的语义 | dv-assertion, dv-debug |
| `eda.run` | 白名单化的 EDA 命令执行 | dv-sim-regression |

## 使用纪律

- 不在 skill 正文里写具体仿真器/波形工具的命令——那些属于 `dv-toolchain` 的映射表。
- 需要点名某动作时用上表的动作名，需要具体命令时让 `dv-toolchain` 解析。
- 工具不可用时动作照旧可用，只是返回降级提示；结论按 `evidence_rules` 标注来源。
