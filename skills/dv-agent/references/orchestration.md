# 本地项目主控

主控使用 Python 3.10+ 标准库。直接从安装后的主 skill 目录调用，始终指定实际 DV 工程根。命令只执行一次操作并返回 JSON，成功表示请求已处理，业务结果看 result、verdict 和 reason。可用 `--data @文件路径` 传 UTF-8 JSON 对象，或用 `--data -` 读取标准输入。运行 `python scripts/orchestrate.py -h` 可列出所有命令。

## 启动

以下例子假设已获得调查 FIFO 的授权，使用独立的 DV 工程目录。PowerShell 可将 JSON 存入文件后传入，避免引号被解释。

```sh
python scripts/orchestrate.py --root /work/fifo project init --data '{"goal":"核查满队列同拍读写","mode":"autonomous"}'
python scripts/orchestrate.py --root /work/fifo project check
python scripts/orchestrate.py --root /work/fifo memory source --data '{"id":"fifo","kind":"local","location":"spec.md","version":"v2","sections":["3"]}'
python scripts/orchestrate.py --root /work/fifo project plan --data '{"id":"full-rw","module":"fifo","reads":["rtl/fifo.sv"],"source_ids":["fifo"],"simulation":false}'
python scripts/orchestrate.py --root /work/fifo task next --data '{"host_slots":3}'
```

- 先查 `project status`。首次 init 才生成身份，再次执行复用项目。只需改参数时用 `project configure`。工具链配置独立保留。文档源可混用，详见 [文档来源](document_sources.md)。
- plan 的 simulation 默认 false。有定向仿真环境、预算与授权时设为 true。验证模块和目标属于一个计划，改变范围时另取计划 ID。不需要完整流程时按 [任务契约](task_contract.md) 添加节点。
- 首次接管历史项目时保留原件。已有问题 JSONL 用 `issue import`，回归 CSV 用 `error ingest`，证据 Markdown 用 `memory import`。核对条数、来源与游标。故障后恢复用 `project resume`，切勿再次派发状态不明的作业。
- 发现失败后按 [错误记忆](regression_memory.md) 和 [问题单管理](issue_management.md) 操作。当前端有待投递 outbox 时查原因，用 `project replay` 重放。外部请求不在重放范围内。
- `report summary` 提供任务、验证项、静态候选与未验证事项、失败组、问题单、记忆和预算。附加 `{"save":true}` 将 JSON 保存到 .dv-agent/reports，返回 report 文件名。用 `report trace` 传 id 查看项目事件、尝试和决策，用 `error trace` 传 case_id、用 `issue history` 传 ticket_id 或 draft_id 追到业务记录。

## 存储和恢复

控制器用 .dv-agent/controller.json 绑定工程绝对路径与随机项目 ID。默认数据根依次取 DV_AGENT_HOME、LOCALAPPDATA、XDG_STATE_HOME、用户目录下的 .local/state，再加 dv-agent 和项目 ID。init 可用 data_dir 显式指定本机磁盘上的父目录。不要把数据库放在 NFS、共享盘或子 Agent 可写目录。每个项目只在一台主控机运行，远端仿真仅回传证据。每次调用使用短期文件锁和 SQLite 事务。

- `project check` 核对三个库的身份、版本、完整性和外键。新库按版本事务初始化，遇到未知版本停止，禁止以空库覆盖旧库。
- `project backup` 生成校验和及一致性副本，返回 backup_id。可传 kind 只备份 project、error 或 issue 中的一个。另行保留 controller.json、工程证据、工作目录及数据目录的 submissions，后者保存外部请求编号和已知回执以防库回退后重复提单。
- 确认没有未核实的活动作业且用户同意回退后才使用 `project restore`。例如 `{"kind":"error","backup_id":"备份编号","confirmed":true}`。恢复前检查项目、文件散列与完整性，保留原数据库副本。按目标库幂等重放跨库事件，复查积压、外部单号和运行作业。数据库备份不恢复已发布文件或外部平台。仅有旧备份且丢失提交记录时，先核对平台。
- 只有解释器或磁盘不可用时退化为只读分析，说明未持久化的内容，禁止把丢失状态视为首次运行。
