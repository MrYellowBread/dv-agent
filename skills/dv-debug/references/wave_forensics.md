# 波形取证手册

## 按症状选动作

| 症状 | 首选动作 | 补充动作 |
|---|---|---|
| 握手不成立（valid 一直拉高、ready 没来） | `wave.event`（valid_ready 检测） | `wave.changes` 看 ready 何时变、`wave.value` 看具体时刻 |
| 读到的数据不对 | `wave.list` 批量取值 + `bit.eval` 复算 | `wave.value` 单点核对、`db.driver` 追数据来源 |
| 地址/偏移不对 | `wave.txn`（axi/apb） | `wave.list` 对比期望地址序列 |
| 信号完全没动 | `wave.changes` | `wave.value` 查该时刻是否为 Z/X、`db.load` 看谁该驱动它 |
| 时序违例（setup/hold 不满足） | `wave.changes` 看沿间隔 | 读 RTL 约束与实际延迟 |
| 计数器/状态机不对 | `wave.list` 连续采样 | `wave.changes` 找跳变点、`db.driver` 看状态机逻辑 |
| 断言触发 | `wave.value` 查断言涉及的两三个信号 | `wave.list` 看窗口内序列 |

## 时间窗怎么取

1. 以日志里**首个错误时间点**为中心。
2. 窗口宽度按协议定：单拍握手取 ±2~3 个事务；包级事务取整包长度。
3. 波形与日志时间基准可能不同（单位、参考时刻），先用同一个特征点对齐（例如复位释放时刻、第一个事务起始），对齐后再取窗。
4. 窗口过宽会被噪声淹没，过窄会漏掉前置条件——先粗后细。

## 批量对比法

一次只查一个信号效率极低。建列表批量取值：

```bash
xwave-env list new dbg0
xwave-env list add top.u_dut.valid  -l dbg0
xwave-env list add top.u_dut.ready  -l dbg0
xwave-env list add top.u_dut.addr   -l dbg0
xwave-env list value 42us -l dbg0 -json
```

再用 `wave.list` 的 diff 能力对比窗口两端，快速看出「哪几个信号在窗口内变了、变成了什么」。

## 位运算复算

数据比对出错时，先确认「期望值本身算得对不对」——用 `bit.eval` 按 SV 语义复算，不要心算：

```bash
xbit eval "rx_data[7:0] == expected" --var rx_data=8'hA5 --var expected=8'hA5
xbit slice "32'hdeadbeef" 15 8
xbit conv "8'shff"          # 有符号字面量
```

SV 语义要点：有符号扩展、位宽截断、`4'sb1111` 是 -1 而不是 15、X/Z 参与比较结果为 X。

## 找信号是谁在驱动

```bash
xtrace-env driver top.u_dut.req -s <sess> -json
xtrace-env load   top.u_dut.req -s <sess> -json
```

拿到 RTL 文件与行号后直接读源码确认；连续赋值、过程赋值、接口成员引用的 driver 都能追。

## 何时不该用波形

- 失败在编译/链接阶段 → 没有波形可看。
- 期望值本身算错 → 先修期望值，波形只会误导。
- 用例根本没跑到 DUT（激励没发出去）→ 看激励与 sequencer，不是 DUT 内部。

## 记录格式

`wave.txt` 每次取证写清：session 与波形文件路径、查询动作与完整命令、时间窗、关键信号的取值序列、观测结论。只贴关键几行，不整段贴波形导出。
