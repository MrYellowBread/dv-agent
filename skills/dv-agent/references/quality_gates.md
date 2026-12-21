# 质量门禁与证据

`gate check` 仅检查输入并记录审计。例 `{"gate":"G4","compiled":true,"smoke_passed":true,"build_id":"a","runtime_build_id":"b"}` 返回 REPLAN，查看 `missing` 补证。业务状态由对应操作更新。布尔检查要求 JSON 的 true，宿主须核对原始记录。

| 门禁 | 核对内容 | 检查未通过 |
|---|---|---|
| G0 | 项目标识和数据库，启动时用 `project check` 核查完整性 | BLOCKED |
| G1 | 按 `source_ids` 实查来源可用性、冲突，回报时复查所需版本 | BLOCKED |
| G2 | 目标、skill、验收条件和预算 | REPLAN |
| G3 | 并发槽、读写预留和工具 | BLOCKED |
| G4 | 编译成功、冒烟通过，构建标识与运行标识一致 | REPLAN |
| G5 | 目标场景触发、检查器执行、断言非空成立，有证据 | REPLAN |
| G6 | 本次首错、历史比对、环境复核和证据 | REVIEW |
| G7 | 规格条款、RTL 定位、排除 TB、复现、独立根因一致及 G5 三项有效性和证据 | REVIEW |
| G8 | 来源、证据、版本、作者与不同的复核人 | REVIEW |
| G9 | 问题单去重、完整、获确认且缺陷已核实 | REVIEW |
| G10 | 修复进入构建，原场景复测通过，检查有效且有证据 | BLOCKED |
| G11 | 范围完成、释放资源、保存检查点 | STOP |

## 从失败到确认

同签名的历史建议须先逐条用 `error compare` 核查。在同一失败组完成两项分析，分别用不同 `actor` 回报 `root_cause` 和可定位证据。第二项须为独立任务。至少一份回报的证据须包含下述 RTL 引用。核对实际构建和源码快照后，以实际事件和任务 ID 调用 `error investigate`。

```json
{"occurrence_id":"OCC","task_id":"analysis","review_task_id":"blind","root_cause":"满时同拍读写抑制写使能","spec_ref":"fifo#3","rtl":"fifo.sv:1","evidence":["sim.log:2","trace.txt:1"],"history_checked":true,"environment_checked":true,"tb_excluded":true,"reproduced":true,"triggered":true,"checker_executed":true,"assertions_nonvacuous":true,"confirmed":true,"recommendation":"核对同拍读出释放的空间","target_files":["fifo.sv"]}
```

主控从任务读取复核人和独立结论，检查章节、版本及证据指纹。结论相异保留 disputed。证据失效须重新核实。任务处于 blocked 或 review 时，人工裁决后用 `gate review` 传 `{"id":"full-rw","confirmed":true,"actor":"lead","reason":"已补齐运行构建记录"}`，仅恢复 pending。失败组裁决另用 `error review`。
