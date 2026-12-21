---
name: dv-shared
description: dv-agent 的共享约定单一真源：工作区目录与文件格式、证据与结论纪律、逻辑动作速查、术语口径。其它 skill 引用这些约定时加载本 skill 获取资源基目录。触发场景：需要确认 .dv-agent/ 目录约定或证据写法；需要确认逻辑动作名称；需要对齐验证层级/覆盖率/seed 等术语口径；skill 之间出现口径冲突要查权威定义。
whenToUse: 需要跨 skill 一致的约定（目录、证据、术语、动作名）时加载；它不产出任何 DV 交付物。
metadata:
  stage: shared
  order: 0
  kind: reference-only
---

# dv-shared：共享约定单一真源

本 skill 只存放**跨 skill 复用的约定**，不产出任何 DV 交付物（计划、代码、证据、报告都不归它）。它存在的唯一理由：避免同一套约定在其它 12 个 skill 里各写一遍、各写歪一点。

## 四个 references

| 文件 | 内容 | 谁会用到 |
|---|---|---|
| `references/workspace_layout.md` | `.dv-agent/` 目录树、文件命名、写入原则 | 所有 skill 的「输出格式」小节 |
| `references/evidence_rules.md` | 证据链要求、工具不可用时的结论写法、数字可追溯 | 所有 skill 的「常见陷阱/输出格式」 |
| `references/tool_actions.md` | 逻辑动作速查表（名称 + 一句话含义） | 需要点名工具能力的 skill |
| `references/glossary.md` | 术语与口径（验证层级、三层覆盖、期望值来源、seed、收敛判据、失败分类） | 写计划、覆盖、回归、收敛报告时 |

## 引用规则（重要）

**共享约定只在本 skill 里定义一次，其它 skill 不复制正文，只写「见 dv-shared」。**

- ✅ 正确：`输出路径遵循 dv-shared 的工作区约定（加载 \`dv-shared\` skill 后读它的 \`references/workspace_layout.md\`）`
- ✅ 正确：需要立即用到的最小信息可以内联一行（如「产物落在 `.dv-agent/evidence/<case>/`」）
- ❌ 错误：写成 `<skill名>/references/<文件名>` 这类**裸跨 skill 路径**。宿主只把**当前加载 skill** 的基目录交给模型，裸路径解析不到必然断链。

引用别的 skill 的资源时，统一写成：`` `<skill名>` skill 的 `references/<file>.md` ``。

## 维护规则

- 本 skill 只增内容，不与流程 skill 抢内容：流程 skill 里出现的通用约定，应**上移到这里**。
- 术语改动要同步改 `glossary.md`，并检查引用该术语的 skill 是否需要跟着改（`scripts/audit_repo.py` 会报引用完整性问题）。
- 约定变了要在 `CHANGELOG.md` 记一笔，因为各 skill 都可能引用了旧措辞。
