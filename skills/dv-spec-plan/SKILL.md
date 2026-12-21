---
name: dv-spec-plan
description: 把规格/需求/寄存器手册转成可执行的验证计划：拆原子功能点、判 ST/IT/BT/UT 层级、建测试点矩阵、映射覆盖点、列风险清单。触发场景：用户说"帮我写验证计划"或"从这个 spec 拆测试点"；拿到寄存器手册/协议文档要出 testpoint matrix；覆盖率模型上线前要做功能点双向追溯。
whenToUse: 需要从规格产出可追溯的测试点与覆盖点映射时使用；这是 dv-tb-env 之前必须冻结的一步。
metadata:
  stage: plan
  order: 2
  upstream: dv-agent
  downstream: dv-tb-env
---

# dv-spec-plan：规格到验证计划

## 目标

- 把规格/需求/寄存器手册拆成**原子功能点**，每个功能点可被一条测试点覆盖、可被一个 coverpoint 或断言采样。
- 按 ST/IT/BT/UT 判定每个功能点的验证层级，口径与 chip-verif-reviewer 的 `verify_levels.md` 一致。
- 产出双向可追溯的测试点矩阵与覆盖点映射，供 `dv-tb-env` / `dv-stimulus` 直接消费。

## 适用边界

- **只到计划为止**：本 skill 不写 UVM 代码、不跑仿真。搭环境 → `dv-tb-env`；写场景 → `dv-stimulus`；跑回归 → `dv-sim-regression`。
- **已有失败日志要定位根因** → `dv-debug`，不要回来重写计划。
- **只做协议条目逐条合规打分**（AXI/AHB checklist 评审） → `dv_reviewer`；本 skill 只负责把 checklist 转成本项目的测试点矩阵。
- **spec 语义本身有歧义** → 先向设计澄清并登记 `Blocked`，不要自己猜。

## 前置条件

| 输入 | 说明 |
|---|---|
| 规格 / 需求 / 寄存器手册 | 主输入；寄存器手册需能列出每个寄存器、位域、读写属性与复位值 |
| 接口协议文档 | 决定 IT 层测试点（AXI / AHB / APB ...） |
| 已有测试点（Excel/CSV） | 有就先对齐 id 与命名，避免重复造 |
| `.dv-agent/config.json` | 仅用于确认工具链可用性，不影响计划内容 |
| 外部知识 | `dv_reviewer` skill 的 `references/verify_levels.md`（层级口径）、`dv_reviewer` skill 的 `references/axi_checklist.md`（协议条目）；加载该 skill 取其资源基目录 |

## 工作流程

1. **圈定范围**：列本次覆盖的 block 与接口边界，写明不覆盖的部分。判据：vplan 首段有一句可读的「本次验证 XXX 的 YYY 功能，不含 ZZZ」。
2. **抽功能点**：按 `references/feature_extraction.md` 的五步法切原子功能点，每点必须写「可观测判据」。判据：每个功能点能填满描述模板全部字段，且判据落到可观测量。
3. **定层级**：用 verify_levels 的判断清单逐点判 ST/IT/BT/UT。判据：每个功能点有且只有一个层级，且能说出判定依据（如「涉及跨时钟域 → IT」）。
4. **建测试点矩阵**：按 `references/testpoint_matrix.md` 的字段写 `.dv-agent/plan/testpoint_matrix.csv`；一个功能点至少 1 条测试点，边界与错误路径单独成条。判据：`feature` 列无空值，每个 feature 至少被引用一次。
5. **映射覆盖点**：按 `references/coverage_mapping.md` 把功能点映到 coverpoint / cross / assert，写 `.dv-agent/plan/coverage_model.md`。判据：每个功能点有 `coverage_ref`，每个 coverpoint 有至少一个 feature 来源。
6. **列风险**：按 CDC / 复位 / 边界 / 错误路径 / 时序违例 / 不可观测 六类各扫一遍，风险清单进 vplan。判据：六类都有「存在/不存在」结论，不允许留空。
7. **对 dv_reviewer checklist 自检**：拿协议 checklist 条目逐条比对矩阵。判据：每条标 `Covered` / `NA(理由)` / `Gap(后续动作)`，不允许有裸 `Gap`。
8. **冻结与交接**：与用户确认层级与优先级口径，给矩阵标版本号。判据：vplan 写明矩阵版本与下游需要的接口定义清单。

## Done 判据

- [ ] 每个功能点都有唯一 id、层级、可观测判据、≥1 条测试点
- [ ] `testpoint_matrix.csv` 每行 9 个字段齐全，id 唯一且不复用
- [ ] 每个功能点至少映射一个 coverpoint 或断言；cross 不超过 3 维
- [ ] 风险清单六类全部有结论（判「无」也要写理由）
- [ ] checklist 比对后没有未处置的 `Gap`
- [ ] vplan.md 含范围、层级判定原则、风险清单、里程碑与外部依赖（谁提供 RTL / 接口定义）

## 输出格式

落盘（遵守 `.dv-agent/` 约定，不改用户既有 `tb/` 结构）：

```
.dv-agent/plan/vplan.md              # 范围 + 功能点 + 层级 + 风险 + 里程碑
.dv-agent/plan/testpoint_matrix.csv  # id,feature,level,scenario,stimulus,expected,status,coverage_ref,evidence_ref
.dv-agent/plan/coverage_model.md     # 功能点 ↔ coverpoint/assert 映射草稿
```

对话里给用户：功能点数量与层级分布、高风险项列表、spec 缺口（`Blocked` 项）、交给 `dv-tb-env` 的接口需求清单。不把整份矩阵粘进对话。

## 常见陷阱

1. 现象：feature 写成「模块功能正常」这类大颗粒 → 根因：把功能点当测试点写，无法追溯 → 做法：功能点必须是一个可判真假的行为，粒度对齐 verify_levels 的 BT 级示例。
2. 现象：只覆盖 happy path，错误码/超时/越界全缺 → 根因：只读 spec 正文没读「异常行为」章节 → 做法：抽功能点时强制扫「错误/异常/边界」小节，缺失即列待澄清项。
3. 现象：测试点没有 `coverage_ref`，末尾算不出覆盖率 → 根因：先写测试点后建覆盖模型 → 做法：先建功能点→coverpoint 映射，再由功能点派生测试点。
4. 现象：功能点写「CDC 正确」但不可观测 → 根因：CDC 现象要靠断言或多拍比对才看得见 → 做法：把可观测判据写成「同步器后数据 N 拍内稳定」这类可观测量，否则降级为待补断言项。
5. 现象：把协议 checklist 条目直接抄成测试点 → 根因：混淆 checklist 与本项目需求 → 做法：每条先判「本项目是否适用」，不适用写 `NA` + 理由。
6. 现象：同类功能点层级不一致 → 根因：层级判定靠感觉 → 做法：把 verify_levels 的判断清单抄进 vplan，逐点对照后再定级。
7. 现象：spec 里某寄存器没写行为，被默认「不需要验证」 → 根因：规格留白被静默跳过 → 做法：登记 `Blocked`，写清「需要谁回答什么」。

## 参考

- `references/feature_extraction.md`：抽功能点的五步法、粒度判据、功能点描述模板（含「可观测判据」字段）——第 2 步前读。
- `references/testpoint_matrix.md`：矩阵字段定义、status 取值约定、填写示例与规则——第 4 步前读。
- `references/coverage_mapping.md`：功能点↔coverpoint 映射步骤、映射表模板、映射缺失时的四类处理——第 5 步前读。
