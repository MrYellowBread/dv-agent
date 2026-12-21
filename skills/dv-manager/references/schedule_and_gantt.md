# 排期算法与甘特输出

## 1. 排期算法

输入 `schedule/tasks.csv`（WBS）+ `schedule/estimate.json`（逐任务 `days`）+ 起始日 + FTE；输出 `schedule/schedule.csv` 与 `schedule/schedule_gantt.md`。

### 1.1 拓扑排序

- 输入：`tasks.csv` 的 `task_id` 与 `depends_on`（`|` 或 `;` 分隔）。
- 输出：线性序 `order`。
- 边界：**循环依赖** → 报错并打印环路径（`依赖成环: A → B → A`），不排期；**依赖指向不存在的 id** → 该依赖按「已满足」忽略并在警告里列出，同时提示重跑 `tasks` 子命令（不要手改 CSV）；**全无依赖** → 全部为根节点，按 `task_id` 升序。

### 1.2 按 FTE 并行

- `--fte N`：N 个人并行，默认取 `effort_model.json` 的 `staffing.default_fte`。
- 语义：N 个「泳道」（工人池），每任务独占一个泳道直到结束；每个任务挑最早空出的泳道，因此**同时进行的任务数不超过 N**。
- `--fte 1` 时全部任务串行：同一天不会有两个任务开工，工期随任务数线性增长——这是默认值与最常见的误用点（把人日直接当自然日）。
- **注意**：并行只放宽开工时间，不把单任务拆分给多人。`--fte 2` 不等于把 10 人日的任务排成 5 天。

### 1.3 ES/EF 与 LS/LF

正向（已实现）：

```
ES(t) = max(起始日, max{ EF(d) + 1 天 : d ∈ depends_on(t) })  → 对齐到工作日
EF(t) = add_workdays(ES(t), days(t))            # 含首日计 1 天
```

逆向（公式定义，需按此手算或用后续实现补足）：

```
LF(t) = min{ LS(s) − 1 : s ∈ successors(t) }，无后继者 LF = 项目结束日
LS(t) = LF(t) − days(t) + 1
浮动 TotalFloat(t) = LS(t) − ES(t)
```

**实现口径**：`scripts/mgr_tool.py` 的 `schedule` 子命令正向算 ES/EF、反向算 LS/LF，逐任务浮动写入 `schedule.csv` 的 `total_float` 列，`TotalFloat ≤ 0` 标 `is_critical=true`。报表可直接声称「每任务浮动已算」，数值来自该列而非手算。

### 1.4 关键路径

浮动为 0 的链：`scripts/mgr_tool.py` 的 `schedule` 子命令反向遍历算 LS/LF，`TotalFloat ≤ 0` 的任务标 `is_critical=true`，浮动值写入 `schedule.csv` 的 `total_float` 列。判定口径为「驱动项目结束日的最长链」，不是「最晚结束的那一条任务」。

## 2. 日历模型（必须显式声明）

排期文件页首必须写清三行，缺一行即视为口径不明：

| 声明项 | 取值 | 含义 |
|---|---|---|
| `calendar` | `workday` | 工期单位是**工作日**，不是自然日 |
| `skip_weekend` | `true` / `false` | 默认 `true`（跳过周六周日）；`--include-weekend` 置 `false` |
| `holidays` | `[]` | 节假日列表，**工具不内置任何节假日**，须项目提供 |

- `days` 的语义是**人日按 1:1 映射为工作日**（FTE=1 时）。这是示例默认口径，不是行业标准；项目若按「人日 / FTE」折算，须在报表注明并回改算法说明。
- 法定节假日不自动跳过。跨长假排期时，把起始日往后推或把 `holidays` 交给人工核对，**不要指望工具知道哪天放假**。

## 3. 三形态输出

### 3.1 mermaid gantt 块（`schedule/schedule_gantt.md`）

```mermaid
gantt
    title DV 验证排期（2024-03-04 起，FTE=1）
    dateFormat  YYYY-MM-DD
    axisFormat  %m-%d
    section M3
    TENV001 env_build :TENV001 env_build, 2024-03-04, 2024-03-05
    section M4
    TBT001 stimulus_dev :crit, TBT001 stimulus_dev, 2024-03-06, 2024-03-07
    TBT002 stimulus_dev :TBT002 stimulus_dev, 2024-03-08, 2024-03-11
```

语法要点（写错会整块渲染失败）：

| 要点 | 正确 | 错误 |
|---|---|---|
| 块首 | ` ```mermaid` + `gantt` | 直接写 `gantt` 不加围栏 |
| 日期格式 | `dateFormat  YYYY-MM-DD` | `dateformat` 小写、`YYYY/MM/DD` |
| 段落 | `section M4` | `section 激励开发` 含空格可，但**中文只允许在 section 与标题里** |
| taskId | 冒号前只放 ASCII 字母数字（`TENV001`） | `T ENV 001`、`T-ENV-001` 中文 id |
| 标记 | `:crit, <标签>, <start>, <end>` | `:crit <标签>` 缺逗号 |
| 标签 | 可含空格，须去掉 `:` 与 `,` | 标签里带冒号会截断字段 |

**taskId 规整规则**：取 `task_id`，只保留 ASCII 字母数字（`T-ENV-001` → `TENV001`）；为空时用行号 `t<index>`。不要用中文 id，也不要靠引号转义。

### 3.2 Markdown 表格降级（同一文件）

列固定：任务 / 阶段 / 层级 / 类型 / 开始 / 结束 / 人日 / 负责人 / 关键路径。甘特不可渲染（终端、纯文本邮件、评审打印）时以表格为准，**两者内容必须逐行对应**。

### 3.3 `schedule/schedule.csv`

`task_id,phase,level,type,owner,start,end,days,depends_on,is_critical,coefficient_source`

- 这 11 列是用户锁定的形态，不得增删改序。
- `coefficient_source` 取 `estimate.json` 的 `coefficient_source`；默认系数时写「内置默认系数，未经项目校准」，与免责声明口径一致。
- **同源纪律**：三种形态由同一份排期行数组生成，`schedule_gantt.md` 与 `schedule.csv` 谁都不是手填的。改数据只改 `tasks.csv` / 模型，然后整链重生成。发现两处不一致 → 作废重生成，不做手工对齐。
- 复算人日 `unit_count` 走 `task_id` 回连 `schedule/tasks.csv`（`source_tp, unit_count, status` 在基准表里），不在 `schedule.csv` 重复存一份。

## 4. 与里程碑对比

数据源 `.dv-agent/issues/timeline.csv`，列 `phase,start,end,milestone,versions,note`（字段定义见 `dv-shared` skill 的 `references/workspace_layout.md`）。

```
slack(阶段) = timeline.end − max{ schedule.end : schedule.phase == timeline.phase }
```

| slack | 判定 | 动作 |
|---|---|---|
| > 0 | 裕量 | 记录天数；裕量为 0 的阶段不要宣称有余量 |
| = 0 | 正好 | 零容错，列入风险清单 |
| < 0 | 延期 | 立即单列，指出关键路径上可压缩任务 |

### 4.1 文件不存在 / 阶段名对不上

- `timeline.csv` 不存在：**照常排期**，报表写「未找到里程碑时间线，无法计算 slack」；不得把 slack 记为 0。
- 存在但阶段名与排期的 `phase` 不匹配：输出「时间线里没有与排期阶段匹配的条目」。**`phase` 在本 skill 里固定为 M1~M6 阶段代号**（M1 立项与冻结 / M2 验证计划 / M3 环境搭建 / M4 开发 / M5 回归与收敛 / M6 签核归档，见 `references/phase_io_matrix.md`），与时间线的项目阶段名是两套语义。要让 slack 可比，时间线的 `phase` 列须填 M1~M6 代号；不填就只有「无法对比」，**不许把两边名字强行映射**。

## 5. 常见错误

| 错误 | 后果 | 正确做法 |
|---|---|---|
| 把人日当自然日排 | 承诺日期早于实际，周末节假日全部落空 | 声明 `calendar=workday`、`skip_weekend=true`，用工作日累加 |
| 忽略关键路径，直接拿「工作量 ÷ 人数」定交期 | 承诺日期早于实际（依赖链不允许并行） | 先算关键路径，交期只由关键路径末端的 `EF` 决定 |
| 以为工具默认全并行、`--fte` 只是装饰 | 排期比实际乐观，交付时才发现做不完 | `--fte 1` 即串行；调 `--fte` 看 `workdays` 变化再定承诺 |
| 用 `--fte` 大值压交期 | 任务不可拆分，人力再多也不缩短单任务 | 要缩短只压缩关键路径上的任务，或拆任务 |
| 甘特与 CSV 两处手改 | 评审看到两张不一致的表，结论作废 | 三形态同源生成，只改源数据后重生成 |
| 排期文件不写日历声明 | 读者按自然日理解，误判工期 | 页首固定三行：`calendar`、`skip_weekend`、`holidays` |
| 关键路径与浮动混说 | 声称「每个任务都有浮动」但从未逆向计算 | 只说「关键路径任务」；浮动按 1.3 公式补算后再报 |
| mermaid taskId 用中文或带空格 | 整块渲染失败，甘特全丢 | taskId 只留 ASCII 字母数字，中文只进 section 与标题 |
| 缺 `timeline.csv` 却填 slack=0 | 假裕量，掩盖延期 | 标「无法计算 slack」，不填 0 |
