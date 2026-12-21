# 常用约束模式

## 地址对齐

```systemverilog
// 按传输宽度对齐：字节(1) 半字(2) 字(4)
constraint c_align_byte   { addr[1:0] == 2'b00; }
constraint c_align_half   { addr[0]   == 1'b0;  }
constraint c_align_word   { addr[1:0] == 2'b00; }

// 条件对齐：按 size 变
constraint c_align_by_size {
    if (size == BYTE)   addr[1:0] == 2'b00;
    if (size == HALF)   addr[0]   == 1'b0;
    if (size == WORD)   addr[1:0] == 2'b00;
}
```

非对齐访问单独开一条场景（`<block>_scn_unaligned_seq`），不要在随机里混。

## 长度边界

```systemverilog
rand int unsigned len;

constraint c_len_range { len inside {[1:16]}; }          // 合法域
constraint c_len_max    { len == 16; }                     // 边界场景（inline）
constraint c_len_min    { len == 1;  }                     // 最小场景（inline）
constraint c_len_not_max{ len != 16; }                     // 排除边界，留给边界场景
```

做法：class constraint 给合法域，边界场景用 inline 固定极值，避免用随机去「碰」边界。

## 背靠背（无空隙）

```systemverilog
// 连续发起，中间不留空闲周期
task body();
    for(int i = 0; i < 8; i++) begin
        req = <iface>_xtn::type_id::create("req");
        start_item(req);
        assert(req.randomize() with { addr == base_addr + i*4; }) else
            `uvm_error(get_type_name(), "randomize failed")
        finish_item(req);
    end
endtask
```

背靠背场景与普通随机场景分开建类：前者控制节拍，后者控制内容。

## 突发

```systemverilog
rand bit [7:0] burst_len;   // 拍数
rand bit [2:0] burst_size;  // 每拍字节数

constraint c_burst_legal {
    burst_len inside {[1:16]};
    burst_size inside {BYTE, HALF, WORD};
}

// 增量突发：地址逐拍递增
constraint c_incr_addr {
    if (burst_type == INCR)
        foreach (addr[i]) if (i != 0) addr[i] == addr[i-1] + (1 << burst_size);
}

// 回环突发：高位不变，低位回绕
constraint c_wrap_addr {
    if (burst_type == WRAP4)
        foreach (addr[i]) if (i != 0) begin
            addr[i][1:0] == addr[i-1][1:0] + 1;
            addr[i][31:2] == addr[i-1][31:2];
        end
}
```

突发类型、单/回环/边界规则以协议文档为准；上例只示范建模方式，字段名按实际协议改。

## 背靠背与边界组合（4KB 边界）

```systemverilog
constraint c_no_4k_cross {
    addr[11:0] + (burst_len << burst_size) <= 12'h1000;
}
```

边界场景显式构造「恰好跨 4KB 边界」的起始地址，单独一条测试点。

## 错误注入

两种建模，按错误来源选：

```systemverilog
// 方式一：错误由 DUT 侧返回（注入到从机/协议 checker），激励侧只标场景
rand bit err_inject;
constraint c_err_flag { err_inject == 1'b1; }

// 方式二：激励本身非法（非法地址、非法 burst type、非法 size）
rand bit [2:0] burst_type;
constraint c_illegal_burst {
    burst_type == 3'b111;   // 协议保留值
}
```

方式二更贴近真实：激励非法，期望 DUT 按 spec 返回 `SLVERR`/`DECERR`。错误场景后必须跟一条正常事务作为恢复路径，并单独登记测试点。

## 复位场景

```systemverilog
task body();
    // 传输中途拉复位
    req = <iface>_xtn::type_id::create("req");
    start_item(req);
    assert(req.randomize()) else `uvm_error(get_type_name(), "randomize failed")
    finish_item(req);

    vif.rst_n <= 0;
    repeat (5) @(vif.mdrv_cb);
    vif.rst_n <= 1;
endtask
```

复位建模要点：复位期间不产生新事务；复位后第一拍可能被 DUT 丢弃，用「N 拍后才发第一个事务」留裕量。

## 优先级与 `solve ... before`

```systemverilog
constraint c_prio {
    soft len == 4;
    soft addr == base_addr;
    solve len before addr;
}
```

要点：

- `soft` 表示该约束尽量满足而非必须；冲突时求解器可放弃它。
- `solve ... before` 只在多个约束互相竞争时用来定优先级，不要用它掩盖逻辑矛盾。
- 求解失败时用 `assert(req.randomize() with {…})` 捕获，失败即说明约束冲突，去掉一条而不是加重试。

## 冲突排查

| 现象 | 检查 |
|---|---|
| `randomize()` 返回 0 | inline 约束与 class constraint 是否互相矛盾（用 `randomize() with` 单独试 class 约束） |
| 结果总落在同一值 | 是否某条 `soft` 被别的高优先级约束压死 |
| 求解很慢 | `inside` 集合过大、`foreach` 层次过深 |
| 不同 seed 结果完全一样 | 约束把变量锁死了，检查是否有 `==` 写成了必成立条件 |
