# 仿真器映射

命令模板占位符：`{top}` 顶层模块、`{file_list}` filelist、`{simv}` 仿真可执行文件、`{test}` UVM test 名、`{seed}` 随机种子、`{wave}` 波形文件、`{log}` 日志文件、`{plusargs}` 额外参数。

## VCS（Synopsys）

| 动作 | 命令 |
|---|---|
| 编译 | `vcs -full64 -sverilog -f {file_list} -top {top} -o {simv} -debug_access+all -assert svaext` |
| 运行 | `{simv} +UVM_TESTNAME={test} +ntb_random_seed={seed} +fsdbfile={wave} +fsdbdumpvars -l {log} {plusargs}` |
| 回归 | 逐 test×seed 调用运行命令，或用项目 `make regression` |
| 波形 | 运行期加 `+fsdbfile={wave} +fsdbdumpvars` |
| 清理 | `rm -rf {simv}.daidir {simv}.vpd {wave}` |

常用开关：

- `-debug_access+all`：允许波形与调试器访问，缺它 xdebug/NPI 会查不到信号。
- `-assert svaext`：开启 SVA 断言（部分版本需要 `-assert svaext` 或 `-assert full`）。
- `+ntb_random_seed=N`：固定种子；回归时用 `-ntb_random_seed` 传多个种子。

## Xcelium（Cadence）

| 动作 | 命令 |
|---|---|
| 编译 | `xrun -64bit -sv -f {file_list} -top {top} -elaborate -access +rwc -assert svaext` |
| 运行 | `xrun -64bit -R -svseed {seed} +UVM_TESTNAME={test} -input probe.tcl -access +rwc -l {log} {plusargs}` |
| 回归 | `xrun -f run_regression.f`，或逐 test×seed 调用运行命令 |
| 波形 | 运行期加 `-access +rwc`，用 `-shm` 或 `shm://` 存波形 |
| 清理 | `rm -rf xcelium.d xrun.history xrun.log {wave}` |

注意：Xcelium 用 `-svseed` 而不是 `+ntb_random_seed`；UVM test 名同样是 `+UVM_TESTNAME=`。

## Questa（Siemens）

| 动作 | 命令 |
|---|---|
| 编译 | `vlog -sv -f {file_list} -top {top}` + `vlib work` + `vmap work work` |
| 运行 | `vsim -c -sv_seed {seed} tb_top -do "run -all; quit -f" +UVM_TESTNAME={test} -l {log} {plusargs}` |
| 回归 | `vsim -c ... -do run_regression.do` |
| 波形 | 运行期加 `+WLF={wave}`（或 `+WLF` 用默认名） |
| 清理 | `rm -rf work transcript vsim.wlf {wave}` |

注意：Questa 的 test 名是 `+UVM_TESTNAME=`，顶层名通常来自 `tb_top`；波形默认 WLF，VCD 需 `+WLF` 之外再 `vcd` 记录。

## Icarus Verilog（轻量/无商业许可）

| 动作 | 命令 |
|---|---|
| 编译 | `iverilog -g2012 -s {top} -o {simv} -f {file_list}` |
| 运行 | `vvp {simv} +UVM_TESTNAME={test} +ntb_random_seed={seed} {plusargs}` |
| 波形 | 运行期加 `+vcd` 或 `-fst`（编译加 `-g2012`） |

注意：Icarus 对 UVM 支持有限（部分 class/randomization 特性不支持），只用于小规模冒烟，不做覆盖率签核。

## 跨仿真器差异速查

| 事项 | VCS | Xcelium | Questa | Icarus |
|---|---|---|---|---|
| 随机种子 | `+ntb_random_seed=N` | `-svseed N` | `-sv_seed N` | `+ntb_random_seed=N` |
| 波形 | FSDB | SHM/FSDB | WLF/VCD | VCD/FST |
| 调试访问 | `-debug_access+all` | `-access +rwc` | `-voptargs=+acc` | 无 |
| 断言 | `-assert svaext` | `-assert svaext` | `-assert svaext`（需 vsim 支持） | 不支持 |
| 顶层指定 | `-top` | `-top` | 编译 `vlog -top` | `-s` |

## 建议

- 正式回归固定用一个仿真器，跨仿真器结果不直接可比（随机化与调度差异）。
- 换仿真器时先跑冒烟用例确认 UVM 环境、断言、波形 dump 都正常，再上回归。
- 项目已有 `Makefile` 时优先 `make compile` / `make run`，映射表只作兜底。
