# xeda-runner：白名单化执行 EDA 命令

## 1. 什么时候用它

`dv-toolchain` 负责把逻辑动作解析成命令，`xeda-runner` 负责**在受控环境里执行**命令。两者配合使用：先用 `dv-toolchain` 确定「该做什么」，再用 `xeda-runner` 确定「允许怎么执行」。

用它的四种典型场景：

1. 需要先 source 环境脚本（EDA 环境通常依赖 `setup.sh` 之类的初始化），裸 shell 容易漏。
2. 在共享/集群机器上执行，怕拼出破坏性命令（清库、覆盖产物、写到别人的目录）。
3. 需要把命令固定成可复现的白名单入口，让 CI 与本地跑同一套。
4. 需要 `--dry-run` 先看命令再执行。

不用它的场景：一次性、与项目无关的只读查询（读文件、列目录），直接做即可。

## 2. `.xeda-runner.yaml` 模板

```yaml
shell: bash
workdir: <项目根绝对路径>

init_steps:
  - source <环境脚本相对路径>
  - cd $WORKDIR

actions:
  sim:
    targets:
      compile:
        command: make compile
        allowed_options: [TEST, SEED]
      run:
        command: make run
        allowed_options: [TEST, SEED, PLUSARGS]
      regression:
        command: make regression
        allowed_options: [TEST, SEED, GROUP]
  cov:
    targets:
      merge:
        command: make cov_merge
        allowed_options: [ROUND]

checks:
  - <仿真器可执行名>
  - <覆盖率工具可执行名>
```

字段说明：

| 字段 | 作用 |
|---|---|
| `shell` | 执行用的 shell（`bash` / `sh`） |
| `workdir` | 所有命令的工作目录，必须是绝对路径 |
| `init_steps` | 每条命令前执行的初始化步骤，用于 source 环境、切目录 |
| `actions.<name>.targets.<target>.command` | 命令模板；参数以 `--option KEY=VALUE` 传入 |
| `allowed_options` | 该 target 允许传入的选项白名单；不在名单内的选项直接拒绝 |
| `checks` | 环境自检命令，用于确认工具链在当前 shell 里可用 |

`allowed_options` 是**安全边界而非便利功能**：只把确实需要被外部驱动的量开放出来（例如 `TEST`、`SEED`）。不要把 `PATH`、`OUT`、`JOBS` 之类全局量开放成可注入项。

## 3. 常用子命令

```bash
xeda-runner init                                  # 生成 .xeda-runner.yaml 并缓存环境快照
xeda-runner list-actions                          # 列出可用 action
xeda-runner describe-action --action sim          # 查看某 action 的 targets 与允许的 option
xeda-runner run --action sim --target compile --option TEST=smoke --dry-run   # 只打印命令
xeda-runner run --action sim --target run --option TEST=smoke --option SEED=1007  # 实际执行
```

固定用法：先 `--dry-run` 看命令，再去掉 `--dry-run` 执行。命令需要跑很久时，配合后台任务或调度器提交，不要在前台阻塞。

## 4. 与回归流程的衔接

- 调度清单 `manifest.csv` 每行一条 test×seed → 映射成一条 `xeda-runner run --action sim --target run --option TEST=<test> --option SEED=<seed>` 调用。
- 重跑命令模板（`regression_analysis.rerun_command_template`）里建议放 `xeda-runner` 调用而不是裸命令，这样失败重跑自带环境初始化与白名单约束。
- `--option PLUSARGS` 的值来自 manifest 的 `plusargs` 列；白名单里没有 PLUSARGS 时，要么加进白名单，要么把 plusargs 固定在 Makefile 目标里，不要塞进命令模板字符串。

## 5. 限制与注意

| 限制 | 说明 |
|---|---|
| 不做依赖解析 | `allowed_options` 之外的东西不会自动注入，缺什么要自己补进 `init_steps` |
| 不保证幂等 | 重复执行同一条命令就是再跑一遍，破坏性 target 需自己加确认步骤 |
| 失败不自动重试 | 重试策略由回归调度层决定，避免掩盖不稳定问题 |
| 不支持交互式命令 | 需要交互的流程不能放进 runner |
| 快照缓存会过期 | 环境脚本变更后重新 `init`，否则会跑到旧环境 |
| 与 CI 账号相关 | `workdir` 与产物目录要对 CI 账号可写，否则表现为权限错误而非 runner 错误 |

排查思路：runner 报「选项不在白名单」→ 改 `allowed_options`；报「命令找不到」→ 问题是 `init_steps` 没 source 环境；报「workdir 不存在」→ 换成本机绝对路径（示例：`$WORKDIR` 用环境变量展开时确认 runner 是否支持变量展开，不支持就写死路径）。
