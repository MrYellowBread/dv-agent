---
name: dv-tb-env
description: 搭建可编译可运行的 UVM 验证环境：定层次与命名规范、建 env/agent/scoreboard 骨架、接 config_db 与 virtual interface、组织 filelist 与 Makefile、跑通冒烟用例。触发场景：用户说"搭一个 UVM 环境/UVC"；RTL 与验证计划就绪要落成 tb 目录；环境编译报错、agent 分析端口没接上、冒烟用例跑不起来。
whenToUse: 验证计划已冻结、RTL 与接口定义就绪，需要把骨架变成能编译能跑冒烟的 UVM 环境时使用。
metadata:
  stage: env
  order: 3
  upstream: dv-spec-plan
  downstream: dv-stimulus
---

# dv-tb-env：UVM 验证环境搭建

## 目标

- 按统一命名与层次搭出 env → agent → driver/monitor/sequencer 的骨架，职责边界清晰、可交接。
- 用 `config_db` + 对象工厂把可变项（vif、active/passive、覆盖率开关）从代码里解耦。
- 交付可编译、可跑、能采到事务的最小闭环：`filelist.f` + `Makefile` + 一个冒烟用例。

## 适用边界

- **只搭骨架**：本 skill 不写业务场景与复杂约束，激励交给 `dv-stimulus`；scoreboard 的比对逻辑与参考模型交给 `dv-checker`。
- **已有用例失败要定位根因** → `dv-debug`；不要在环境里加临时补丁绕过失败。
- **要设计验证策略、定测试点** → `dv-spec-plan`；环境搭建不替代计划。
- **RTL 接口定义缺失或会变** → 先要接口定义与 modport 约定，否则 env 无法稳定；把缺口登记在环境设计说明里。

## 前置条件

| 输入 | 说明 |
|---|---|
| `.dv-agent/plan/vplan.md` + `testpoint_matrix.csv` | 决定 agent 划分（有哪些接口、active 还是 passive） |
| RTL 源码与顶层模块名 | filelist 的 `RTL` 列表来源 |
| 接口定义（信号名、时钟、复位、握手） | 决定 virtual interface 与 clocking block 的接法 |
| 现有 `tb/`、`Makefile`、`sim/` 目录 | 先探查，复用已有结构，不重复造 |
| 工具链 | 用 `dv-toolchain` 解析 `sim.compile` / `sim.run` / `sim.wave`，不写死仿真器命令 |

## 工作流程

1. **探查现状**：列已有 tb 目录、Makefile target、filelist、接口文件。判据：写下一份「复用清单 + 新建清单」，确认不与既有结构冲突。
2. **定层次与命名**：按 `references/uvm_skeleton.md` 的命名表定 `uvm_<block>_env` / `<iface>_agent` / `<block>_scoreboard` / `tb_<block>_top`。判据：类名、文件名、instance 名三者命名规则一致，无同义词混用。
3. **划 agent 职责**：每个物理接口一个 agent，agent 内只含 driver/monitor/sequencer，不塞业务逻辑。判据：能在图上回答「这行代码属于哪个 agent」；active/passive 由 config 决定。
4. **建骨架代码**：env / agent / driver / monitor / sequencer / scoreboard 模板落到 `tb/`。判据：每个类有 `uvm_component_utils`/`uvm_object_utils` 注册，类型参数与事务类型一致。
5. **接 config_db 与工厂**：test 层创建 config 对象，env 层用 `::type_id::create` 造子 config 并按路径 `set`。判据：env 里没有硬编码字符串路径，test 换 vif 不改 env 代码。
6. **接 virtual interface 与 clocking block**：顶层实例化 interface，`config_db` 传下去，driver/monitor 用各自 modport 的 clocking block。判据：驱动信号只出现在 driver 的 clocking block 输出列表，采样信号只出现在 monitor 的输入列表。
7. **组织 filelist 与 Makefile**：按 `references/makefile.md` 写 `filelist.f` 与 `Makefile` 的 compile / run / regression 目标。判据：`sim.compile` 解析出的命令能一次编译通过。
8. **写冒烟用例**：一个 `smoke_test`，只发最少事务、monitor 采到即通过。判据：`sim.run` 跑完不挂、scoreboard 收到期望数量事务、日志有结束标记。
9. **记录环境设计说明**：把 agent 划分、接口需求、复用清单写进 `.dv-agent/plan/env_design.md`。判据：下游 `dv-stimulus` 不用再问「sequencer 在哪、item 类型叫什么」。

## Done 判据

- [ ] `filelist.f` + `Makefile` 齐备，`sim.compile` 解析命令编译通过
- [ ] `sim.run` 跑 `smoke_test` 不挂，日志出现正常结束标记
- [ ] monitor 能采到事务，scoreboard 收到期望条数
- [ ] env 无硬编码路径，test 换 vif / active 模式不用改 env 代码
- [ ] analysis port 全部连上（顶层打印的 topology 里无悬空 port）
- [ ] 命名与层次符合约定，无同义命名并存
- [ ] `.dv-agent/plan/env_design.md` 已写明 agent 划分与接口需求

## 输出格式

落盘（代码进项目 `tb/`，说明进 `.dv-agent/`，不改用户既有 `sim/` 结构）：

```
tb/
├── top/tb_<block>_top.sv        # 顶层：时钟、interface 实例、config_db 注入、run_test()
├── if/<iface>_if.sv              # interface + clocking block + modport
├── env/<block>_env_pkg.sv        # package 汇总 include
├── env/<block>_env.svh
├── agent/<iface>_agent/<iface>_agent.svh
├── agent/<iface>_agent/<iface>_driver.svh
├── agent/<iface>_agent/<iface>_monitor.svh
├── agent/<iface>_agent/<iface>_sequencer.svh
├── agent/<iface>_agent/<iface>_xtn.svh
├── scoreboard/<block>_scoreboard.svh
├── seq/<block>_smoke_seq.svh     # 冒烟用例
├── tb_<block>_pkg.sv
├── filelist.f
└── Makefile
.dv-agent/plan/env_design.md      # agent 划分、接口需求、复用清单
```

对话里给用户：目录结构、class 清单与职责一句话、冒烟结果、编译/运行的实际命令（由 `dv-toolchain` 解析得到）、下一步交给 `dv-stimulus` 的 sequencer 与 item 类型名。

## 常见陷阱

1. 现象：monitor 与 driver 各写一套事务语义，比对永远对不上 → 根因：同一接口两处定义字段 → 做法：事务类型只允许一份（`<iface>_xtn.svh`），driver 造 item、monitor 造 item，用同一类型。
2. 现象：analysis port 忘了连，scoreboard 永远收不到事务 → 根因：agent 内连了 monitor→agent，但 env 里没连 agent→scoreboard → 做法：connect_phase 末尾逐条对照连接清单，或用 topology 打印核对。
3. 现象：换 vif / 换 active 模式要改 env 代码 → 根因：env 里硬编码 `uvm_config_db` 路径与字符串 → 做法：路径统一用 `"<agent>*"` 通配，vif 从 config 对象取。
4. 现象：驱动信号在 monitor 里也被赋值 → 根因：driver 与 monitor 共用一个 clocking block → 做法：拆 `mdrv_cb` / `mmon_cb` 两套 clocking block 与 modport。
5. 现象：filelist 漏包，编译报找不到类 → 根因：只 include 了 svh 没 include pkg，或 pkg 顺序颠倒 → 做法：package 文件放在 filelist 最前，`.svh` 只在 package 内 include。
6. 现象：冒烟用例跑起来没有事务 → 根因：sequence 没 start，或 sequencer 与 sequence 的 item 类型不匹配 → 做法：冒烟用例固定「造 1 个 item → start_item/finish_item → 断言收到」。
7. 现象：环境一上来就写复杂 stimulus → 根因：跳过冒烟直接上随机 → 做法：先空跑冒烟，确认事务通路，再交给 `dv-stimulus` 加随机。

## 参考

- `references/uvm_skeleton.md`：目录结构、命名表、env/agent/scoreboard 骨架模板——第 2~4 步前读。
- `references/agent_patterns.md`：driver/monitor/sequencer 实现要点与各自最常见的 5 个错误——第 4~6 步前读。
- `references/makefile.md`：`Makefile` + `filelist.f` 模板、TEST/SEED/WAVE 变量约定、与 `dv-toolchain` 逻辑动作的对应关系——第 7 步前读。
