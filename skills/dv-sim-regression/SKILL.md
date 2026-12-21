---
name: dv-sim-regression
description: 仿真与回归编排方法论：把「编译→elaborate→冒烟→定向→全量回归」拆成每步都有通过判据的推进链，管理 seed、产物目录、失败分类与 CI 接入。触发场景：用户说「编译不过」「跑一下仿真」「跑一轮回归」「统计回归结果」「失败用例批量重跑」「回归怎么接 CI」；或需要定回归目录结构与 seed 策略。
whenToUse: 已经拿到可编译的 UVM 环境、Makefile 入口和用例清单，需要稳定复现地把回归跑起来并产出可追溯结果时使用。
metadata:
  stage: simulation
  order: 8
  upstream: dv-tb-env
  downstream: dv-debug
---

# dv-sim-regression：仿真与回归编排

本 skill 负责「把回归稳定地跑起来并把结果收齐」。它只做调度、seed 管理和结果分类，不改 RTL/检查器的功能逻辑；失败根因判定属于 `dv-debug`。

## 目标

- 把推进链拆成「编译 → elaborate → 冒烟 → 定向 → 全量」五级，每级有客观通过判据；上一级不过就停住，不往下推。
- 让任何一条失败都能被原样重跑：命令、seed、代码版本、日志、波形全部落盘并互相索引。
- 把失败分流成环境 / 用例 / 功能 bug / 随机波动四类，决定「重跑、改环境、改 TB、还是开 bug 单」。
- 产出 CI 可直接消费的结果文件与自动重跑入口。

## 适用边界

不要用它的情况：

- 已经拿到失败日志要定位根因 → 用 `dv-debug`。本 skill 只做分类与转交，不下根因结论。
- 环境还没搭好（没有 Makefile 入口、冒烟都跑不起来）→ 先用 `dv-tb-env`。
- 覆盖点语义/覆盖模型没定 → 先用 `dv-coverage`；断言写法与语义不清 → 用 `dv-assertion`。
- 要判断「能不能签核」→ 用 `dv-closure`；要写报告 → 用 `dv-report`。
- 不做：跨仿真器的结果横向对比（不同仿真器随机化与调度不可比）、覆盖率模型设计、对 RTL 功能逻辑的修改。

## 前置条件

需要的输入文件：

- 可编译的 env 与项目原生入口（`Makefile` 的 compile/run/regression target），由 `dv-tb-env` 交接。
- 用例清单：测试点矩阵映射出的 UVM test 名列表（`dv-stimulus` 交接）。
- 覆盖模型与断言清单（`dv-coverage` / `dv-assertion` 交接），用于回归前后的增量对比。
- `.dv-agent/config.json`（工具链配置，由 `dv-toolchain` 读取）。

需要的工具（用逻辑动作名，实际命令由 `dv-toolchain` 解析）：

| 用途 | 逻辑动作 |
|---|---|
| 编译 / 清理 | `sim.compile`、`sim.clean` |
| 跑例 | `sim.run`、`sim.regression` |
| 受限命令执行 | `eda.run`（走 `xeda-runner` 白名单） |
| 日志聚合 | `log.regression`、`log.stats` |
| 覆盖率合并 | `cov.metrics`、`cov.holes` |

另需 `dv_tools` 的回归分析配置（`regression_analysis` 段：`log_pattern`、`error_categories`、`rerun_command_template`）。

## 工作流程

1. **固化执行入口**
   - 做：用 `dv-toolchain` 解析 `sim.compile` / `sim.run` / `sim.clean` / `eda.run`，把真实命令、仿真器版本、代码版本、workdir 写进本轮 `runbook.md`；项目已有 Makefile target 时优先用它。
   - 判据：能给出可复制粘贴的编译、运行、清理三条命令，且不依赖任何临时 shell 状态（环境脚本已 source、路径已绝对化）。

2. **编译与 elaboration**
   - 做：执行 `sim.compile`；只修 error，warning 登记不阻断；确认 top 正确、断言开关已开、bind 生效。
   - 判据：编译返回 0 并产出仿真可执行产物；顶层名与 filelist 一致；断言与 bind 相关编译开关处于打开状态。
   - 卡住时按 `references/compile_fix.md` 的排查顺序走，不要凭猜测改代码。

3. **冒烟（1 test × 1 seed）**
   - 做：挑链路最短、覆盖点数最少的用例跑通，确认 driver/monitor/scoreboard 握手、报告机制、波形 dump 正常。
   - 判据：退出码 0；无 `UVM_ERROR` / `UVM_FATAL`；scoreboard 的期望值比对有执行记录；结束时打印完整 UVM 报告段。

4. **定 seed 策略并落地记录**
   - 做：固定基准 seed 与批量 seed 的派生规则；seed 同时写进调度清单、结果汇总和日志文件名。
   - 判据：任取一条历史失败，仅凭记录里的「test 名 + seed + 完整命令 + workdir」即可原样复现且结果一致。
   - 规则细节见 `references/regression_setup.md`。

5. **定向回归（每个测试点至少 1 seed）**
   - 做：按测试点矩阵跑最小集合；每个用例声明它要命中的覆盖点（`expect_bins`），目的是暴露实现缺陷而不是压覆盖率。
   - 判据：定向回归全部通过，或每个失败都已归类并转交；本轮覆盖率相对基线有可观测增量。

6. **全量回归与产物组织**
   - 做：跑 test × seed 全组合；产物落到 `logs/`、`waves/`、`coverage/`、`results/` 四个子目录，文件名带 `<test>__seed<seed>` 唯一后缀。
   - 判据：结果表行数 = 计划条数；不存在「跑了但没记录」的用例；波形只对失败用例保留。

7. **结果收集与失败分类**
   - 做：用 `dv_tools` 的 `regression_analysis.py` 批量扫日志目录，按 `error_categories` 聚类并用 `rerun_command_template` 生成重跑命令；再把聚类结果映射到环境 / 用例 / 功能 / 随机四类。
   - 判据：每条失败都有唯一分类、一条可直接执行的重跑命令和一条错误签名（首条错误的 msg_id 或特征行）；分类靠规则与签名，不靠「看起来像」。

8. **覆盖率合并与增量**
   - 做：合并本轮覆盖率数据，与上一轮基线做差；产出增量数值和未覆盖清单。
   - 判据：给出本轮覆盖率数值、相对基线的增量、以及覆盖率数据库/文本快照的路径。

9. **CI 接入、并发与断点续跑**
   - 做：结果落成机器可读文件；CI 失败时按重跑命令自动重跑；长回归按 test×seed 切片，分片目录带 shard id 避免互相覆盖。
   - 判据：CI 能从零复现一轮回归；中断后从最后一个已完成切片续跑而不重跑已完成的；并发分片产物目录无重叠。

## Done 判据

- [ ] 编译、冒烟、定向、全量四级都跑过，且每一级都有记录在案的通过判据。
- [ ] 每条 test×seed 都有独立日志与一条结果记录，覆盖率合并已执行。
- [ ] 任意一条失败都能原样重跑并复现，命令与 seed 均在案。
- [ ] 所有失败都归到四类之一，每类都有对应的处置动作与负责人。
- [ ] 结果已落成机器可读格式，CI 判定与自动重跑入口已验证。
- [ ] 回归目录结构、seed 规则、结果文件字段有文档记录（`runbook.md`）。

## 输出格式

运行期产物集中在 `.dv-agent/regression/<日期>/`（`workspace_layout.md` 约定的运行期扩展，不动用户的 `tb/`、`sim/` 目录）：

```
.dv-agent/regression/<日期>/
├── runbook.md          # 命令、环境、版本、seed 规则
├── manifest.csv        # 调度清单：本轮 test × seed
├── logs/<test>__seed<seed>.log
├── waves/<test>__seed<seed>.<ext>
├── coverage/           # 合并覆盖率数据库 + 文本快照
└── results/
    ├── summary.csv     # 每行一个 test×seed 的结果
    ├── failures.csv    # 失败清单 + 分类 + 重跑命令
    └── regression.json # 机器可读汇总，CI 读它
```

摘要进 `.dv-agent/reports/regression_<日期>.md`；可外发的日志切片与波形摘录进 `.dv-agent/evidence/<case>/`。

对话里只给结论：总数 / 通过 / 失败 / 四类分布、Top 失败签名、覆盖率增量、结论与下一步；细节指文件路径，不贴大段日志。

## 常见陷阱

- 现象：同一用例昨天过今天挂 → 根因：seed 未固定或环境变量、时间戳参与随机 → 正确做法：固定 seed 规则，并把实际生效的 seed 回打到日志首行。
- 现象：回归跑完覆盖率没涨 → 根因：用例与覆盖点没映射，随机化没有朝目标 bin 约束 → 正确做法：定向回归阶段给每个 test 声明 `expect_bins`。
- 现象：并发跑几小时后目录互相覆盖、日志缺失 → 根因：产物路径没带 test/seed 唯一后缀 → 正确做法：路径模板固定为 `<test>__seed<seed>`，分片再拼 shard id。
- 现象：编译报错反复修几轮 → 根因：按报错顺序逐条追，而级联错误全是噪声 → 正确做法：只修最早出现的那个 fatal error，其余多半自动消失。
- 现象：失败分类全是「其它」→ 根因：`error_categories` 正则只写了通用词 → 正确做法：用错误签名（msg_id、首条特征行）做正则锚点。
- 现象：CI 偶发红灯、重跑就绿 → 根因：随机波动被当成环境问题掩盖 → 正确做法：波动单独成类且不并入「其它」，超出阈值必须开单跟踪。
- 现象：重跑命令粘到终端就跑不起来 → 根因：命令模板是相对路径、缺 workdir 与环境初始化 → 正确做法：重跑命令自带绝对 workdir 与环境初始化步骤。

## 参考

- `references/regression_setup.md`：回归目录结构、调度清单模板、seed 策略、summary/failures/json 三种结果文件的字段定义。需要搭目录、定 seed 规则或写结果表时读。
- `references/compile_fix.md`：编译/链接/elaboration 错误的分类与排查顺序。编译卡住、报找不到文件/宏、UVM 版本不匹配、bind 不生效、随机化求解失败时读。
- `references/eda_runner.md`：`.xeda-runner.yaml` 模板、常用子命令、为什么用白名单执行器而不是裸 shell。要在受限环境或集群上执行命令时读。
