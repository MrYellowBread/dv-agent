# 常用 SVA 断言模板与语义说明写法

每条模板给出：适用场景、属性写法、语义说明（可直接粘进 `assertion_list.md`）、常见误用。

## 1. 握手：VALID 保持到握手成功

```systemverilog
// AXI 风格：VALID 拉高后必须保持到 VALID && READY 同拍成立
property p_valid_hold_until_ready;
  @(posedge clk) disable iff (rst)
    (valid && !ready) |=> valid;
endproperty
a_valid_hold : assert property (p_valid_hold_until_ready);
```

语义：任一时刻 `valid=1 && ready=0`，则下一拍 `valid` 必须仍为 1。

误用：用 `|->` 写会变成「同拍或下一拍」，与「保持」语义不等价；`valid` 在 `!ready` 期间被拉低属于协议违规。

## 2. 握手：负载在等待期保持稳定

```systemverilog
property p_payload_stable_while_wait;
  @(posedge clk) disable iff (rst)
    (valid && !ready) |=> $stable(data);
endproperty
a_payload_stable : assert property (p_payload_stable_while_wait);
```

语义：`valid=1 && ready=0` 时，下一拍 `data` 必须与当拍相同。

误用：只稳定 `data` 不稳定 `addr`/`last`/`id`；控制字段也要用 `$stable` 逐个列。

## 3. 顺序：地址必须先于数据

```systemverilog
property p_addr_before_data;
  @(posedge clk) disable iff (rst)
    $rose(data_valid) |-> $past(addr_valid);
endproperty
a_addr_before_data : assert property (p_addr_before_data);
```

语义：数据有效信号上升沿出现的那一拍，前一拍地址通道必须有效。

误用：`$past` 越过复位边界会取到 X；复位后第一拍建议用 `disable iff (rst || !$past(rst))` 排除。

## 4. 顺序：一次请求恰好一次完成

```systemverilog
property p_one_req_one_rsp;
  @(posedge clk) disable iff (rst)
    $rose(req) |-> ##[1:MAX_LATENCY] $rose(rsp);
endproperty
a_one_req_one_rsp : assert property (p_one_req_one_rsp);
```

语义：请求上升沿之后，在 1 到 `MAX_LATENCY` 拍内必须出现完成信号。

误用：`##[1:MAX_LATENCY]` 的上界取自设计文档而不是拍脑袋；上界太宽等于没查。

## 5. 稳定：输出只能在特定条件下变化

```systemverilog
property p_out_changes_only_when_allowed;
  @(posedge clk) disable iff (rst)
    !$stable(out) |-> (update_en && !stall);
endproperty
a_out_change_cond : assert property (p_out_changes_only_when_allowed);
```

语义：输出发生变化的那一拍，`update_en` 必须为 1 且 `stall` 为 0。

误用：`!$stable(out)` 在 `out` 含 X 时行为不定；先保证 `out` 复位后是确定值。

## 6. Onehot：互斥编码

```systemverilog
property p_arb_onehot;
  @(posedge clk) disable iff (rst)
    $onehot(grant);
endproperty
a_arb_onehot : assert property (p_arb_onehot);
```

语义：任一时刻 `grant` 中恰好一位为 1。

误用：`$onehot` 在全 0 时会失败，若协议允许「无主」需写成 `$onehot0`；先确认规范。

## 7. 无溢出：计数器不越界

```systemverilog
property p_counter_no_overflow;
  @(posedge clk) disable iff (rst)
    (count < MAX_COUNT) |-> count_next <= MAX_COUNT;
endproperty
a_counter_no_overflow : assert property (p_counter_no_overflow);
```

语义：计数未达上限时，下一拍的计数值不得超过上限。

误用：直接把 `count_next` 写成 `count + 1` 就复述了 DUT 逻辑，断言与 DUT 同错；应断言**上界不变量**而不是断言算式。

## 8. 状态机合法转移

```systemverilog
// 用一个合法的下一状态函数表描述允许的转移
function automatic logic fsm_next_ok(input logic cur, input logic nxt);
  case (cur)
    S_IDLE: fsm_next_ok = (nxt == S_IDLE) || (nxt == S_RUN);
    S_RUN : fsm_next_ok = (nxt == S_RUN)  || (nxt == S_DONE);
    S_DONE: fsm_next_ok = (nxt == S_DONE);
    default: fsm_next_ok = 1'b0;         // 非法状态
  endcase
endfunction

property p_fsm_legal_transition;
  @(posedge clk) disable iff (rst)
    fsm_next_ok(state, state_next);
endproperty
a_fsm_legal_transition : assert property (p_fsm_legal_transition);
```

语义：状态机的下一状态必须落在当前状态的合法转移集合内。

误用：把转移表写全等于复述 RTL；正确做法是**从设计文档的转移图**重建这份表，并在文档里标注来源章节。

## 语义说明的写法

`assertion_list.md` 里每条断言一行，格式固定：

| 字段 | 示例 |
|---|---|
| 名字 | `p_valid_hold_until_ready` |
| 粒度 | 协议属性 |
| 语义 | 「当 `valid=1` 且 `ready=0` 时，下一拍 `valid` 必须保持为 1，否则说明发起方在等待期间撤销了请求。」 |
| 规范来源 | 协议规范 §<章节> / 设计文档 §<条目> |
| 作用域 | `bind <module> <assert_mod> <assert_mod> (.*);` |
| 负向验证 | 已验证：人为拉低 `valid` 会触发失败 |

语义说明必须能被没读过代码的人判断对错；不写「应该保持稳定」这种无信息量的话。

## 通用检查

- [ ] 每条属性都有 `@(posedge clk)` 与 `disable iff`。
- [ ] 时序运算符选择与「同拍是否算」的要求一致。
- [ ] 断言的是不变量/规则，不是 DUT 的算式复述。
- [ ] 每条都做过负向验证。
