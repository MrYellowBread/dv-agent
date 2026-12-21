# Agent 实现要点与常见错误

## driver 要点

1. 只在 `UVM_ACTIVE` 下创建，从 agent config 取 vif，不自己 `config_db` 查 vif。
2. 用 `mdrv_cb` 的 clocking block 驱动信号，输出用 `<=`（非阻塞）赋值，避免与 DUT 争用同一时刻。
3. 一次 `get_next_item(req)` 对应一次完整握手；拿到 item 后若字段不全要在 driver 内补默认值（`if (req.xxx === 0)`），不要假设 sequence 已填满。
4. 复位期间不驱动：检测到 reset 有效时清输出并等待释放。
5. 不用 `wait` 死等 DUT 的 `ready`，用带超时的等待或 `@(cb)` 轮询，避免 TB 挂死。

**最常见的 5 个错误**

| 现象 | 根因 | 正确做法 |
|---|---|---|
| 波形上驱动信号与 DUT 输出打架 | driver 用了 blocking 赋值 `=` | clocking block 输出用 `<=` |
| 事务字段与 monitor 采到的对不上 | driver 补默认值时改写了随机字段 | 补默认值只写「非随机」字段，随机字段保持原值 |
| 仿真挂死在等 ready | `wait(!ready)` 无超时 | 循环 `@(mdrv_cb)` + 计数器超时上报 |
| 复位后 driver 仍在拉 valid | 没处理复位 | 检测 reset 有效即清输出并等释放 |
| 跑长时间例 driver 不响应 | driver 阻塞在 `get_next_item` 又没超时 | 业务级超时由 sequence 侧控制，driver 保持纯粹 |

## monitor 要点

1. 采样用 `mmon_cb`，只用 clocking block 的 input，不驱动任何信号。
2. 一旦判定事务完成（握手成功），立刻 `write()` 到 `monitor_ap`；不要在 `end_of_simulation` 才汇总。
3. monitor 看到的字段是「线上真实值」，与 driver 的意图分开建模：响应码、实际时长、实际顺序都从线上采。
4. 复位期间不采事务（否则 scoreboard 会收到半截事务）。
5. 采不到的字段显式置默认值（如 `8'h00`），不要留 `X` 让 scoreboard 误判。

**最常见的 5 个错误**

| 现象 | 根因 | 正确做法 |
|---|---|---|
| scoreboard 收到的事务与 driver 发的字段不同 | monitor 用「期望值」而非「采样值」填字段 | 所有字段从 `mmon_cb` 采样 |
| monitor 与 driver 事务语义不一致 | 两处各定义一份事务类 | 全项目一份 `<iface>_xtn` |
| 复位期间多出一条空事务 | 复位没屏蔽 | 复位有效时清采集状态，释放后重新开始 |
| 采集到 `X` 值导致误报 | 未初始化字段 | 显式赋默认值 |
| monitor 端口没连，scoreboard 收不到 | env 里漏连 `agent_ap` | connect_phase 末尾逐条核对连接清单 |

## sequencer 要点

1. 类型参数与事务类型严格一致：`uvm_sequencer#(<iface>_xtn)`。
2. 提供 `uvm_declare_p_sequencer`（需要上层调度时），或在 virtual sequence 里用 `$cast` 拿到子 sequencer 句柄。
3. `uvm_component_utils` 注册；名字通常与 agent 一致，便于定位。
4. 复位/配置类 sequencer 单独成 agent，不与数据通路 sequencer 混。
5. 早期阶段不要在 sequencer 里写业务判断，它只负责派发。

**最常见的 5 个错误**

| 现象 | 根因 | 正确做法 |
|---|---|---|
| sequence start 报类型不匹配 | sequencer 的 item 类型与 sequence 的类型不同 | 两边都指向同一个 `<iface>_xtn` |
| `$cast` 失败 | 拿到的是错误层级的 sequencer 句柄 | 逐层从 env 取句柄，不跨层猜 |
| sequence 发不出去 | driver 与 sequencer 没连 | agent 的 connect_phase 里 `seq_item_port.connect(seq_item_export)` |
| sequencer 名字在不同 env 下不一致 | 靠字符串拼路径取句柄 | 用类型化成员句柄逐级传递 |
| 多个 sequencer 抢同一个 driver | agent 里建了两套连接 | 一个 agent 一套 driver/sequencer 配对 |

## 串起来检查

- [ ] driver / monitor / sequencer / scoreboard 共用同一事务类型
- [ ] 每个 `uvm_analysis_port` 都在 env 或 agent 内被连接
- [ ] driver 只驱动 clocking block 的 output，monitor 只读 input
- [ ] 复位路径在 driver 与 monitor 两侧都被处理
- [ ] passive 模式下 agent 能正常构建（不创建 driver/sequencer）
- [ ] 冒烟用例能收到期望条数事务
