# UVM 骨架模板

风格贴近 `UVM-Examples-master` 的 apb2_uvm_tb / ahb2_uvm_tb：package 汇总 `.svh`，类名与文件名一致，`_h` 后缀表示句柄。下例省略各类的 `new()` 构造函数。

## 目录结构

```
tb/
├── top/tb_<block>_top.sv
├── if/<iface>_if.sv
├── env/<block>_env_pkg.sv        # package 汇总 include
├── env/<block>_env.svh
├── agent/<iface>_agent/          # agent/driver/monitor/sequencer/xtn
├── scoreboard/<block>_scoreboard.svh
├── seq/<block>_seq_pkg.sv
├── tb_<block>_pkg.sv
├── filelist.f
└── Makefile
```

## 命名表

| 对象 | 命名 | 示例 |
|---|---|---|
| env / agent | `uvm_<block>_env` / `<iface>_agent` | `uvm_uart_env` |
| driver / monitor / sequencer | `<iface>_driver` 等 | `uart_monitor` |
| 事务 / scoreboard / 参考模型 | `<iface>_xtn` / `<block>_scoreboard` / `<block>_ref_model` | `uart_xtn` |
| 顶层 / package / config | `tb_<block>_top` / `<block>_env_pkg` / `<block>_env_config` | `tb_uart_top` |

## env 骨架

```systemverilog
class uvm_<block>_env extends uvm_env;
    `uvm_component_utils(uvm_<block>_env)
    uvm_<block>_env_config m_env_cfg;
    <iface>_agent           m_<iface>_agent_h;
    <block>_scoreboard      m_scoreboard_h;

    function void build_phase(uvm_phase phase);
        if(!uvm_config_db#(uvm_<block>_env_config)::get(this, "", "env_config", m_env_cfg))
            `uvm_fatal(get_full_name(), "no env_config")
        m_<iface>_agent_h = <iface>_agent::type_id::create("m_<iface>_agent_h", this);
        m_scoreboard_h    = <block>_scoreboard::type_id::create("m_scoreboard_h", this);
    endfunction

    function void connect_phase(uvm_phase phase);
        m_<iface>_agent_h.agent_ap.connect(m_scoreboard_h.analysis_export);
    endfunction
endclass
```

## agent 骨架

```systemverilog
class <iface>_agent extends uvm_agent;
    `uvm_component_utils(<iface>_agent)
    <iface>_driver    m_driver_h;
    <iface>_monitor   m_monitor_h;
    <iface>_sequencer m_seqr_h;
    uvm_analysis_port#(<iface>_xtn) agent_ap;
    <iface>_agent_config   m_agent_cfg;
    uvm_active_passive_enum is_active;

    function void build_phase(uvm_phase phase);
        if(!uvm_config_db#(<iface>_agent_config)::get(this, "", "agent_config", m_agent_cfg))
            `uvm_fatal(get_full_name(), "no agent_config")
        is_active   = m_agent_cfg.is_active;
        m_monitor_h = <iface>_monitor::type_id::create("m_monitor_h", this);
        if(is_active == UVM_ACTIVE) begin
            m_driver_h = <iface>_driver::type_id::create("m_driver_h", this);
            m_seqr_h  = <iface>_sequencer::type_id::create("m_seqr_h", this);
        end
    endfunction

    function void connect_phase(uvm_phase phase);
        m_monitor_h.monitor_ap.connect(agent_ap);
        if(is_active == UVM_ACTIVE)
            m_driver_h.seq_item_port.connect(m_seqr_h.seq_item_export);
    endfunction
endclass
```

## scoreboard 骨架

```systemverilog
class <block>_scoreboard extends uvm_scoreboard;
    `uvm_component_utils(<block>_scoreboard)
    uvm_analysis_imp#(<iface>_xtn, <block>_scoreboard) analysis_export;
    <block>_ref_model m_ref_model_h;
    int unsigned num_actual;   // 收条数，与期望条数在 report_phase 比对

    function void write(<iface>_xtn tr);
        num_actual++;
        m_ref_model_h.update_expected(tr);
        if(!m_ref_model_h.compare(tr))
            `uvm_error("SB", $sformatf("mismatch on %s", tr.get_type_name()))
    endfunction
endclass
```

## 顶层与 package

```systemverilog
// top/tb_<block>_top.sv
module tb_<block>_top;
    import uvm_pkg::*;
    import tb_<block>_pkg::*;
    logic clk = 0;
    always #5 clk = ~clk;
    <iface>_if intf(clk);
    initial begin
        uvm_config_db#(virtual <iface>_if)::set(null, "*", "<iface>_if", intf);
        run_test();
    end
endmodule
```

package 汇总顺序：xtn → sequencer → driver → monitor → agent → scoreboard → env，`.svh` 只在 package 内 `include`，不进 filelist。

要点：一个接口一个 agent；env 里不写协议逻辑；active/passive 由 config 决定，driver 与 sequencer 只在 ACTIVE 时创建；事务类型全项目唯一一份；`mdrv_cb` 放驱动信号、`mmon_cb` 全 `input`，两者各配一个 modport（细则见 agent_patterns.md）。
