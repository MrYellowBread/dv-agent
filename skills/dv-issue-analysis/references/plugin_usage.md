# 插件用法与降级流程

插件 `@local/dv-issue-analysis` 把本 skill 的机械部分（入库、检索、统计、时间线计算、语料维护）做成模型可调用的工具，把判断部分留给模型。

## 安装

插件是 DSH bundle，**不随 skill 自动安装**。在仓库根执行安装后，需在 DSH 的 **Plugins** 面板确认该行为启用。

```bash
# 由 DSH 的插件管理器安装（不要手改 profile 目录）
plugin_manager install_bundle  target=D:\dv\dv-agent\plugins\dv-issue-analysis
```

安装后请在**新会话**里验证工具（客户端界面改动需刷新页面；替换已安装包需重启）。

## 工具清单

| 工具 | 关键参数 | 返回要点 |
|---|---|---|
| `issue_ingest` | `source(local\|jira\|zentao\|gitlab)`, `paths?`, `project_key?`, `since?`, `until?`, `limit?` | 入库/更新/跳过/疑似重复数、字段缺失告警、落盘路径 |
| `issue_evidence` | `ticket_id` | 字段摘要、线索命中（片段+位置）、时间与版本线索、原始记录引用 |
| `issue_similar` | `ticket_id`, `k?=5` | 相似单：标题、相似度、其四维标签、命中片段、标签来源（confirmed/model） |
| `issue_label_write` | `ticket_id`, `module?`, `error_type?`, `root_cause?`, `responsibility?`, `phase?`, `phase_time?`, `confidence{...}`, `evidence[]` | 写入条数、语料新增标签、字段缺失告警 |
| `issue_label_confirm` | `ticket_id`, `module?`, `error_type?`, `root_cause?`, `responsibility?`, `phase?`, `note?`, `review_by?` | 改动字段清单（算改写率用）、状态变更 |
| `issue_phase_locate` | `ticket_ids?` 或 `since?`/`until?` | 每单：阶段、阶段内天数、距里程碑、置信度、证据、冲突候选 |
| `issue_aggregate` | `dimension(module\|error_type\|root_cause\|responsibility\|phase)`, `top_n?=20`, `filters?`, `confirmed_only?` | 分布计数与占比、Top-N、其余桶、统计口径 |
| `issue_calibration` | `dimension?`, `min_samples?=3` | 各标签样本数、纯度、改写率、待复核数、整改建议 |
| `issue_timeline` | `op(list\|set\|validate)`, `entries?` | 读/写/校验时间线；校验报告区间重叠、空档、日期格式、未匹配数 |

所有工具输出都有界：Top-N 之外给「其余」计数，长文本截断并标注，提供再取方式。

## 凭据

在线源凭据**只从环境变量读**：

| provider | 环境变量 |
|---|---|
| jira | `DSH_ISSUE_JIRA_TOKEN`（或 `DSH_ISSUE_TOKEN`） |
| zentao | `DSH_ISSUE_ZENTAO_TOKEN` |
| gitlab | `DSH_ISSUE_GITLAB_TOKEN` |

- 工具返回值、日志、缓存文件**都不写凭据**。
- 未配置凭据时 `issue_ingest` 返回 `该源未配置凭据`，其余工具仍可用（本地数据链路不依赖网络）。
- 凭据缺失时不要改用「猜的默认账号」或把 token 写进 `config.json`。

## 配置

`.dv-agent/issues/config.json`：

```json
{
  "provider": "jira",
  "jira": { "base_url": "https://jira.example.com", "project_key": "PROJ", "jql": "type = Bug ORDER BY created" },
  "field_map": { "local": { "module_raw": ["模块", "所属模块"] } },
  "similarity": { "min_score": 0.35, "cluster_threshold": 0.75 },
  "limits": { "max_ingest": 5000, "max_page_size": 100 }
}
```

- 配置**不含凭据**。
- 插件行 `config`（`cordis.patch.yml`）作为覆盖项，优先级高于工作区配置。
- 配置非法时工具返回可执行的错误提示，不静默用默认值。

## 插件不可用时的降级流程

插件未安装、工具报错或凭据缺失时，**不伪造**工具能力：

1. **入库**：用本 skill 的 `scripts/issue_tool.py` 离线归一化（只依赖标准库）。
   ```bash
   python <skill_dir>/scripts/issue_tool.py ingest --input <文件.csv> --out .dv-agent/issues/tickets.jsonl
   python <skill_dir>/scripts/issue_tool.py report --tickets .dv-agent/issues/tickets.jsonl --labels .dv-agent/issues/labels.jsonl --out .dv-agent/issues/reports
   ```
2. **证据与相似检索**：由模型按 `references/labeling_rules.md` 人工比对语料（`labels.jsonl` 中 confirmed 行），结论里注明「人工判定，未经插件检索」。
3. **阶段定位**：按 `references/phase_dating.md` 手工查 `timeline.csv`，用 `issue_tool.py timeline` 子命令做区间校验。
4. **统计**：`issue_tool.py report` 汇总。
5. **明确声明**：报告「限制说明」里写清哪些结论是**模型手工完成**、哪些**工具辅助**，不把降级结果说成插件产出。

## 工具报错处理

| 现象 | 处理 |
|---|---|
| `issue_ingest` 报字段缺失 | 补 `field_map` 或转换导出列名后重跑，不要带着缺口继续 |
| `issue_similar` 无候选 | 说明语料为空或相似度阈值过高；阈值在 `config.json`，同时标注「无相似语料支撑」 |
| `issue_phase_locate` 全部 `未知` | 检查时间线是否存在且覆盖样本日期；用 `issue_timeline validate` 看未匹配数 |
| `issue_aggregate` 返回空 | 确认 `dimension` 拼写与数据是否已入库 |
| 工具返回里出现异常大的文本 | 报告该问题并改用分批；不要把整表塞进对话 |
