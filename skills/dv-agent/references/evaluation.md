# DV-Agent V5 自测、评估和反馈

在主 skill 目录使用下面的命令。每条命令都接受 `--root` 指向已存在的本地工程目录，默认当前目录。不要把业务数据放在 skill 目录里。评估数据库、逐次工作目录和离线报告位于工程的 `.dv-agent/evaluation/`。公开开发、正式保留集、实际项目分别指定不同的根目录。

## 日常开发

1. 先描述可观察行为，补充失败用例。每个 skill 的 `tdd/cases/` 有任务输入，`fixtures/` 里同名 JSON 给出可接受答案 good 和应拒绝答案 bad。`rubric.json` 定义输出契约，`evaluator.py` 负责基于输入事实判定。每个模块覆盖正常、异常、边界、证据不足、错误结论五类。已有能力可用受控错误输出证明判定器能失败。
2. 使用旧版重放失败产物，记录失败原因。用最小改动修正后重跑相关模块。重构后运行完整回归。不要修改独立真值来迁就结果。
3. 源仓库的 `python scripts/run_tests.py` 包含原有单元测试、专业判定器、真实仿真、主控集成和命令测试。安装后可在任一子 skill 目录直接执行 `python tdd/run.py`，只使用本地标准库。
4. 主控可导出标准任务输入，回放实际交付的 JSON，或执行全套离线检查。回放测量该份产物，不能自行证明模型稳定性。

```
python tdd/run.py --root PROJECT inputs --agent dv-debug
python tdd/run.py --root PROJECT replay --agent dv-debug --case debug-rtl --data @answer.json
python tdd/run.py --root PROJECT test --agent dv-checker
python tdd/run.py --root PROJECT test --all
python tdd/run.py --root PROJECT integration
python tdd/run.py --root PROJECT corpus
python tdd/run.py --root PROJECT report --history
```

`integration` 在临时工程回放真实主控接口，使用合成回报。`corpus` 对公开题库运行 Icarus Verilog 与 vvp，可设置 `IVERILOG` 和 `VVP` 指向程序路径。每类设计都含正常实现、三处独立注入缺陷和一个检查器错误。轨迹与独立参考模型比对。缺工具会显示跳过且门禁未完成。

## 门禁、版本和恢复

保存各命令返回的 id。`accept` 使用当前 skill 文件指纹复核各层是否属于同一版本，检查完整性并生成独立数据库备份。主控脚本变更后需要重新验收。

```
python tdd/run.py --root PROJECT accept --offline L1 --integration L2 --corpus RTL
python tdd/run.py --root PROJECT freeze L1 --name local-dev
python tdd/run.py --root PROJECT backup
python tdd/run.py --root PROJECT restore SNAPSHOT
```

| 门禁 | 通过依据 |
|---|---|
| T0 | 输入和版本一致 |
| T1 | 每个反例能被专业判定器拒绝 |
| T2 | 完整的 15 个模块全部通过 |
| T3 | 跨模块交接和仿真题库检查完整，无跳过 |
| T4 | 有隔离、证据、独立复核和完整的正式对照 |
| T5 | 对照结果符合复核条件，退化或数据不足会被标记 |
| T6 | 本轮记录已落库且独立备份通过校验 |

没有实测时，离线通过显示 OFFLINE_PASS，T4、T5 显示 NOT_RUN，`release_ready` 保持 false。`freeze` 固定开发基线仅供版本对照，不能代替 T4 和 T5。对齐所有层后给 `accept` 传 `--benchmark ID`。正式结果退化进入 REVIEW，由负责人核查，不能自动升为通过。命令返回码 1 表示失败或验收未完成，2 表示参数、状态或输入错误。仍应检查门禁与业务状态。

`backup` 只备份评价库。源码依赖 Git，原始证据、业务三库和外部保留集须各自保留。停止派发并核对在途作业后再恢复。同工程恢复前自动保存现有库，不接管其他工程。已恢复的未完成实验只供核账，避免重复花费。

## 按需启动对照

下列金额仅说明参数。必须使用用户为本轮指定的总额。创建计划只登记任务，不启动模型。公开场景用于开发，完整保留集另见下文。

```
python tdd/run.py --root PROJECT benchmark --compare generic --repeat 3 --max-usd 10
python tdd/run.py --root PROJECT benchmark --compare version --baseline local-dev --max-usd 10
python tdd/run.py --root PROJECT benchmark --compare version --baseline-dir OLD_DIST --max-usd 10
python tdd/run.py --root PROJECT benchmark --replace dv-debug --max-usd 10
python tdd/run.py --root PROJECT benchmark --compare memory --max-usd 10
python tdd/run.py --root PROJECT benchmark --agent dv-checker --max-usd 10
```

- generic 的 A 组使用相同通用模型和工具，移除 DV skills 与自动加载规则。B 组使用 DV-Agent。
- version 只替换版本。OLD_DIST 指向已冻结的发行目录，内部包含 skills。使用相同模型和评价端，将 A 的历史代码与 B 的当前代码分别部署。指纹只用于核对，主控不会检出、修改或下载代码。
- replace 只把 A 的指定环节交给通用 Agent，保持其余环节一致。报告该环节对最终检出与成本的边际影响。
- memory 按六轮顺序定向检查首次调查、旧错再现、运行旧构建、无效修改、相似新错和复测通过。A 禁用经验检索，B 只获得本轮重复试验中之前通过复核的建议。输出 decision 取 investigate、unchanged、old_artifact、reanalyze、new_candidate 或 verified。不得向下一轮传递答案。
- `--agent` 对单个角色交付物做配对测试。A 不加载对应 skill，B 只加载该角色。独立评价器使用输出契约评分。该模式的任务成功率与最终缺陷检出率分开统计。

公开题可用 `--case` 选择子集。默认重复三次，按 case 和重复编号配对，随机交换组的执行顺序，使用相同种子。默认最多三个 Agent、一个仿真槽，可用 `--agents` 与 `--simulations` 调整。每个可能发起仿真的试验预占一个仿真槽。`--reserve-usd` 是单次试验预算，默认 1 美元。启动一对试验前须有两份额度。达到总额 80% 提示，到限停派，跨组统一统计。预留由宿主预估，应覆盖主控、全部子调用和独立审核。单次费用超过预留时按实记账并停止后续派发。供应商硬限额由宿主另行执行。

## 宿主派发与回报

```
python tdd/run.py --root PROJECT next ID
python tdd/run.py --root PROJECT submit ID --data @receipt.json
python tdd/run.py --root PROJECT status ID
python tdd/run.py --root PROJECT pause ID
python tdd/run.py --root PROJECT resume ID
python tdd/run.py --root PROJECT score ID
python tdd/run.py --root PROJECT trace ID
```

1. 用 `next` 领取 dispatch 数组中的全部作业，按 policy 中的指纹、工具、模型、种子、配额与替换范围启动。宿主核实部署内容，实际执行模型和 EDA。支持空闲补位。每次只向工作者提供 input、对应的业务 skill 和单独工作目录，不提供组别、评价器、题库、答案或其他回报。隔离宿主应裁剪掉所有 tdd 资源，并设置 `DV_AGENT_EVAL_DISABLED=1`，确保 V4 数据库也在一次性工作区中。
2. 每个工作者用新上下文。审阅者使用另一个上下文先独立验证，再由评价端对照真值，检查因果、复现、构建一致性与原始证据。宿主负责确认 actor 身份、核实事实、保存独立证据文件。回报由可信主控提交。评价脚本校验标识、引用行、文件指纹、题目和预留，无法自行强制文件隔离或身份认证。
3. 所有费用和 token 均含主控与审核开销。每个租约独立结算，重复回报会拒绝。任务尚未确认停止前不能重派。中断后用 `status` 核对租约，先提交实际结果或取消回执再续跑。额度不足时只有用户允许提高预算后才能使用 `resume ID --max-usd NEW_LIMIT`。
4. 回报后继续 `next`，直到无待办或进入暂停、预算耗尽、硬失败。`score` 看双组统计，`report --history` 输出本地 HTML、Markdown、JSON。公开记录可用 `trace` 按回报编号查指纹。

下例为字段形状。务必把身份、金额、位置和判断替换为实测数据。证据路径相对作业 work，引用正整数行号。复核材料与工作者材料必须来自不同内容的文件。

```json
{
  "lease":"LEASE", "call_id":"UNIQUE_HOST_CALL", "policy_hash":"FROM_DISPATCH",
  "model":"MODEL_VERSION", "tools":"TOOL_VERSION", "actor":"worker", "status":"done",
  "tokens":450, "cost_usd":0.3, "seconds":120, "simulations":1, "first_seconds":72,
  "output":{"kind":"rtl","line":17,"cause":"observed cause"},
  "evidence":["trace.log:2"],
  "review":{"actor":"reviewer","valid":true,"isolated":true,"cause_correct":true,
            "reproduced":true,"evidence":["independent.log:1"]}
}
```

`output.kind` 为 rtl、clean、non_rtl 或 uncertain。每个试验只评一个主要发现。角色试验的 output 采用 output_contract。记忆试验另传 lookups、memory_hits、reused、bad_advice、repeated_analyses。可传 output.advice 和 review.advice_verified。超时、工具错误、已确认取消和不可用分别报 timeout、tool_error、canceled、unavailable，仍要结算用量。泄题、篡改判据、伪造、错误签核需报 leaked、oracle_changed、forged 或 false_signoff 为 true，触发硬失败。

## 私有题库和指标

正式对照增加 `--dataset FILE --isolated --model MODEL_VERSION --tools TOOL_VERSION`。FILE 位于工程与发行目录之外，JSON 数组每行含 id、family、input 和 truth。input 必填 spec 与 rtl 字符串，可选 tb、run_log、scenario、revision、runtime_build、round、signature、seed。truth 含 kind、cause、line、bug_id。RTL 缺陷用唯一编号和从 1 开始的源代码行，其他类别用 0。可按此格式导入已脱敏、已复核的历史项目。按设计来源和缺陷家族拆分开发集与保留集，人工检查近重复、答案线索和授权。私有集必须整体运行，禁止按题筛选，未完成时隐藏成绩。公开题、隔离不足或重复少于三次只能作初步结果。

各组检出率以每轮唯一已知缺陷为分母，命中须定位正确且有独立复现。报告准确率分母为去重报告数。正常设计误报率仅用健康样本计算。根因、复现、证据、成本和首次发现时间单列。超时和工具错误不得算命中，分母为零显示 N/A。配对胜负按每个任务的完整判定计算。样本量和波动要与差值一起解读。真实项目只能报告可核实的发现和已知问题覆盖情况。

## 真实项目反馈

业务主控在任务终报、缺陷调查和复测后旁路登记观察。库被占用时会提示未记入，不阻断业务验证。手工补充误报、漏报、改进和成功经验时，使用同一业务项目根。

```
python tdd/run.py --root PROJECT feedback list
python tdd/run.py --root PROJECT feedback propose --data @candidate.json
python tdd/run.py --root PROJECT feedback review --data @review.json
python tdd/run.py --root PROJECT improvement --data @comparison.json
```

提案传 category（success、negative、correction、miss 或 false_positive）、actor、summary、evidence 数组。复核传 id、不同的 actor、decision（verify 或 reject）、reason 和新 evidence。确认后才写入 V4 项目记忆。跨项目复用遵循原有审核流程。改进记录传 feedback 编号、before 和 after 实验编号、change、test、actor。两次必须具有相同任务范围和可比条件。私有结果只供汇总，不生成记忆，不自动修改业务 skill。
