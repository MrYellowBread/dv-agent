# 任务派发与回报

从本 skill 目录调用 `python scripts/orchestrate.py --root <工程根> task add --data @task.json`。下文 JSON 都是对应命令的 `--data` 对象，也可用 `--data -` 从标准输入读取。成功读标准输出的 `result`，再查业务状态。退出码 2 时读标准错误的 `error`，核对原租约后修正请求。

## 登记与领取

`task add` 示例假设已登记规格来源 fifo。

```json
{"id":"full-rw","skill":"dv-sim-regression","goal":"复现满队列同拍读写","module":"fifo","priority":1,"deps":[],"needs_spec":true,"source_ids":["fifo"],"versions":{"rtl":"a","tb":"t1"},"acceptance":"记录触发周期、检查结果和实际构建","testpoint":"fifo-full","resources":["sim-license-1"],"reads":[],"writes":[],"reserve_usd":2}
```

必填已知 `skill` 和非空 `goal`。省略 `id` 时自动生成。相同 ID 只接受相同定义。依赖须先登记，全部 `done` 才可派发。按优先级 0 至 4、创建时间排序，默认 2。仿真任务设置 `simulation:true`，dv-sim-regression 自动启用且不可关闭。

调用 `task next` 传 `{"host_slots":3}`，可附 `id` 限定任务。遍历 `result.dispatch`，每项用 `spec.id` 和 `lease` 标识一次尝试，另含 `reserve_usd`、`paths`、`context`、`upstream`。按 `spec.skill` 加载专业 skill。独立复核用 `independent:true`，保持历史结论和上游摘要隔离。只读 `paths.inputs`，在 `paths.staged` 映射位置写产物，构建和运行分别用 `paths.build_dir`、`paths.sim_dir`。详见 [并发控制](concurrency_control.md)。

## 回报同一次尝试

以下 `task report` 示例中的租约、作业号、证据、成本和检查值均须换成实测数据。异步作业启动后先登记，仍占槽。

```json
{"id":"full-rw","lease":"LEASE","status":"running","job":"job-42"}
```

普通完成传 `id`、`lease`、`status:"done"`、`actor`、`summary` 和非空字符串数组 `evidence`。仿真回报前用 `error snapshot` 固定实际环境，快照不可修改。以构建记录和启动日志为准。

```json
{"run_id":"nightly-1","environment":{"rtl":"a","built_rtl":"a","tb":"t1","artifact":"sim-a","runtime_artifact":"sim-a","files":["fifo.sv"]}}
```

仿真终报的构建标识须匹配快照，证据须已落盘可定位。FAIL 先用 `error ingest` 在同一 run_id 登记失败事件。已登记失败的运行不能报 PASS。

```json
{"id":"full-rw","lease":"LEASE","status":"done","actor":"runner","summary":"满队列读写同拍丢失写入","evidence":["sim.log:2","trace.txt:1"],"run_id":"nightly-1","outcome":"FAIL","compiled":true,"smoke_passed":true,"build_id":"sim-a","runtime_build_id":"sim-a","triggered":true,"checker_executed":true,"assertions_nonvacuous":true,"cost_usd":1.2,"tokens":560}
```

查看 `state`、`verdict`、`reason`、`checkpoint` 和 `budget`。有效 FAIL 可使任务 done、测试点 failed。执行失败用 `failed` 或 `blocked` 并附 `reason`，仅基础设施错误用 `infra_error`。重派取得新租约，旧租约和重复终报会被拒绝。
