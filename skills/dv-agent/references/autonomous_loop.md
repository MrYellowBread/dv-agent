# 宿主驱动的事件循环

CLI 每次只执行一次本地操作。启动或取消子 Agent、提交或查询仿真作业、访问外部服务均由宿主在授权范围内执行。CLI 不在后台轮询。

1. 用 `project init` 初始化，已有项目用 `project status` 检查模式和遗留任务。按需用 `project configure` 传 `{"mode":"autonomous","goal":"核对 FIFO 满时同拍读写"}`。默认 auto 调度已登记任务。manual 每次派发需用户确认并传 `confirmed:true`。autonomous 还会从待分析失败组补入任务，P0 或高风险组安排历史分析与独立复核。
2. 用 `project plan` 或 `task add` 建立任务，或导入回归失败。**每次建队、收到回报、来源更新、资源释放或完成裁决后，宿主都要在允许派发时再次调用 `task next`**，如 `{"host_slots":3}`。按 [任务契约](task_contract.md) 接管全部 dispatch，登记任务、租约、执行者和作业号。每项完成就回报并补位，无需等待整批。
3. 先核对已派发项，再看 `budget.stop`。达到上限时停派并核清现有作业。无新派发时结合 `waiting`、`reason` 和 `project status` 的 remaining 区分依赖、缺资料、占槽和阻塞。等待实际事件，避免空转。任务 done 后仍须处理失败组调查。
4. 查看 `task next` 返回的 `exit`，或用 `project finish` 生成检查点。G11 通过要求至少一项 done、无遗留任务、无停派原因、跨库消息已送达、所有失败组 done。取消项也留在 remaining。用 `report summary` 交代已验证范围、未决项、预算和检查点。范围完成不能代替签核。

## 停止和恢复

普通失败组先派历史分析，回报 root_cause 后自动补独立复核。两路回报完成后由主 Agent 调用 error investigate，证据不足时先保存候选、提取待补证据。静态终报在 unverified 列出未验证条件，经 report summary 的 static_findings 续查。

- 单项用 `task cancel` 传任务 id。全局用 `project stop`，逐项核对 `jobs_to_reconcile`。活动任务进入 canceling，待宿主确认作业已停止后用原租约回报 `{"id":"full-rw","lease":"LEASE","status":"canceled"}`。
- 中断后用 `project resume`，原 running 转 uncertain。逐项核对 `reconcile`，仍运行的用原租约回报 running 和 job，已结束的据实终报。状态未知时保留预留，禁止重复提交。跨库消息积压可用 `project replay` 并核对 outbox。
- 普通恢复保留本轮用量。确认开启新一轮且无活动任务时，才用 `project resume` 传 `{"new_round":true}` 重置会话计量。阻塞任务仍需按 [质量门禁](quality_gates.md) 处理。
