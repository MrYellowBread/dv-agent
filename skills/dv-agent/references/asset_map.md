# 外部资产与分工

dv-agent 不重复造轮子：工具类交给已有仓库，知识类复用已有 skill，方法论留在自己身上。

| 资产 | 位置 | 负责什么 | dv-agent 怎么用 |
|---|---|---|---|
| xverif | github.com/BLANK2077/xverif | 7 个调试工具 + 统一 MCP 入口 + EDA runner | 波形/覆盖/断言/日志/位运算/命令执行的后端，见 `dv-toolchain` |
| xwave | github.com/BLANK2077/xwave | Synopsys NPI FSDB 波形 CLI | `wave.*` 后端之一 |
| xtrace | github.com/BLANK2077/xtrace | NPI 设计库信号追踪（driver/load） | `db.*` 后端之一 |
| dv_tools | github.com/mryellowbread/dv_tools | 日志分析、回归分析、SV 依赖分析（Python） | `log.*` 后端之一；回归失败分类直接用 `regression_analysis.py` |
| chip-verif-reviewer | 本地 `dv_reviewer` skill | 测试点分层评审（ST/IT/BT/UT）+ 协议 checklist | 阶段①做测试点自检时引用其 checklist；两者互补，本 skill 不重复实现评审细则 |
| UVM-Examples | 本地 `UVM-Examples-master` | AHB/APB/SPI/SHA3/bridge 的 UVM TB 实例 | 阶段②搭环境时当模板参考（命名、层次、agent 划分） |
| dv_reviewer/references | 本地 | axi_checklist.md、verify_levels.md | 阶段①③的测试点来源 |

## 分工原则

- **dv-agent 管流程与判据**：什么算完成、证据从哪来、下一步做什么。
- **工具管事实**：波形值、覆盖率、driver/load 一律交给后端工具查，不靠读源码猜。
- **skill references 管知识**：协议 checklist、常见坑、调试手法——写回对应 skill 的 `references/`。

## 组合使用示例

做一次失败调试（阶段⑧）时：

1. `dv-debug` 判定要查波形 → `dv-toolchain` 解析出 `wave.value` 的实际命令（按配置的波形后端）。
2. 先用 `log.*`（builtin 自带分析器，或 xloc / dv_tools）把长日志压到只剩错误上下文。
3. 再用 `wave.*` 取时间窗内的信号值与事务。
4. 需要知道「这个信号谁驱动」→ `db.*`。
5. 结论写进 `.dv-agent/evidence/<case>/`，报告里引用。

## 与 xverif 的 MCP 接入

`dv-toolchain` 的 `mcp-config` 命令从 `.dv-agent/config.json` 的 `mcp.servers` 生成 `.mcp.json` 片段。xverif-mcp 的典型配置（来自 xverif 手册）：

```json
{
  "mcpServers": {
    "xverif": {
      "type": "stdio",
      "command": "/path/to/conda/env/bin/python",
      "args": ["-m", "xverif_mcp.server"],
      "env": {
        "PYTHONPATH": "/path/to/xverif/xverif_mcp/src:/path/to/xverif",
        "XVERIF_HOME": "/path/to/xverif"
      }
    }
  }
}
```

wave-mcp 同理，server 名与 `.dv-agent/config.json` 里 `mcp.servers` 的键一致（默认 `wave-mcp`）。MCP server 未注册时，`dv-toolchain` 会把该后端标记为不可用并给降级提示。
