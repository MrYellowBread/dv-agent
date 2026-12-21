# 配置文件说明

配置路径优先级：`--config` 参数 > `$DV_AGENT_CONFIG` 环境变量 > `<cwd>/.dv-agent/config.json` > `<cwd>/../.dv-agent/config.json` > 内置默认。

## 字段

```json
{
  "project": {
    "name": "项目名",
    "root": "/proj/nic/work",
    "make_targets": {
      "sim.compile": "compile",
      "sim.run": "run",
      "sim.regression": "regression"
    },
    "file_list": "sim/filelist.f"
  },
  "simulator": "vcs",
  "waveform": "xwave",
  "tools": {
    "design": "xdebug",
    "coverage": "xcov",
    "log": "builtin",
    "bit": "xbit",
    "assertion": "xsva",
    "eda": "xeda-runner"
  },
  "paths": {
    "workdir": "sim",
    "simv": "sim/simv",
    "top": "tb_top",
    "test": "",
    "seed": "1",
    "wave": "sim/wave/waves.fsdb",
    "fsdb": "",
    "log": "sim/logs/sim.log",
    "log_dir": "sim/logs",
    "vdb": "sim/merged.vdb",
    "sess": "dv",
    "dv_tools_dir": "/path/to/dv_tools",
    "dv_tools_config": "/path/to/dv_tools/config.json"
  },
  "mcp": {
    "servers": {
      "wave-mcp": {
        "type": "stdio",
        "command": "/path/to/wave-mcp/bin/run",
        "args": []
      }
    }
  }
}
```

| 字段 | 说明 |
|---|---|
| `project.make_targets` | 项目 Makefile 中对应逻辑动作的 target 名。**存在时优先使用**，不再走仿真器原生命令。 |
| `simulator` | `vcs` / `xcelium` / `questa` / `iverilog` |
| `waveform` | `xwave` / `xdebug` / `wave-mcp` / `verdi` |
| `tools.design` | 设计库追踪后端：`xtrace` / `xdebug` |
| `tools.coverage` | 覆盖后端：`xcov`（无 xcov 时用降级：读 urg/vcover 文本报告） |
| `tools.log` | 日志后端：`builtin`（默认，随 skill 分发、永远可用）/ `xloc` / `dv_tools` |
| `tools.bit` | 位运算后端：`xbit` |
| `tools.assertion` | 断言后端：`xsva` |
| `tools.eda` | EDA 命令执行后端：`xeda-runner` |
| `paths.*` | 命令模板占位符的取值来源 |
| `mcp.servers` | MCP server 定义；`mcp-config` 命令据此生成 `.mcp.json` 片段 |

## 占位符

命令模板里的 `{xxx}` 会被 `paths` 中同名项替换；未提供则原样保留（便于人工补参）。

常用：`{top}` `{test}` `{seed}` `{wave}` `{fsdb}` `{log}` `{log_dir}` `{vdb}` `{simv}` `{sess}` `{file_list}` `{sig}` `{time}` `{b}` `{e}` `{list}` `{protocol}` `{plusargs}` `{dv_tools_dir}` `{dv_tools_config}`。

## 切换后端示例

```bash
# 波形改走 MCP 服务
python skills/dv-toolchain/scripts/dv_tool.py resolve --action wave.value --backend wave-mcp

# 仿真器切到 Xcelium
python skills/dv-toolchain/scripts/dv_tool.py resolve --action sim.run --backend xcelium
```

切换后端只改配置，不需要改任何 skill 正文。

## 校验配置是否生效

```bash
python skills/dv-toolchain/scripts/dv_tool.py doctor
```

输出里 `selected: true` 的后端是当前配置的默认后端，`available: false` 表示本机缺少该工具（此时按 `hint` 走降级路径）。
