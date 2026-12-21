# 项目记忆

主 Agent 通过本地主控管理数据库。远端作业和子 Agent 接收输入快照、交还产物位置和证据。每个项目有独立身份和数据目录。项目根的 .dv-agent/controller.json 保存关联信息，复制工程时不能复用该指针。

| 层级 | 保存什么 | 恢复依据 |
|---|---|---|
| L0 工作 | 当前信号、待区分的假设 | 任务上下文，结束后仅保留可审计结论 |
| L1 会话 | 队列、资源、检查点 | project.db 的任务、用量和检查点 |
| L2 项目 | 文档版本、验证项、适用范围 | project.db 的来源、版本、模块和验证项 |
| L3 经历 | 失败、环境、分析和复测 | regression_errors.db、issues.db、任务事件与原始文件 |
| L4 知识 | 经复核的规律与约束 | project.db 的 memories 和 memory_history |

### 分发范围

主控依据任务模块、skill、来源和版本筛选记忆，优先返回已复核记录。context_tokens 默认约 4000，以动态引用序列化后的 UTF-8 字节数保守估算。truncated 为真时，缩小模块和文档范围，补齐必要原文后再判断。历史证据无法证明本轮验证已通过。

专业任务按 kind 选取信息。通用 fact 仅用于各角色均可读取的事实。规格规划使用 spec、bug、risk，环境使用 environment、build，激励使用 failure、coverage、scenario，检查器使用 spec、false_positive，断言使用 spec、protocol、timing，覆盖使用 testpoint、coverage。回归读取运行和构建信息，调试读取失败、历史根因及修复建议，收敛读取稳定性和风险，管理读取状态和任务，问题分析读取问题与标签。报告只读已验证记录。

高风险问题另派 independent 为真的任务，只提供当前规格引用和本轮原始输入。该分支的 memories 为空。比对两路结论前，不在独立任务描述、附件或提示语里泄露既有根因。
