# Scoreboard 结构模板与常见错误

## 骨架

打分板 = **入口（analysis imp）→ 期望队列 → 实际队列 → 比对 → 上报**。五段都要在，缺一段就容易出现「不报错」或「乱报错」。

```systemverilog
class <name>_scoreboard extends uvm_scoreboard;
  `uvm_component_utils(<name>_scoreboard)

  // 1) 入口
  uvm_analysis_export #(<exp_xtn>) exp_exp;   // 期望事务（driver/sequence 侧）
  uvm_analysis_export #(<act_xtn>) act_exp;   // 实际事务（monitor 侧）

  // 2) 队列
  protected <exp_xtn> exp_q[$];
  protected <act_xtn> act_q[$];
  protected int unsigned window_size = 8;      // 3) 窗口上限
  protected int unsigned timeout_cycles = 64;

  // 4) 比对上下文
  protected int unsigned match_cnt, mismatch_cnt;

  function void build_phase(uvm_phase phase);
    super.build_phase(phase);
    exp_exp = new("exp_exp", this);
    act_exp = new("act_exp", this);
  endfunction

  function void connect_phase(uvm_phase phase);
    super.connect_phase(phase);
    exp_exp.connect(exp_fifo.analysis_export);
    act_exp.connect(act_fifo.analysis_export);
  endfunction

  task run_phase(uvm_phase phase);
    forever begin
      // 5) 取期望 / 取实际，谁先到都行
      exp_fifo.get(exp_item); act_fifo.get(act_item);
      compare(exp_item, act_item);
    end
  endtask
```

## 比对函数写法

```systemverilog
  protected task compare(<exp_xtn> e, <act_xtn> a);
    if (e.addr != a.addr) begin
      `uvm_error("SB_ADDR_MISMATCH",
        $sformatf("chk=%s t=%0t expected=0x%0h actual=0x%0h",
                  "addr", $time, e.addr, a.addr))
      return;                       // 一错一条，不叠加
    end
    if (e.data != a.data) begin
      `uvm_error("SB_DATA_MISMATCH",
        $sformatf("chk=%s txn#%0d t=%0t expected=0x%0h actual=0x%0h",
                  "data", e.seq_id, $time, e.data, a.data))
      return;
    end
    match_cnt++;
  endtask
```

要点：

- 每条检查点一个独立 `uvm_error` id，id 里带条件，便于聚合。
- 消息固定四段：**检查点 / 事务序号 / 时间点 / 期望 vs 实际**。
- 一条 error 只报一个差异，先报先 `return`；一次列十条差异会淹没根因。

## 顺序与窗口策略

| 场景 | 策略 | 做法 |
|---|---|---|
| 单主单通道 | 严格 in-order | 直接 FIFO 顺序比对 |
| 同 ID 多通道（AXI） | 按 ID 分桶 + 桶内 in-order | `exp_q[id]` 关联数组 |
| 可乱序返回（AXI 不同 ID） | key 匹配 | 用 `id`/`tag` 做 hash key 查表，不按到达顺序 |
| DUT 有流水线延迟 | 滑动窗口 | 期望队列允许最多 N 条未匹配 |
| 吞吐未知 | 超时兜底 | 超过 `timeout_cycles` 无对应实际事务，报 `SB_MISSING_ACT` |

窗口大小的取法：从「DUT 允许的最大在途事务数」推，通常 = 最大 outstanding 数 + 1；先设小，误报多再放宽，并在文档里写清依据。

## 常见 6 个错误

1. **忘了接 analysis port**：export 建了但没 `connect`，打分板空跑，永远不报错。判据：反向自测时注入错误必须能被抓到。
2. **隐式 FIFO 顺序假设**：DUT 允许乱序返回却用单一队列按到达顺序比对 → 大量误报。做法：按 key 分桶。
3. **期望值来源是 DUT 翻译**：模型与 DUT 同源 → 一起错，比对必过。做法：来源审查（见 `reference_model.md`）。
4. **复位期事务入队**：复位前后事务混入期望队列 → 复位后首笔必错。做法：复位期不入队，或入队时打 `is_reset` 标记并豁免比对。
5. **窗口无限大**：期望只进不比对，队列无限增长 → 内存涨、报错滞后到仿真末尾。做法：设窗口上限并在超限时主动报错。
6. **比对函数吞掉异常**：`try/catch` 或 `return` 位置不对，第一个差异后仍继续访问已弹出的对象 → 出现难以定位的次生错误。做法：比对函数无状态、只读两份拷贝。

## 收尾检查

- [ ] 每个 `uvm_error` 的 id 唯一且稳定。
- [ ] 每条消息含期望值、实际值、时间点、检查点名。
- [ ] 队列有窗口上限与超时兜底。
- [ ] 复位期与恢复期行为已定义。
- [ ] 反向自测（注入错误）能抓到。
