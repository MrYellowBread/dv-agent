# Bind 写法、复位处理与参数化适配

## Bind 作用域选择

| 挂载对象 | 适用 | 优点 | 风险 |
|---|---|---|---|
| DUT 本体模块 | 检查内部信号/状态机 | 能看到端口之外的信号 | 需要知道内部层次名，RTL 改动易失效 |
| DUT 顶层接口 | 只用端口信号即可表达的属性 | 与内部实现解耦，最稳 | 表达力受限 |
| TB wrapper | 端口 + TB 侧可见量 | 可引用 TB 侧变量 | 不是「贴着 DUT 内部」 |

选择原则：**属性只需要端口信号就挂接口；需要内部信号才挂 DUT 本体**。优先选解耦的那个。

## 三种 bind 写法

### 1) 端口一一映射（最稳）

```systemverilog
bind <dut_module> <assert_module> <assert_module> (
  .clk   (clk),
  .rst   (rst),
  .valid (valid),
  .ready (ready)
);
```

断言模块端口顺序与名字都不敏感，最不容易被 RTL 改动打断。

### 2) 名字匹配 `.*`（简洁但脆）

```systemverilog
bind <dut_module> <assert_module> <assert_module> (.*);
```

要求断言模块端口名与 DUT 里对应信号名完全一致。**只在信号很少且名字规范时用**；RTL 改个信号名，断言编译直接失败。

### 3) 挂接口模块

```systemverilog
bind <bus_if> <assert_module> <assert_module> (.*);
```

适合所有断言都基于接口信号的场景。注意接口本身是 TB 侧对象，bind 到接口等于把断言放在 TB 里，贴近程度低。

## 复位与初始化期处理

### 基本形态

```systemverilog
@(posedge clk) disable iff (rst)
```

`disable iff` 是**异步求值**：复位一拉高，正在等待的属性立即失效，不需要等时钟。

### 三个常见的复位期问题

1. **缺 `disable iff`** → 复位一拉低就冒失败。
   做法：所有属性第一行统一写 `disable iff (rst)`，并把它列为代码评审项。

2. **复位后第一拍 `$past` 取到复位前的 X**
   做法：对用到 `$past` 的属性加上一拍前置条件：

   ```systemverilog
   @(posedge clk) disable iff (rst)
     !$past(rst) |-> ($past(data_valid) |-> 1'b1);
   ```

3. **初始化期状态未定义**
   复位释放到模块进入合法状态之间，寄存器仍是 X，断言会误报。
   做法三选一：
   - 用 `until` 表达「等状态合法后再检查」：`disable iff (rst) (state == S_IDLE)[*1:$] |-> ...`；
   - 增加一个 `init_done` 内部标志，`disable iff (rst || !init_done)`；
   - 规定「复位后必须先做一次初始化序列」，用断言强制该序列。

### 复位信号本身的选择

| 复位类型 | 断言里怎么写 | 注意 |
|---|---|---|
| 同步复位 | `disable iff (rst)` | 在 posedge 采样即可 |
| 异步复位 | `disable iff (rst)` | `disable iff` 本身就是异步语义，可直接用 |
| 多级复位 | `disable iff (rst_n == 1'b0)` 或按有效电平写 | 别把有效电平写反，否则等于没 disable |

**用 `disable iff` 而不是 `disable iff (!rst)`**：后者在复位有效时会禁用、有效时反而检查，等于反了。

## 参数化 DUT 的适配

DUT 常带 `parameter`（数据宽度、深度、通道数）。断言里的常量不能写死。

```systemverilog
module <name>_assertions #(
  parameter int DATA_W = 32,
  parameter int DEPTH  = 16
) (
  input logic             clk,
  input logic             rst,
  input logic [DATA_W-1:0] data
);
  // 断言里一律用参数，不用字面量
  localparam logic [DATA_W-1:0] MAX_VAL = {DATA_W{1'b1}};
endmodule
```

绑定时把 DUT 的参数传进去：

```systemverilog
bind <dut_module> <name>_assertions #(
  .DATA_W (DATA_W),
  .DEPTH  (DEPTH)
) <name>_assertions (.*);
```

要点：

- 断言模块的 parameter 列表**顺序与默认值**要和 DUT 对齐，避免漏传导致隐式不匹配。
- 断言里所有宽度相关常量都用参数或 `localparam` 推导，禁止写 `32'hFFFF` 这类字面量。
- 一份断言模块要覆盖多组配置时，用 `generate` + `if` 生成不同参数下的属性，或把参数作为 assert 实例的实参。

## 清单与自检

`assertion_list.md` 里每条断言要记录：

| 字段 | 说明 |
|---|---|
| 属性名 | 唯一 |
| 粒度 | 安全 / 协议 / 顺序 |
| 语义说明 | 一句话，可被独立判断 |
| 规范来源 | 文档章节号 |
| 绑定对象 | 被 bind 的模块/接口名 + 端口映射 |
| 参数 | 用到的 DUT 参数 |
| 复位处理 | `disable iff` 条件与初始化期策略 |
| 负向验证 | 是否证明过会失败 |

自检：

- [ ] 所有属性都有 `disable iff`，且有效电平方向正确。
- [ ] 用到 `$past` 的属性处理了复位后首拍。
- [ ] 断言里没有写死的位宽/深度字面量。
- [ ] bind 的端口映射与 DUT 参数逐项核对过。
- [ ] 全部属性在冒烟里编译通过且不误报。
