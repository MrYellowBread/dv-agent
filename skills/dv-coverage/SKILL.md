---
name: dv-coverage
description: 覆盖率建模与分析方法论：区分功能/代码/断言三层覆盖率，建 covergroup、coverpoint、cross 与 bin 划分，归因未覆盖点（激励不足/模型缺失/真实 bug/不可达/不可激励），控制 cross 维度爆炸与采样闭合。触发场景：用户问「这个模块的覆盖率怎么建模」；「覆盖率涨了为什么还是不敢签核」；「这些没覆盖的 bin 该 ignore 还是该补激励」；「cross 要不要建、建几个维度」。
whenToUse: 当需要把功能点翻译成覆盖模型，或需要解释与收敛覆盖率缺口时使用；写检查器用 dv-checker，写断言用 dv-assertion，做最终收敛判定用 dv-closure。
metadata:
  stage: coverage
  order: 6
  upstream: dv-spec-plan
  downstream: dv-closure
---
---

# dv-coverage：覆盖率建模与分析

覆盖率是**缺口的度量**，不是充分性的证明。本 skill 负责把功能点翻译成可收敛的覆盖模型，并把每个未覆盖点归因到具体原因和具体动作。

## 目标

- 区分功能覆盖 / 代码覆盖 / 断言覆盖三层，各司其职，不用一层替代另一层。
- 从功能点反推覆盖模型：每个功能点至少一个 coverpoint，bin 划分有依据。
- 对每个未覆盖点给出归因分类与处理动作，而不是笼统地「再加点激励」。
- 控制 cross 规模与采样开销，让仿真时间不失控。

## 适用边界

- 不负责造激励：缺口归因为「激励不足」后，具体补哪些场景交 `dv-stimulus`。
- 不负责写检查器与参考模型（交 `dv-checker`），也不负责写 SVA（交 `dv-assertion`）。
- 不做最终收敛与签核判据（交 `dv-closure`）；本 skill 只提供缺口清单与归因。
- 不负责代码覆盖率工具的采集命令：用 `dv-toolchain` 解析 `cov.metrics`、`cov.holes` 等逻辑动作。

## 前置条件

- `.dv-agent/plan/vplan.md` 的功能点清单、`.dv-agent/plan/testpoint_matrix.csv` 的测试点矩阵。
- `.dv-agent/plan/coverage_model.md` 初稿（若已由计划阶段产出）。
- 已有可运行的回归结果与覆盖率数据库（用 `dv-toolchain` 解析 `sim.regression` 与 `cov.metrics` 取得）。
- 需要采样数据的 monitor：覆盖 subscriber 必须从 monitor 的 analysis port 取事务，不要从 driver 取。

## 工作流程

### 三层覆盖率分工

| 层 | 回答的问题 | 局限 | 主要使用者 |
|---|---|---|---|
| 功能覆盖 | 「规格里的功能点都触发过了吗」 | 模型是人写的，模型漏了功能就看不见 | 计划/收敛 |
| 代码覆盖 | 「RTL 的行/分支/条件/FSM 状态走过多少」 | 走满不等于走对；RTL 优化后意义下降 | 查盲区 |
| 断言覆盖 | 「协议规则被真实触发过多少次」 | 只统计被覆盖的断言，不判断断言对不对 | 协议收敛 |

规则：功能覆盖是主线，代码覆盖用来**找功能模型的盲区**，断言覆盖用来证明**协议路径被压过**。三者都不检查功能正确性，正确性归 `dv-checker` / `dv-assertion`。

### 步骤

1. **拉取覆盖率基线**：用 `dv-toolchain` 解析 `cov.metrics` / `cov.holes` 得到当前快照。判据：拿到每个 covergroup、coverpoint、bin 的命中数与命中率，落盘为基线文件。
2. **梳理三层缺口**：分别看功能覆盖、代码覆盖、断言覆盖的缺口，标注哪些是「功能模型缺失」而不是「没打满」。判据：三层各有一份缺口清单。
3. **反推覆盖模型**：以功能点清单为输入，逐个功能点找对应的 coverpoint；找不到就补 coverpoint，找到但没覆盖点就补 bin。判据：每个功能点至少映射一个 coverpoint，每个 coverpoint 在 `coverage_model.md` 里有功能点出处。
4. **定 bin 划分**：按值域 / 状态机状态 / 协议字段三类启发式划分；写明为什么这么切。判据：每个 bin 对应一种语义状态，不是纯数值切片。
5. **标 illegal bins 与 ignore bins**：illegal bin 只用于「绝不允许出现的值」，命中即 `uvm_error`；ignore bin 用于确实不可达的点并写明理由。判据：illegal bins 全部有规则出处；每个 ignore bin 有书面理由与替代验证方式。
6. **控制 cross**：按 `cross_policy.md` 判据决定建不建 cross，维度不超过 3，评估采样命中率。判据：每个 cross 有一句存在理由和预估命中率；预估命中率过低的不建。
7. **设置采样与闭合**：covergroup 的 `sample()` 只在事务边界调用（不要在每个时钟拍调用）；`option.per_instance` 与 `option.at_least` 按需设置。判据：采样点唯一且能追溯到事务边界。
8. **归因未覆盖点**：按「激励不足 / 模型缺失 / 真实 bug / 不可达 / 不可激励」五类逐条归因。判据：每个未覆盖 bin 有归因标签 + 责任 skill + 下一步动作。
9. **出结论**：把覆盖率结论写成「已覆盖什么、缺口是什么、风险是什么」，不写「覆盖率达标即充分」。

## Done 判据

- 功能点 ↔ coverpoint 映射表完整，每个功能点至少一个 coverpoint。
- 每个 coverpoint 的 bin 划分有语义依据；illegal bins 有规则出处。
- ignore bins 数量与理由都记录在案，且没有用它掩盖真实缺口。
- 每个 cross 维度 ≤ 3，有存在理由与命中率估算。
- 每个未覆盖 bin 都有归因分类与处理动作，且动作落到具体 skill。
- 覆盖率快照落盘并标注采集方式与时间；结论中写明「覆盖率不是充分性证明」。

## 输出格式

| 路径 | 内容 |
|---|---|
| `tb/cov/<name>_coverage.svh` | covergroup / coverpoint / cross 实现 |
| `.dv-agent/plan/coverage_model.md` | 功能点 ↔ coverpoint 映射、bin 划分理由、ignore/illegal 说明 |
| `.dv-agent/reports/coverage_<日期>.csv` | 覆盖率快照（group/point/bin/hit/percent） |
| `.dv-agent/evidence/coverage/<日期>/holes.md` | 未覆盖点归因清单与处理动作 |

对话里给用户看：三层缺口的量级对比、最需要处理的前 N 个未覆盖点及其归因与动作、模型层面的问题（该改模型而不是补激励）、下一步建议。

## 常见陷阱

1. 现象：覆盖率 99% 但签核被质疑；根因：把覆盖率当充分性代理，功能正确性全靠检查器；做法：覆盖率只作为缺口度量，结论里同时给出检查器与断言的通过率。
2. 现象：bin 数暴涨、仿真极慢；根因：对数据字段用 `auto_bin_max` 乱切；做法：只对有语义的字段建 coverpoint，数据字段进 scoreboard 比对，不进覆盖率。
3. 现象：某个 bin 永远打不到；根因：它是按数值等分切出来的中间值，没有语义；做法：改按语义重划 bin，而不是 ignore 掉。
4. 现象：加了 ignore bin 覆盖率立刻达标；根因：用 ignore 掩盖真实缺口；做法：ignore 只用于确实不可达的点，并写明替代验证手段与责任人。
5. 现象：cross 维度爆炸，仿真时间翻十倍；根因：把三个以上维度做 cross；做法：拆成多个 2 维 cross 或改为序列约束，参见 `cross_policy.md`。
6. 现象：覆盖点在时钟拍上采样，数值漂移导致 bin 命中不可信；根因：`sample()` 调在时钟循环里；做法：只在事务边界由 monitor 触发采样。
7. 现象：代码覆盖打满但功能覆盖缺一大片；根因：RTL 结构与功能点不是一一对应；做法：用代码覆盖找盲区，用功能覆盖定收敛，两者分开记账。

## 参考

- `references/coverage_model_patterns.md`：covergroup/coverpoint/cross 代码模板与 bin 划分启发式——建覆盖模型时读。
- `references/hole_analysis.md`：未覆盖点归因决策树、各类补测动作、不可达 bin 的处理判据——分析缺口时读。
- `references/cross_policy.md`：cross 的建与不建判据、维度上限、采样命中率估算、无效 cross 形态——决定是否建 cross 时读。
