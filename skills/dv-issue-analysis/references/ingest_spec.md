# 入库规范

问题单分析的输入形态差别很大：在线系统的结构化字段、导出文件的本地列名、人工整理的表格。入库的目标是**归一化到同一条记录**，让后续四维判定与统计只面对一种 schema。

## 归一化记录（tickets.jsonl 一行）

| 字段 | 类型 | 说明 |
|---|---|---|
| `ticket_id` | string | 稳定唯一；`source` 前缀 + 原始号（`jira:PROJ-123`） |
| `source` | string | `local` / `jira` / `zentao` / `gitlab` |
| `url` | string | 原单链接（没有则空串） |
| `title` | string | 标题 |
| `description` | string | 正文 / 现象描述（可含换行） |
| `severity` | string | 严重度原值 |
| `priority` | string | 优先级原值 |
| `status` | string | 状态原值 |
| `created_at` | string | ISO 8601；无法解析则空串 |
| `updated_at` | string | ISO 8601 |
| `closed_at` | string | ISO 8601 |
| `reporter` / `owner` | string | 报告人 / 归属人 |
| `module_raw` | string | **结构化模块字段**原值（禅道 module、Jira component、自定义列） |
| `component_raw` | string | 组件/子系统原值 |
| `tags` | string[] | 标签数组 |
| `version_raw` | string | 影响版本 / 修复版本 / 里程碑原值 |
| `phase_hint_raw` | string | 单子上写的阶段原值（若有） |
| `comments` | string[] | 关键评论文本（裁剪后） |
| `raw_ref` | string | 原始记录引用：`cache/<provider>/<日期>.json#<行号>` |

**为什么保留 `*_raw`**：原值是证据，取值前的清洗会丢信息。判定用的派生值由工具产出，不写回记录本体。

## 字段映射（field_map）

`config.json` 的 `field_map` 把来源列名映射到归一化字段：

```json
{
  "field_map": {
    "local": {
      "ticket_id": ["问题编号", "单号", "id", "Issue ID"],
      "title":    ["标题", "问题标题", "Summary", "title"],
      "description": ["问题描述", "描述", "现象", "Description"],
      "module_raw": ["模块", "所属模块", "功能模块", "Module"],
      "created_at": ["创建时间", "发现时间", "提出时间", "Created"],
      "version_raw": ["版本", "影响版本", "修复版本", "Version"],
      "severity": ["严重程度", "严重度", "Severity"],
      "status": ["状态", "Status"],
      "reporter": ["报告人", "创建人", "Reporter"],
      "owner": ["指派给", "处理人", "负责人", "Assignee"]
    }
  }
}
```

规则：

- 一个归一化字段可列多个候选列名，**按顺序取第一个非空**。
- 未在映射里的列忽略，不报错。
- 列名匹配先做「去空格 + 全角转半角 + 小写」再比较。
- **日期列**若形如 `2024/03/05`、`2024-03-05 14:23:01`、`2024年3月5日`，统一转 ISO 8601；不能解析就留空并计入 `date_unparsed` 告警。
- 禅道/Jira/GitLab 的在线源有**内置默认映射**，用户映射会覆盖同名项。

## 去重与增量

- 同一 `ticket_id` 后写覆盖先写（后写为最新），并计入 `updated`。
- 不同 `ticket_id` 但标题规范化后相同、且描述前 200 字符相同 → 标记 `suspected_duplicate`，**不自动合并**：重复登记与重复缺陷是两回事，合并由人决定。
- 增量拉取：在线源按 `updated_at > since` 过滤；本地文件按「文件 mtime + 记录数」判断是否需要全量重导。
- 原始 API 响应落 `cache/<provider>/<日期>.json`，用于复现与重放；缓存里**不写凭据**。

## 常见中文列名速查

| 归一化字段 | 常见列名 |
|---|---|
| `ticket_id` | 问题编号、单号、缺陷编号、Bug ID、Issue ID |
| `title` | 标题、问题标题、Summary、Subject |
| `description` | 问题描述、描述、现象、复现步骤、Description、Steps to Reproduce |
| `module_raw` | 模块、所属模块、功能模块、模块名称、Module、Component |
| `created_at` | 创建时间、发现时间、提出时间、提交日期、Created、Opened |
| `closed_at` | 关闭时间、解决时间、Resolved |
| `version_raw` | 影响版本、修复版本、版本、Version、Milestone |
| `severity` | 严重程度、严重度、级别、Severity |
| `responsibility`（派生） | 责任归属、模块负责人、Root Cause Type |

## 入库后必查

1. 字段缺失告警：`module_raw` 缺失比例、`created_at` 缺失比例、`description` 空值比例。
2. 时间跨度：最早/最晚 `created_at`，与用户要求的时间窗是否一致。
3. 重复率：完全重复、被标记疑似重复的数量。
4. 样本量：是否足以支撑四维统计（少于 20 条时不做分布结论，只逐单列标注）。
