# dv-issue-analysis 插件

历史问题单分析的 DSH 插件包。它把 `dv-issue-analysis` skill 里机械的那部分做成模型可调用的工具，并把四维分布渲染成界面；**四维判断本身仍由模型读证据后给出**。

## 形态

| 半 | 文件 | 提供什么 |
|---|---|---|
| Host | `index.js` + `lib/` | 九个模型工具：入库、证据、相似检索、标注、复核、阶段定位、统计、校准、报表 |
| Client | `client.js` | ① `issue_reports` 的会话内分布卡片（`tool.call.toolview`，key = `issue_reports`）② 右侧栏报表页（`sidebar.right.pane.tab`）与标签页标题 |

数据全部落在 `<项目根>/.dv-agent/issues/`，目录约定见 `dv-shared` skill 的 `references/workspace_layout.md`。

## 安装

不要把本目录手抄进 profile。用 DSH 的插件管理器安装本地目录：

```
plugin_manager  action=install_bundle  target=<仓库绝对路径>/plugins/dv-issue-analysis
```

安装后在 **Plugins** 面板确认 `Issue analysis` 这一行；客户端界面改动需要刷新页面，替换已安装的包需要重启才会加载新模块。

## 工具

| 工具 | 做什么 |
|---|---|
| `issue_ingest` | 从本地 CSV/JSON/JSONL 或 Jira/禅道/GitLab 入库；同 `ticket_id` 覆盖更新；报告字段缺失与疑似重复 |
| `issue_evidence` | 单张单的字段摘要、现象线索命中（含原文偏移）、时间与版本线索 |
| `issue_similar` | 按描述相似度检索历史单，返回它们的四维标签与标签状态 |
| `issue_label_write` | 写入模型初判（四维 + 每维置信度 + 证据引用） |
| `issue_label_confirm` | 写入人工复核结论，返回改动字段清单（用于改写率） |
| `issue_phase_locate` | 按里程碑时间线定位阶段、阶段内天数、距里程碑天数、置信度与冲突候选 |
| `issue_aggregate` | 按一个维度统计分布（Top-N + 其余 + 统计口径） |
| `issue_calibration` | 标签健康度：样本数、簇内纯度、改写率、待复核清单、整改建议 |
| `issue_reports` | 落盘一套报表（分析 MD、标注 CSV、阶段 CSV、校准 MD、latest.json）并返回分布摘要 |

## 配置

插件行 `config`（`cordis.patch.yml`）：

```yaml
- insert:
    - id: dv-issue-analysis
      name: '@local/dv-issue-analysis'
      config:
        root: ''      # 固定问题单工作区所在的工程根；空则取会话工作目录
```

工作区配置 `.dv-agent/issues/config.json` 管 provider、字段映射、相似度阈值与限额，**不含凭据**。

## 凭据

在线源凭据只从环境变量读：

| provider | 环境变量 |
|---|---|
| jira | `DSH_ISSUE_JIRA_TOKEN` 或 `DSH_ISSUE_TOKEN` |
| zentao | `DSH_ISSUE_ZENTAO_TOKEN` 或 `DSH_ISSUE_TOKEN` |
| gitlab | `DSH_ISSUE_GITLAB_TOKEN` 或 `DSH_ISSUE_TOKEN` |

工具返回值、日志、缓存文件都不写凭据。未配置凭据时 `issue_ingest` 返回可执行的提示，本地数据链路不受影响。

## 停用后的影响

停用插件会移除九个工具、会话内卡片与右侧栏报表页；`.dv-agent/issues/` 里的数据保持不变，重新启用即可继续。此时按 `dv-issue-analysis` skill 的 `references/plugin_usage.md` 走降级流程（`skills/dv-issue-analysis/scripts/issue_tool.py` 做离线入库与报表）。

## 自检

```bash
<node> plugins/dv-issue-analysis/test/smoke.mjs
<node> plugins/dv-issue-analysis/test/calibration-scale.mjs
```

- `smoke.mjs`：在没有网络凭据的临时工作区里跑完整链路（入库→证据→相似→标注→阶段→统计→复核→校准→报表），并验证缺凭据、缺单号这两条错误路径给出可执行提示。
- `calibration-scale.mjs`：验证校准的量级行为——样本少于 20 条时不产出词表治理建议，样本充足时给出「固化/拆分」而非「合并」，自由文本维度（根因）不做词表建议与纯度分析。

## 校准口径的两个约束

- **自由度与受控度的分工**：模块、错误类型由模型自由判断但优先复用语料既有名；阶段由里程碑时间线受控判定；根因是自由文本，**不做词表治理**（不产出合并/拆分建议，也不参与纯度计算）。
- **纯度按语义簇算**：先用描述相似度把问题单聚簇，再看每簇内标签众数占比。按标签分组会让纯度恒为 1，失去诊断意义；样本不足或没有语义簇时返回 `null` 并给出原因，不假装 1.0。
- **有量级门槛**：总标注数不足 20 条时，逐条计数都是 1，此时报「可能与其它标签同义」是噪音，因此该期不产出词表建议并在报表里写明原因。
