# Makefile 与 filelist 模板

原则：**命令由 `dv-toolchain` 解析逻辑动作得到**，Makefile 里不出现任何具体仿真器名与开关。项目已有 `make compile` / `make run` 时直接用项目入口（`dv-toolchain` 的三级优先级里「项目原生入口」最优先）。

## 变量约定

| 变量 | 默认 | 含义 |
|---|---|---|
| `TEST` | `smoke_test` | UVM test 名，传给 `+UVM_TESTNAME=` |
| `SEED` | `1` | 随机种子，传给后端对应的种子参数 |
| `WAVE` | `0` | `1` 开波形，`0` 关波形 |
| `TOP` | `tb_<block>_top` | 顶层模块名 |
| `FILELIST` | `filelist.f` | filelist 路径 |
| `SIMV` | `simv` | 编译产物名 |
| `LOG` | `logs/$(TEST)_$(SEED).log` | 运行日志 |
| `WAVEFILE` | `wave/$(TEST)_$(SEED).wave` | 波形文件 |
| `PLUSARGS` | 空 | 额外运行参数 |

## 逻辑动作 → 命令

`dv-toolchain` 的 `resolve` 输出 JSON，关键字段 `command` 里带占位符 `{top}` `{test}` `{seed}` `{wave}` `{log}` `{simv}` `{file_list}` `{plusargs}`。Makefile 用一个小函数把 JSON 里的命令取出来并替换占位符：

```make
PYTHON   ?= python
DV_TOOL  ?= $(DV_AGENT_HOME)/skills/dv-toolchain/scripts/dv_tool.py

define resolve_cmd
$(shell $(PYTHON) $(DV_TOOL) resolve --action $(1) | $(PYTHON) -c "import json,sys; print(json.load(sys.stdin).get('command',''))")
endef

SIM_COMPILE ?= $(call resolve_cmd,sim.compile)
SIM_RUN     ?= $(call resolve_cmd,sim.run)
```

## Makefile 模板

```make
# ---- 变量 ----
TEST     ?= smoke_test
SEED     ?= 1
WAVE     ?= 0
TOP      ?= tb_<block>_top
FILELIST ?= filelist.f
SIMV     ?= simv
LOG      ?= logs/$(TEST)_$(SEED).log
WAVEFILE ?= wave/$(TEST)_$(SEED).wave
PLUSARGS ?=

PYTHON   ?= python
DV_TOOL  ?= $(DV_AGENT_HOME)/skills/dv-toolchain/scripts/dv_tool.py

define resolve_cmd
$(shell $(PYTHON) $(DV_TOOL) resolve --action $(1) | $(PYTHON) -c "import json,sys; print(json.load(sys.stdin).get('command',''))")
endef

SIM_COMPILE ?= $(call resolve_cmd,sim.compile)
SIM_RUN     ?= $(call resolve_cmd,sim.run)

SUBST = $(subst {top},$(TOP),$(subst {test},$(TEST),$(subst {seed},$(SEED),$(subst {wave},$(WAVEFILE),$(subst {log},$(LOG),$(subst {simv},$(SIMV),$(subst {file_list},$(FILELIST),$(subst {plusargs},$(PLUSARGS),$(1)))))))))

.PHONY: all compile run regression wave clean help

all: compile

help:
	@echo "make compile                 编译（逻辑动作 sim.compile）"
	@echo "make run TEST=<name> SEED=<n> 运行（逻辑动作 sim.run）"
	@echo "make wave TEST=<name>        跑例并留波形（WAVE=1）"
	@echo "make regression              按 testcases.txt 跑回归"
	@echo "make clean                   清理产物"

compile:
	@mkdir -p logs wave
	$(call SUBST,$(SIM_COMPILE))

run: compile
	@mkdir -p logs wave
	$(call SUBST,$(SIM_RUN))

wave:
	@$(MAKE) run WAVE=1

regression: compile
	@mkdir -p logs wave
	@while read -r t; do \
		[ -z "$$t" ] && continue; \
		$(MAKE) run TEST=$$t SEED=$(SEED) || exit 1; \
	done < testcases.txt

clean:
	@rm -rf logs wave $(SIMV).* 
```

变量传递说明：`sim.run` 的命令模板里种子参数名各家不同（`+ntb_random_seed=` / `-svseed` / `-sv_seed`），由 `dv-toolchain` 负责映射，Makefile 只传 `{seed}`。

## filelist.f 模板

```text
// 编译顺序：RTL -> interface -> package -> 顶层
+incdir+./if
+incdir+./env
+incdir+./agent/<iface>_agent
+incdir+./scoreboard
+incdir+./seq

../rtl/*.sv
./if/<iface>_if.sv
./env/<block>_env_pkg.sv
./seq/<block>_seq_pkg.sv
./tb_<block>_pkg.sv
./top/tb_<block>_top.sv
```

规则：

- package 文件必须在使用它的顶层之前；`.svh` 只在 package 内部 `include`，不进 filelist。
- RTL 用通配符时确认没有把 TB 目录也扫进去。
- 断言文件（`.sva`）由 `dv-assertion` 阶段追加到 filelist 末尾。
- 覆盖率订阅组件放在 scoreboard 所在 package 里，避免多处 include。

## 冒烟用例通过判据

| 判据 | 检查方式 |
|---|---|
| 编译通过 | `make compile` 退出码为 0，无编译错误 |
| 跑完不挂 | `make run TEST=smoke_test` 退出码为 0，日志无 `UVM_FATAL` |
| 事务被采到 | scoreboard 的 `report_phase` 报 `expected == actual` |
| 环境结束 | 日志出现 UVM 正常结束标记 |

## 与 dv-toolchain 的对应关系

| Makefile 目标 | 逻辑动作 | 说明 |
|---|---|---|
| `compile` | `sim.compile` | 后端原生编译命令，模板已含 `{top}` `{file_list}` `{simv}` |
| `run` | `sim.run` | 模板已含 `{test}` `{seed}` `{log}` `{wave}` `{plusargs}` |
| `wave` | `sim.run` + `sim.wave` | 开波形采集；波形内容查看用 `wave.value` / `wave.scope` |
| `regression` | `sim.regression` | 项目可用 `testcases.txt` 驱动循环，或直接用后端回归脚本 |
| `clean` | `sim.clean` | 清理编译产物与波形 |
