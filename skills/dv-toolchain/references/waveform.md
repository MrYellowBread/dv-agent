# 波形与设计库后端

占位符：`{sig}` 信号路径、`{time}` 时间点（`10ns`/`42us`）、`{b}`/`{e}` 时间窗起止、`{fsdb}` 波形文件、`{dbdir}` `.daidir` 设计数据库目录、`{sess}` session 名、`{list}` 信号列表名。

## xwave（Synopsys NPI FSDB 查询 CLI）

| 动作 | 命令 |
|---|---|
| 打开 | `tools/xwave-env open {fsdb} --name {sess}` |
| 查值 | `tools/xwave-env value {sig} {time} -s {sess}` |
| 列 scope | `tools/xwave-env scope {sig} -recursive -json -s {sess}` |
| 建列表 | `tools/xwave-env list new {list}` → `list add {sig} -l {list}` |
| 列表取值 | `tools/xwave-env list value {time} -l {list} -json` |
| 列表 diff | `tools/xwave-env list diff -l {list} -b {b} -e {e}` |
| 事务 | `tools/xwave-env txn axi -s {sess} -b {b} -e {e} -json`（`apb` 同理） |
| 握手事件 | `tools/xwave-env event valid_ready -s {sess} -b {b} -e {e} -json` |
| 信号跳变 | `tools/xwave-env changes {sig} -s {sess} -b {b} -e {e} -json` |
| 关闭 | `tools/xwave-env session kill {sess}` |

`{sess}` 也可换成 `--transport tcp --bind 127.0.0.1` 用于跨机。

## xdebug（xwave + xtrace 合并后的统一入口，JSON 协议）

所有动作走同一协议：stdin 传 JSON，加 `--json` 取机器可读输出。

```bash
printf '{"api_version":"xdebug.v1","action":"wave.value","target":{"session":"case_a"},"args":{"signal":"{sig}","time":"{time}"}}' | tools/xdebug --json -
```

| 动作 | action |
|---|---|
| 打开 FSDB | `session.open`（`args.fsdb`） |
| 查值 | `wave.value`（`args.signal`/`args.time`） |
| 列表取值 | `wave.list_value`（`args.time`/`args.list`） |
| 事务 | `txn.apb` / `txn.axi`（`args.time_start`/`args.time_end`） |
| 握手事件 | `event.valid_ready`（`args.signal`/`args.ready`） |
| driver | `trace.driver`（`args.signal`） |
| load | `trace.load`（`args.signal`） |

先执行 `printf '{"api_version":"xdebug.v1","action":"actions"}' | tools/xdebug --json -` 拿到完整 action 列表，比背命令可靠。

## wave-mcp（MCP 波形服务）

把波形查询做成 MCP 工具，agent 直接调用，不经 shell。

| 动作 | MCP 调用形式 |
|---|---|
| 打开 | `mcp:wave-mcp.wave_open(fsdb={fsdb}, session={sess})` |
| 查值 | `mcp:wave-mcp.wave_value(signal={sig}, time={time}, session={sess})` |
| 列 scope | `mcp:wave-mcp.wave_scope(path={sig}, recursive=true)` |
| 事务 | `mcp:wave-mcp.wave_txn(protocol="axi", session={sess}, begin={b}, end={e})` |
| 握手事件 | `mcp:wave-mcp.wave_event(signal={sig}, ready={ready})` |
| 跳变 | `mcp:wave-mcp.wave_changes(signal={sig}, begin={b}, end={e})` |

**工具名以服务端实际暴露为准**：调用前先列出该 server 的工具（DSH/Claude Code 里查看已注册的 MCP 工具列表），名称不一致时按语义就近匹配，并在报告里写明实际使用的工具名。配置在 `.dv-agent/config.json` 的 `mcp.servers` 与 `mcp.wave_tool_names`（可按动作覆盖默认名）。

## verdi（GUI）

Verdi 适合人工看波形，不是 agent 后端。若只有 Verdi：

- 用 `verdi -ssf` / `fsdb2vcd` 导出为 VCD，再用其它工具分析；或
- 把问题交回人工，agent 只给「看哪个 scope、哪个时间窗」的建议；
- 在报告中标注「该结论由人工 Verdi 确认」，不要假装是自动查询结果。

## 设计库（daidir）后端

xtrace 专查 `.daidir`：

| 动作 | 命令 |
|---|---|
| 打开 | `tools/xtrace-env session ensure -dbdir {dbdir} --name {sess}` |
| driver | `tools/xtrace-env driver {sig} -s {sess} -json` |
| load | `tools/xtrace-env load {sig} -s {sess} -json` |
| 信号搜索 | `tools/xtrace-env signal search "{sig}" -s {sess} -json` |
| 健康检查 | `tools/xtrace-env session doctor -s {sess} -json` |

`--dbdir` 必须指向 `*.daidir` 目录，不是 `simv` 可执行文件。

## 选择建议

| 场景 | 首选 | 备选 |
|---|---|---|
| 已知时间点查值 | xwave | wave-mcp |
| 找驱动源 / 负载 | xtrace / xdebug | 读 RTL 源码 + grep |
| 批量信号对比 | xwave list | wave-mcp |
| AXI/APB 事务解析 | xwave txn | wave-mcp |
| 本机无 Verdi 库 | wave-mcp | 读 FSDB→VCD 导出后的文本 |
