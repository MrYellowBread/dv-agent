# 调试与覆盖率工具后端

## builtin：dv-agent 自带日志分析器（默认，永远可用）

`scripts/dv_log.py` 随本 skill 分发，纯标准库，不依赖 xloc / dv_tools，**在任何机器上都可用**，因此是 `tools.log` 的默认后端。三个子命令对应三个逻辑动作：

| 动作 | 命令 | 输出 |
|---|---|---|
| `log.triage` | `dv_log.py triage --log <日志>` | 首个错误（行号/时间/路径/ID）、按签名聚类的错误分布、首个错误前后上下文切片 |
| `log.stats` | `dv_log.py stats --log <日志>` | `UVM_FATAL/ERROR/WARNING/INFO` 计数 + 按签名分布 |
| `log.regression` | `dv_log.py regression --log-dir <目录>` | 逐日志明细（test/seed/状态/代表签名）+ 按 test 判 `ALWAYS_FAIL`/`FLAKY`/`PASS` + 重跑命令 |
| 调试 | `dv_log.py signature --log <日志> --line <N>` | 解释某一行被归到哪个签名、泛化后的消息 |

约定：默认输出 JSON（便于模型消费），`--text` 给人看；`--out` 落盘；`log.regression --out-csv` 写 `failures.csv`。签名归并见 `SIGNATURE_RULES`，匹配不到归 `OTHER` 并保留原始消息——**不猜根因**。

## xverif 工具族（github.com/BLANK2077/xverif）

| 工具 | 职责 | 典型命令 |
|---|---|---|
| xdebug | 查设计库与波形库事实 | 见 `waveform.md` |
| xbit | 确定性 bit/literal/slice 计算（SV 语义，不读 RTL） | `xbit eval "{expr}" --var a=8'hA5` / `xbit slice "32'hdeadbeef" 15 8` / `xbit conv "8'shff"` |
| xentry | 多拍 byte fragments 域段解析 | `tools/xentry decode`（配 `entry.yaml` + `fragments.jsonl`） |
| xloc | UVM 日志位置压缩与恢复，降 token | `tools/xloc compress --input sim.log --output sim.log.xloc.jsonl` / `xloc stats sim.log` / `xloc resolve L_00000001` |
| xberif | 项目 summary cards，控上下文大小 | `xberif brief --mode debug` / `xberif get {topic}` / `xberif detail {topic}` |
| xsva | SVA 编译为结构化 IR 并解释 | `xsva list --file tb/assertions.sva` / `xsva explain --file ... --property ...` |
| xcov | 查 VCS/Verdi coverage database | 见下方「覆盖率后端 xcov」 |
| xverif-mcp | 统一 MCP 入口 | `tools/xverif-mcp`（FastMCP server） |
| xeda-runner | 白名单 EDA 命令执行器 | `xeda-runner run --action sim --target compile --option TEST=smoke` |

xloc 的价值：把 `UVM_ERROR /project/tb/env/scoreboard.sv(238) @ 100ns: ...` 压成 `UVM_ERROR L_00000001 @ 100ns: ...`，需要时再用 `xloc resolve` 还原。调试长日志时先 compress 再看，最后只还原相关条目。

## dv_tools（github.com/mryellowbread/dv_tools，本地 Python 工具包）

| 模块 | 用途 | 命令 |
|---|---|---|
| log_analysis.py | 按 JSON 配置的正则匹配日志并抽取上下文 | `python log_analysis.py -c config.json -f {log}` |
| regression_analysis.py | 批量分析回归日志、错误分类、生成重跑命令 | `python regression_analysis.py -c config.json -d {log_dir}` |
| sv_analysis.py | 由 ctag 构建 SV 类依赖树 | `python sv_analysis.py -c config.json -f {sv_file} -t {tags_file}` |
| common_tools.py | 配置与文件通用函数 | 被上面三个模块调用 |

`regression_analysis.py` 的重跑命令模板（配置 `regression_analysis.rerun_command_template`）可直接用于批量重跑失败用例。

## 覆盖率后端 xcov

| 动作 | 命令 |
|---|---|
| 打开 | `printf '{"api_version":"xcov.v1","action":"session.open","target":{"vdb":"{vdb}"},"args":{"name":"{sess}"}}' \| tools/xcov --json -` |
| 列出 test | `printf '{"api_version":"xcov.v1","action":"tests.list","target":{"session":"{sess}"}}' \| tools/xcov --json -` |
| 覆盖率指标 | `... "action":"metrics.list" ...` |
| scope 概览 | `... "action":"scope.summary" ...` |
| 子 scope | `... "action":"scope.children","args":{"path":"{path}"} ...` |

其它覆盖率的获取方式（无 xcov 时）：

- VCS：`urg -dir simv.vdb` 生成报告，`urg -full` 看逐点覆盖；
- Verdi：`verdi -cov` 或从 `merged.vdb` 导文本报告；
- Questa：`vcover report -details`。

## SVA 后端 xsva

`xsva scan --file {sva}` 出语法分布，`xsva list --file {sva}` 列属性，`xsva explain --file {sva} --property {prop}` 出确定性语义解释，`xsva parse --file {sva} --property {prop} --emit timeline-ir` 导 IR。

写新断言前先 `scan` 看现有风格；读不懂的断言先 `explain` 再改，不要凭猜测改语义。

## EDA 命令执行器 xeda-runner

配置文件 `.xeda-runner.yaml`：

```yaml
shell: bash
workdir: /proj/nic/work
init_steps:
  - source env/setup.sh
  - cd $WORKDIR
actions:
  sim:
    targets:
      compile:
        command: make -j8 compile
        allowed_options: [TEST, SEED]
      run:
        command: make run
        allowed_options: [TEST, SEED, WAVE]
checks:
  - vcs
  - verdi
```

常用：`xeda-runner list-actions`、`xeda-runner describe-action --action sim`、`xeda-runner run --action sim --target compile --option TEST=smoke --option SEED=123`，加 `--dry-run` 可先看命令再执行。

用它的理由：环境快照缓存 + 白名单，避免 agent 拼出破坏性命令，或在没 source 环境脚本的 shell 里误跑。

## 位运算后端 xbit

调试时常用它代替心算：

```bash
xbit eval "rx_data[7:0] == expected" --var rx_data=8'hA5 --var expected=8'hA5
xbit check --expr "valid && ready" --var valid=1'b1 --var ready=1'b0
xbit eval "(1 << 8) - 1"          # 生成 mask
xbit eval "onehot(grant)" --var grant=4'b0010
```

## 无工具时的降级

| 缺什么 | 降级做法 |
|---|---|
| 波形工具 | 读 FSDB/VCD 的文本导出；或用 `grep` 定位日志中的时间点，再让人工确认 |
| 覆盖率工具 | 读 `urg`/`vcover` 生成的文本报告；或读 regression 目录里的 `.txt` 汇总 |
| 日志工具 | 用 `grep -c`、`awk` 统计 UVM_ERROR/FATAL；用 `sort | uniq -c` 聚合错误签名 |
| 位运算 | 用 Python 复算，但要按 SV 语义处理有符号/位宽 |
| 断言解释 | 读 `.sva` 源码 + IEEE 1800 规则人工推导，结论标注为「人工推导」 |
