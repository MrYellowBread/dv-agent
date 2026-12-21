# Sequence 模板

层次：`base`（通用约束与工具 task） → `feature`（某功能点的合法取值域） → `scenario`（一条测试点一个场景） → `virtual`（编排多条子 sequence）。

## item 字段写法

```systemverilog
class <iface>_xtn extends uvm_sequence_item;
    rand bit [31:0] addr;
    rand bit [31:0] data;
    rand bit [3:0]  strb;
    rand bit        is_write;
    rand int unsigned len;       // 传输拍数
    rand bit        err_inject;  // 错误注入开关
    // 非随机字段：由 driver/monitor 从线上回填
    bit [1:0] resp;
    bit       done;

    `uvm_object_utils_begin(<iface>_xtn)
        `uvm_field_int(addr, UVM_DEFAULT)
        `uvm_field_int(data, UVM_DEFAULT)
        `uvm_field_int(is_write, UVM_DEFAULT)
        `uvm_field_int(len, UVM_DEFAULT)
        `uvm_field_int(err_inject, UVM_DEFAULT)
    `uvm_object_utils_end
endclass
```

规则：`rand` 只加在激励侧要随机的字段；观测结果用非 `rand` 字段；协议上恒成立的约束写在 item 的 class constraint 里。

## base sequence

```systemverilog
class <block>_base_seq extends uvm_sequence#(<iface>_xtn);
    `uvm_object_utils(<block>_base_seq)
    rand bit [31:0] base_addr;

    constraint c_addr_space { base_addr inside {[32'h1000:32'h1FFF]}; }

    // 工具 task：造 item 并发出
    task send_one(int unsigned n = 1);
        foreach(n) begin
            req = <iface>_xtn::type_id::create("req");
            start_item(req);
            if(!req.randomize() with { addr == base_addr; })
                `uvm_error(get_type_name(), "randomize failed")
            finish_item(req);
        end
    endtask
endclass
```

base sequence 不放场景逻辑，只放「所有场景都成立」的约束与可复用 task。

## feature sequence

```systemverilog
class <block>_feat_burst_seq extends <block>_base_seq;
    `uvm_object_utils(<block>_feat_burst_seq)
    rand int unsigned burst_len;

    constraint c_len { burst_len inside {[1:16]}; }

    task body();
        send_one(4);
    endtask
endclass
```

feature sequence 表达「这一类功能点的合法取值域」，被多个 scenario 复用。

## directed scenario

```systemverilog
class <block>_scn_burst_max_len_seq extends <block>_feat_burst_seq;
    `uvm_object_utils(<block>_scn_burst_max_len_seq)

    task body();
        req = <iface>_xtn::type_id::create("req");
        start_item(req);
        assert(req.randomize() with {
            addr     == base_addr;
            len      == 16;          // 边界值显式给出，不靠随机命中
            is_write == 1'b1;
            strb     == 4'hF;
        }) else `uvm_error(get_type_name(), "randomize failed")
        finish_item(req);
    endtask
endclass
```

scenario 一条测试点一个类，用 `randomize() with` 固定该场景独有的取值；显式常量必须用 `==` 而不是 `<=`。

## virtual sequence

```systemverilog
class <block>_vseq_rw_stress extends uvm_sequence#(uvm_sequence_item);
    `uvm_object_utils(<block>_vseq_rw_stress)
    uvm_sequencer#(<iface>_xtn) m_seqr_h;

    task body();
        if(!$cast(m_seqr_h, m_sequencer))
            `uvm_fatal(get_full_name(), "virtual sequencer cast failed")

        burst_seq_h = <block>_scn_burst_max_len_seq::type_id::create("burst_seq_h");
        err_seq_h   = <block>_scn_slverr_seq::type_id::create("err_seq_h");
        rec_seq_h   = <block>_scn_recover_seq::type_id::create("rec_seq_h");

        burst_seq_h.start(m_seqr_h);
        err_seq_h.start(m_seqr_h);   // 错误场景
        rec_seq_h.start(m_seqr_h);   // 恢复场景：独立测试点
    endtask
endclass
```

virtual sequence 只编排顺序，不写约束；子 sequence 句柄从 virtual sequencer 逐级取，不跨层猜。

## 命名规则

| 类别 | 命名 | 示例 |
|---|---|---|
| base | `<block>_base_seq` | `uart_base_seq` |
| feature | `<block>_feat_<feature>_seq` | `uart_feat_burst_seq` |
| scenario | `<block>_scn_<scenario>_seq` | `uart_scn_burst_max_len_seq` |
| virtual | `<block>_vseq_<scenario>` | `uart_vseq_rw_stress` |

`<scenario>` 用小写下划线、语义自解释（`max_len`、`unaligned`、`slverr`、`reset_mid`）。

## 选择写法

| 情形 | 写法 |
|---|---|
| 所有场景都成立 | item 的 class constraint |
| 只该场景成立 | `randomize() with` inline |
| 恒定值 | inline 里 `==` 固定常量 |
| 取值子集 | inline 里 `inside {…}` |
| 场景之间有先后依赖 | virtual sequence 编排，不写在同一 sequence 内 |
