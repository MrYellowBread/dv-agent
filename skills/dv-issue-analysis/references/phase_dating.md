# 阶段与时间点判定

阶段是四维里**唯一有客观边界**的维度：它由项目里程碑时间线定义，不由模型自由判断。因此阶段判定用受控数据 + 交叉校验，其余三维用模型判断。

## 时间线格式

`.dv-agent/issues/timeline.csv`，UTF-8，首行表头：

```csv
phase,start,end,milestone,versions,note
spec,2023-10-01,2023-11-15,规格冻结,v0.1,需求与验证计划
design,2023-11-16,2024-01-20,RTL 冻结,v0.5,设计实现
integration,2024-01-21,2024-03-31,集成完成,v1.0,模块集成与联调
regression,2024-04-01,2024-05-31,回归收敛,v1.2,全面回归
signoff,2024-06-01,2024-06-30,签核,v1.3,签核与遗留
```

| 列 | 含义 |
|---|---|
| `phase` | 阶段名（唯一），报表按它分组 |
| `start` / `end` | 阶段起止日期（YYYY-MM-DD）；`end` 可空表示进行中 |
| `milestone` | 该阶段的关键里程碑名，用于「距里程碑多少天」 |
| `versions` | 该阶段覆盖的版本号（分号分隔），用于版本号交叉验证 |
| `note` | 备注（可空） |

规则：

- 阶段区间**允许重叠**（并行开发），重叠时归属取「登记时间落在哪个阶段」；落在多个阶段时取**最晚开始**的那个，并记 `conflict=true`。
- 允许**空档**（阶段之间没有单子），空档里的单子阶段标「间隙期」，不进阶段分布统计。
- `versions` 里的版本号若出现在某单的 `version_raw`，是**独立第二证据**。
- 时间线由用户或项目维护。本 skill 不自动生成时间线——缺时间线时阶段结论降级为 low 置信度。

## 判定步骤

1. **取基准时间**：默认 `created_at`（登记时间）。若 `issue_evidence` 从回归/日志里找到更早的出现记录，用它作**发生时间**，两个时间都写进结果。
2. **主证据**：时间线区间匹配 → 阶段名。
3. **交叉证据**（至少取一项）：
   - 回归/日志命中：`.dv-agent/regression/<日期>/results/failures.csv` 里出现该单号或对应用例名，取**最早**出现日期。
   - 版本命中：`version_raw` 命中时间线某阶段的 `versions`。
4. **算相对量**：
   - `relative_day` = 基准时间 − 阶段 start（+1，天数从 1 起算）。
   - `days_to_milestone` = 阶段 end（或里程碑日期）− 基准时间。
   - `phase_progress` = 基准时间在阶段区间中的百分比（0~100）。
5. **交叉校验**：
   - 时间线命中阶段 **与** 回归/版本命中阶段 **一致** → `confidence=high`。
   - 只有一个证据 → `confidence=medium`。
   - 两个证据**冲突**（例如时间线说 integration，回归记录在 regression 阶段） → `confidence=low`，输出 `conflict=true` 与 `candidates=[阶段A,阶段B]`，进复核清单。
   - 无任何证据 → `phase=未知`，`confidence=low`，并写明「需要时间线或回归记录」。

## 输出字段

```json
{
  "ticket_id": "jira:PROJ-231",
  "phase": "integration",
  "phase_source": "timeline",
  "baseline": "created_at",
  "baseline_at": "2024-03-14T00:00:00Z",
  "relative_day": 54,
  "phase_progress": 86,
  "days_to_milestone": 17,
  "confidence": "high",
  "conflict": false,
  "candidates": [],
  "evidence": [
    "timeline.csv#L4(phase=integration,2024-01-21..2024-03-31)",
    "failures.csv#L17(case=axil_read_burst,2024-03-14)"
  ]
}
```

## 常见陷阱

- 现象：所有单子都落在同一个阶段 → 根因：时间线只有一行，或日期列解析失败全落到默认阶段 → 正确做法：先 `issue_timeline` 校验（区间重叠、空档、日期格式、未匹配数），未匹配的单子单独列出。
- 现象：阶段分布看起来很集中，其实是把「登记时间」当「发生时间」 → 正确做法：显式标注 `baseline`，有回归证据时用发生时间，并说明差异。
- 现象：项目没有维护时间线 → 正确做法：用版本号 + 回归轮次反推阶段，标注「由版本/轮次推断，置信度 low」，并建议用户补时间线；不要凭感觉分阶段。
- 现象：里程碑当天集中爆发 → 根因：里程碑评审集中提单 → 这是**真实信号**，不要当异常剔除，但要在报表里注明可能的批量录入效应。
