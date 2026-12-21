---
name: dv-stimulus
description: 把测试点矩阵变成可执行的激励与场景库：搭 base→feature→scenario→virtual 的 sequence 层次、选对约束随机化写法、设计边界/错误/压力/复位场景、去重并保证可复现。触发场景：用户说"写 sequence/场景库/激励"；测试点矩阵已出但没有对应激励；要给某功能点补随机化或错误注入场景。
whenToUse: UVM 环境已能编译跑冒烟、测试点矩阵已冻结，需要把每条测试点落成可执行可复现的 sequence 时使用。
metadata:
  stage: stimulus
  order: 4
  upstream: dv-tb-env
  downstream: dv-checker
---

# dv-stimulus：激励与场景库开发

## 目标

- 把测试点矩阵逐条映射成可执行 sequence，每条测试点都能指出对应场景名。
- 建立 base → feature → directed scenario → virtual sequence 的层次，随机与定向各归其位。
- 每个场景可复现：场景名与 seed 记录在案，重跑结果一致。

## 适用边界

- **只做激励**：参考模型与比对逻辑 → `dv-checker`；覆盖率 bin 定义 → `dv-coverage`；环境骨架 → `dv-tb-env`。
- **用例跑失败要定位根因** → `dv-debug`，不要靠改激励「绕过」失败；改激励掩盖问题必须记录在案。
- **测试点本身还没定** → `dv-spec-plan`；没有测试点的场景是散弹，不能进回归。
- **要写断言** → `dv-assertion`。

## 前置条件

| 输入 | 说明 |
|---|---|
| `.dv-agent/plan/testpoint_matrix.csv` | 场景的来源，每条测试点都要有归属 |
| `.dv-agent/plan/coverage_model.md` | 决定随机范围要覆盖到哪些 bin |
| `tb/` 环境骨架 | sequencer 名、item 类型名、vif 字段名 |
| 协议规则 | 决定合法取值集合与错误注入方式 |

## 工作流程

1. **对齐接口**：确认 sequencer、item 类型、item 字段与 env 一致。判据：能写出「测试点 X → 场景 Y → sequencer Z → item 字段 W」的完整链条。
2. **搭 sequence 层次**：base sequence 放通用约束与工具 task；feature sequence 放某功能点的合法取值域；directed scenario 放一条具体场景；virtual sequence 编排多条子 sequence。判据：同一约束不重复出现在两个文件里。
3. **逐条映射测试点**：按 `references/scenario_map.md` 建映射表，每个 `planned` 测试点对应至少一个场景类。判据：矩阵里每条测试点都能在场景映射表里查到场景名。
4. **选约束写法**：能用 class constraint 的放 class 里；只在特定场景成立的用 `randomize() with` inline。判据：没有把条件写死成 `if` 分支去改随机变量。
5. **设计场景族**：按边界 / 错误 / 压力 / 复位四类补齐，每族至少覆盖「最坏值、典型值、极值」三点。判据：四类场景在场景库里各有独立场景类，不混在一条随机里。
6. **去重**：逐场景比对「变量取值域 + 时序形态 + 观测点」，确认不是同一场景换 seed。判据：任意两条场景的差异点写进场景映射表的 `distinguish_by` 字段。
7. **定可复现性**：给每个场景定 seed 策略并记录。判据：场景名 + seed 能唯一确定一次运行，映射表里有 `seed` 列。
8. **跑通并回填**：用 `dv-toolchain` 解析 `sim.compile` / `sim.run` 跑冒烟与场景抽样，把结果回填到矩阵 `status` 与 `evidence_ref`。判据：每条 `implemented` 的测试点都有 `evidence_ref` 或明确标注「待回归」。

## Done 判据

- [ ] 每条测试点在场景映射表里有唯一归属的场景名
- [ ] sequence 层次清晰：base 无场景逻辑，virtual sequence 不含约束
- [ ] 四类场景（边界/错误/压力/复位）各有独立场景类
- [ ] 任意两条场景在 `distinguish_by` 上有明确差异，无「同场景换 seed」
- [ ] 每个场景的 seed 策略已记录，重跑可复现
- [ ] 场景类命名与映射表命名一致，编译通过

## 输出格式

落盘：

```
tb/seq/
├── <block>_seq_pkg.sv          # package 汇总 include
├── <block>_base_seq.svh        # base sequence：通用约束 + 工具 task
├── <block>_feat_<feature>_seq.svh   # feature sequence：合法取值域
├── <block>_scn_<scenario>_seq.svh   # directed scenario：一条测试点一条
└── <block>_vseq_<scenario>.svh      # virtual sequence：编排
.dv-agent/plan/scenario_map.csv       # 测试点 ↔ 场景映射表
```

对话里给用户：新增场景数与分类分布、映射表路径、哪些测试点还没有场景（缺口清单）、可复现命令（场景名 + seed）、下一步交给 `dv-checker` 的期望值清单。

## 常见陷阱

1. 现象：几十条场景其实是同一条改 seed，覆盖率涨不上去 → 根因：随机范围没随场景变化 → 做法：给每条场景写 `distinguish_by`（取值域/时序形态/观测点），写不出来就删掉重做。
2. 现象：`randomize() with` 频繁 solve 失败 → 根因：inline 约束与 class constraint 互相矛盾 → 做法：把「恒定成立」的搬到 class constraint，inline 只写该场景独有的增量。
3. 现象：随机跑不到边界值 → 根因：合法域写得太宽，边界是概率事件 → 做法：边界值用 directed scenario 显式给值，不用纯随机。
4. 现象：场景与测试点对不上，说不清覆盖了什么 → 根因：先写激励再补测试点 → 做法：先有测试点 id，再写场景，映射表当场登记。
5. 现象：换个 seed 结论就变，回归不稳定 → 根因：seed 没记录、场景本身有竞态 → 做法：固定 seed 记录在映射表，场景内避免依赖竞态的写法。
6. 现象：错误注入后 DUT 卡死，后续场景全挂 → 根因：错误场景没给恢复路径 → 做法：错误场景后加一次正常事务作为恢复，并把它写成独立测试点。
7. 现象：sequence 里塞了协议检查逻辑 → 根因：激励与检查混在一起 → 做法：检查逻辑挪到 `dv-checker`，sequence 只负责产生激励。

## 参考

- `references/sequence_patterns.md`：base / feature / scenario / virtual sequence 代码模板与 item 字段写法——第 2~3 步前读。
- `references/constraint_patterns.md`：地址对齐、长度边界、背靠背、突发、错误注入建模等约束模式——第 4~5 步前读。
- `references/scenario_map.md`：测试点→场景映射表字段、命名规则、与 `testpoint_matrix.csv` 的关联——第 3、6、7 步前读。
