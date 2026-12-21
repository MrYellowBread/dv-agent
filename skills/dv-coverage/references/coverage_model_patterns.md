# 覆盖模型代码模板与 bin 划分启发式

## 骨架模板

覆盖 subscriber 从 monitor 的 analysis port 取事务，覆盖采样只发生在事务边界。

```systemverilog
class <name>_coverage extends uvm_subscriber #(<xtn>);
  `uvm_component_utils(<name>_coverage)

  covergroup <name>_cg with function sample(<xtn> t);
    option.per_instance = 1;
    option.name         = "<name>_cg";

    // 1) 状态类 coverpoint：枚举/状态机状态
    CP_STATE : coverpoint t.state {
      bins idle     = {IDLE};
      bins run      = {RUN};
      bins done     = {DONE};
      illegal_bins bad = default;   // 出现未定义状态即报错
    }

    // 2) 协议字段类 coverpoint
    CP_BURST : coverpoint t.burst_type {
      bins fixed = {FIXED};
      bins incr  = {INCR};
      bins wrap  = {WRAP};
    }

    // 3) 边界值类 coverpoint：显式列边界，不靠等分
    CP_SIZE : coverpoint t.size {
      bins min    = {0};
      bins typical = {[1:15]};
      bins max    = {16};
      bins over   = {[17:$]};        // 超限 → 交给 checker 报错
    }
  endgroup

  function new(string name, uvm_component parent);
    super.new(name, this);
    <name>_cg = new();
  endfunction

  function void write(<xtn> t);
    <name>_cg.sample(t);              // 唯一采样点，事务边界
  endfunction
endclass
```

要点：

- `sample()` 只在 `write()` 里调用一次，不要在时钟循环里调。
- `option.per_instance = 1` 让每个实例独立统计；多实例 env 建议关掉，改用 `get_inst_coverage` 全局汇总。
- `illegal_bins ... = default` 是抓「枚举外的值」的低成本手段，命中直接 `uvm_error`。
- 采样对象用**事务句柄**而不是裸字段，字段多时用 `option.at_least` 控制收敛节奏。

## bin 划分启发式

### 按值域（适合数值字段）

- 切法：min / typical 区间 / max / 超范围，而不是均匀等分。
- 依据：spec 里写明的边界值。例：长度字段 spec 规定 1~16，bin 就是 `{1}`、`{[2:15]}`、`{16}`、`{[17:$]}`。
- 反例：把 32 位数据字段切成 8 个等分 bin —— 没有语义，只是把一个 hole 变成八个 hole。

### 按状态机状态（适合控制类字段）

- 一个状态一个 bin；`illegal_bins` 收未定义状态。
- 若关心状态**转移**，不要用 coverpoint 表达（coverpoint 只看取值分布），改为写断言或在 monitor 里统计转移矩阵再决定要不要做成 cross。

### 按协议字段取值（适合枚举型控制信号）

- 按协议枚举值一一对应：`FIXED/INCR/WRAP`、`OKAY/SLVERR/DECERR`。
- 错误码类字段要保证每个码都有机会被激励到；打不到的错误码说明缺少错误注入场景。

### 按条件组合（适合多信号但不想建 cross）

- 用一个合成表达式做 coverpoint：`coverpoint (t.valid && t.ready)`。
- 优点：1 维而非 cross，代价：无法区分「valid=1,ready=0」与「valid=0,ready=1」这两种不同语义。
- 判据：组合语义单一时用 coverpoint；两种以上正交维度才升级成 cross。

## 三层覆盖率的落点

| 层 | 在代码里怎么做 | 判据 |
|---|---|---|
| 功能覆盖 | TB 里手写 covergroup | 每个功能点有 coverpoint |
| 代码覆盖 | 由工具从 RTL 自动采集（用 `dv-toolchain` 解析 `cov.metrics`） | 行/分支/FSM 状态有基线 |
| 断言覆盖 | 断言加 `cover property`（写法见 `dv-assertion` skill 的 `references/assertion_coverage.md`） | 每条协议规则有命中次数 |

三者分开记账：不要把代码覆盖率高当成功能验证充分。

## 建模顺序

1. 从功能点清单出发，先写 coverpoint 名字与功能点的对应关系表。
2. 再定 bin 划分（每条写理由）。
3. 再决定哪些点需要 cross（走 `cross_policy.md` 判据）。
4. 最后写代码，代码与映射表逐行对齐。

先写表再写码，可以避免出现「代码里有一堆 coverpoint，但没人知道对应哪个功能点」。
