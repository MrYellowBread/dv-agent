# 槽位和本轮预算

用 `budget status` 查看 `session`、`limits`、`usage`、`available_usd`、`warning` 和 `stop`。用 `budget set` 传要修改的字段。下例列出默认值，`project configure` 则把这些字段放在 `limits` 内。

```json
{"agents":3,"simulations":1,"tasks":24,"runs":12,"analysis_rounds":3,"matches":5,"context_tokens":4000,"retries":1,"no_progress":2,"seconds":7200,"warning_usd":60,"max_usd":100,"reserve_usd":2}
```

- 每次 `task next` 传本项目可用的**总容量** `host_slots`，包含已占槽的本项目任务。上限取它和 agents 的较小值，manual 再限为 1。running、uncertain、canceling 都占槽。例如总容量 3、已有两项活动时仍传 3，最多补一项。传 0 暂停新派发。
- `usage.agents` 和 `usage.simulations` 统计当前占用。仿真同时占两类槽。相同 `resources` 名称互斥。宿主按真实工具、许可证和执行能力限制并发。
- tasks 和 runs 分别累计本轮全部派发次数与其中仿真次数，重派另计。runs 或 simulations 耗尽只阻挡仿真。retries 限基础设施重试，analysis_rounds 限单组分析轮次。matches、context_tokens 控制检索与上下文。
- 可用美元为 max_usd 减 spent_usd 和 reserved_usd。派发需足额正数预留。终报传非负 `cost_usd`、非负整数 `tokens`。缺成本按预留估算，计入 estimates。实际费用可能超出预留。到 warning_usd 提醒，到 max_usd 停派。
- seconds、tasks、no_progress 达限也会停派。done 且有新证据清零停滞次数。无新证据时传 `no_new_evidence:true`，与其他未完成的终报一样累计停滞，取消除外。用 `report trace` 传 `{"id":"full-rw"}` 核对历次租约与费用。

## 宿主的模型与费用管理

用户允许混合模型且宿主支持时，可将格式整理、批量导入和确定性报告交给低成本模型。规格歧义、根因复核、验证有效性和争议分析使用能胜任复杂判断的模型。按实际可选能力派发，保留模型名和调用编号到回报中。复核任务使用独立上下文。模型不可用时，先核对剩余额度再改派。

脚本只做派发前预留和回报后记账。宿主还需计入主控开销与在途请求，按估算上界预留余量，支持供应商硬限制时配合使用。已派出的作业由宿主处理超时、取消和费用核对。预算不足且仍有待办时保存检查点并说明差额。
