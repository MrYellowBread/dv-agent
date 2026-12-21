# 问题单管理

主控通过 `issue` 命令组操作当前项目的 `issues.db`。以下参数均为 JSON 对象。子任务只回传数据。主控负责记录用户确认、提交事务、调用已授权的宿主接口，以及重放跨库事件。

## 导入、查询与复核

- `import` 接收 `{"path":".dv-agent/issues/tickets.jsonl"}` 或 `{"source":"jira","records":[{"id":"A-1","title":"FIFO stall"}]}`。支持 UTF-8 CSV、TSV、JSON、JSONL、NDJSON。Excel 先转换成 CSV。禅道、Jira、GitLab 或 MCP 的数据由宿主按来源分批提供，去除凭据并保留原始引用。
- 复用随包安装的 `dv-issue-analysis` 离线归一化工具及项目 `.dv-agent/issues/config.json` 的字段映射。保留原文件和每次变更记录。按项目、来源与外部单号识别，同批次重复行取末行。检查 `inserted/updated/skipped/missing_id`。本地单号如 `12`，外部单号如 `jira:A-1`。
- `search` 支持 `ticket_id/source/external_id/status/case_id` 筛选和 `query` 空格分词检索，按命中词数排序，返回数量受 `limit` 及项目匹配预算约束。用 `draft_id` 单独取回草稿。用 `history` 加 `ticket_id` 或 `draft_id` 查事件。
- 归因、相似度分析和统计加载 `dv-issue-analysis`。`import` 加 `labels:true` 可将已有单号的 labels.jsonl 作为待核实标注。`review` 接收 `ticket_id` 和 `analysis`，后者包含 module、error_type、root_cause、responsibility、phase 等。人工复核后附 `reviewer` 和 `confirmed:true`。原单内容更新后需要重新复核。
- 仅在用户明确同意共享所选条目后调用 `share`，传入 `ticket_ids` 数组和 `confirmed:true`。先检查标签是否含项目敏感信息。导出只含单号和审核标签，保存在 `.dv-agent/issues/shared/`。其他项目用 `search` 加 `shared_path` 只读查询受信任的导出文件。文件自身无法证明发布者身份。

## G9 提单与恢复

1. 查已有问题单和关联错误。已有同一缺陷时从错误侧发起关联。`issue link` 幂等接收 `case_id,ticket_id`。单间关系用 `ticket_id,kind,target`，kind 取 duplicate 或 related。
2. `draft` 传入 source、case_id、可选 signature，以及 title、module、severity、impact、spec、steps、expected、actual、root_cause、rtl、evidence。evidence 为非空引用数组，steps 可用文字或数组。保存返回的 draft_id，缺项见 missing。补全后重新生成草稿。
3. 主控核实关联缺陷已确认并展示完整草稿。只有得到用户明确同意才能调用 `submit` 并传 `draft_id,confirmed:true`。提交时重新核对标题、根因、签名和关联，未决请求或已关联单阻止重复提交。疑似重复时逐单人工复核，确属不同问题才用 `differences` 提供单号到差异说明的映射。
4. 有可写接口时提供 `connector` 名称。事务成功后，宿主仅对 `request=create` 调用创建服务，将 request_id 作为幂等键。无接口时 `request=export` 返回待提交 JSON 文件路径。两者都保留 pending 状态。取得外部单号后用 `sync` 传 `request_id,external_id` 记录回执并关联错误。
5. 中断后再次 `submit` 返回 `request=lookup`，按原 request_id 查询外部结果。查到后补回执。只有确定未创建时才用 `sync` 传 `request_id,not_found:true,evidence`，再经原确认流程重试。查不到确切结果时保持 pending。

## G10 复测

`sync` 传 `ticket_id,status,fix_version,note` 记录平台变更。平台关闭时还需以下 retest 对象，分别证明修复已进入构建、原场景触发、检查有效、复测通过，并提供证据。

```json
{"ticket_id":"jira:A-1","status":"closed","fix_version":"r12","retest":{"in_build":true,"original_scenario":true,"checks_valid":true,"passed":true,"evidence":["retest.log#45"]}}
```

关联错误时，先执行 error retest。每个关联根因的最近一次复测均须通过，证据指纹仍有效，且复测实际构建版本与本次 fix_version 一致。证据不足时平台状态仍保留，本地状态为 pending_retest。问题复现后同步 reopened 并附新证据。主控通过持久化事件将本地状态和修复版本同步至已关联的回归错误。
