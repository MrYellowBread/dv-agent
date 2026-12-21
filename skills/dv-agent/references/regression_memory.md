# 回归与单次调试记忆

经主控 `error` 操作读写项目的 `regression_errors.db`。以下 JSON 是各操作的数据参数。输入记录和证据由主控核对，脚本不执行 CSV 里的命令、不运行仿真、不提交问题单。

## 记录环境和失败事件

运行前用 `snapshot` 固定一次环境。每次运行分配不同的 `run_id`。单次调试用 `source=debug`。省略快照时，`ingest` 在导入时采集，事后采集的工作区只能作为辅助线索。

```json
{"run_id":"r1","source":"regression","environment":{"rtl":"a12","tb":"t1","built_rtl":"a12","artifact":"sim-a","runtime_artifact":"sim-a","files":["rtl/fifo.sv","tb/checker.sv"],"simulator":"example-v1","spec":"FIFO-v2#3"}}
```

Git 自动记录提交、分支和修改清单。`files` 列出项目内需要 SHA-256 指纹的源码、版本清单和构建记录，适用于非 Git 工程。可附带 filelist、宏、编译参数、运行目录等。用版本清单填入 rtl/tb，用编译记录填入 built_rtl/built_tb 与产物唯一标识 artifact，用运行日志填入 runtime_artifact。不能证明的字段留空。相同文件路径不能当作相同产物的证明。

`ingest` 任选一种输入。

```json
{"run_id":"r1","events":[{"test":"fifo","seed":1007,"signature":"SCB_DATA_MISMATCH","module":"fifo","first_error":"mismatch at 10ns","scenario":"full","triggered":true}]}
```

```json
{"run_id":"r1","csv":".dv-agent/regression/r1/results/failures.csv","batch_size":200}
```

CSV 路径相对工程根。支持 failures、summary 和 dv_log 回归 CSV。日志路径优先相对 .dv-agent，找不到时相对工程根。每次传完整输入，按 cursor 续查直到 done。batch_size 为 1 到 1000，默认 1000。可在末尾追加，修改已处理行会停止导入。

每次失败优先用本轮唯一的 event_id 标识，重复导入相同事件只登记一次，同 ID 数据冲突会报错。未提供时按来源和行号标识，同一输入中 test、seed 完全相同的两行仍会登记两次。来源默认为 CSV 路径或 events，多组 JSON 可用不同 origin。按签名、模块、层次、触发场景等分组，不按 seed 分组。每组查一次历史与关联单，组内所有 seed 共享候选，不自动分配根因。

## 取任务与比较

- `queue` 支持 run_id、status、limit、offset。优先级依次为 P0 高风险或修复后重现、P1 新签名或模块、P2 条件变化、P3 历史相似、P4 缺信息。基础设施故障用 `retry` 传 group_id 和 reason，重试超限转 blocked。分析轮数耗尽会返回 STOP，保留待办。
- `search` 传 group_id 或 occurrence_id。也能按 signature、module、query 检索。读取匹配依据、差异、历史建议与关联单，默认最多五项。高风险需另开独立分析，用 independent=true 只取当前证据和环境，按当前规格、日志、波形分别复核。发现同组其他根因时用 `split` 传 members 中非代表事件的 occurrence_id，独立排队。
- `compare` 传当前 occurrence_id 和历史 case_id。默认核对最近建议，多条建议应逐条指定 recommendation_id。unchanged 需复核原根因，not_rebuilt 需检查编译，old_artifact 需检查运行入口，unknown 需补版本证据，reanalyze 需重新分析。new_candidate 或 regression_or_new_cause 需验证新条件或缺陷重引入。

## 评审与复测

对 blocked 或 review 状态的组，人工裁决后调用 `review`，例如 `{"group_id":"GRP-…","actor":"负责人","reason":"已补充复位波形，重查触发场景","confirmed":true}`。该操作记录裁决者和理由，重置该组的重试和分析轮数，仅恢复 pending。对有争议的事件，重新调用 `investigate` 时省略 case_id，可以在同一 occurrence_id 下提出新根因。旧争议、证据、建议和关联单保留在原 case_id 的 `trace` 中。确认新根因仍须通过完整复核。

`investigate` 不带 confirmed 时记录候选。显式指定已有 case_id 才会把其他事件归入同一根因。确认时主控从两个已完成任务读取独立结论与证据，结论不一致会保留 disputed 等待裁决。已有问题单可指定 ticket_id，跨库关联由主控重放。导入时自动比较历史命中组的建议，在 change_checks 返回判断。用 compare 进一步查询版本差异。

```json
{"occurrence_id":"OCC-…","task_id":"history","review_task_id":"blind","root_cause":"满时指针更新错误","confirmed":true,"spec_ref":"FIFO-v2#3","rtl":"rtl/fifo.sv:32","history_checked":true,"environment_checked":true,"tb_excluded":true,"reproduced":true,"triggered":true,"checker_executed":true,"assertions_nonvacuous":true,"evidence":["sim.log:8","wave_excerpt.txt:1"],"recommendation":"复核写使能","target":"rtl","target_files":["rtl/fifo.sv"],"conditions":{"scenario":"full"}}
```

`retest` 使用新 run_id 和对应 environment，传 case_id、result、原 test、seed、scenario 等触发条件。PASS 还须提交本轮可解析 evidence、独立复核所得的 independent_review、triggered、checker_executed 和 assertions_nonvacuous。调查建议应指定基线 files 中的 target_files 或准确的 expected_version。指纹缺失或目标源码未变时不能仅靠构建改名验收。核对改动、编译、实际运行版本及检查有效性后才可 verified。证据内容由独立评审核实。用 `trace` 传 case_id 追溯历次调查、建议、变更检查、复测和关联单。
