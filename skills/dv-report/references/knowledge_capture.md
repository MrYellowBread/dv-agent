# 经验条目格式与回灌判定

## 1. 什么算「值得回灌」

满足两条之一就值得写回 skill：

- **可复用**：下一个项目/下一个模块会再遇到，且处理方式不因项目而变。
- **易复发**：花过明显时间排查、且下次不看文档还会再犯一遍。

不值得回灌：一次性的操作失误、只在本项目成立的路径/账号/机器名（写进项目内 `.dv-agent/`）、已经在别处记录过的通用编程常识。

## 2. 条目格式

写在目标 skill 的 `references/` 文件末尾，条目之间空一行。编号带 skill 简称便于检索。

```markdown
### [DV-SIM-003] 回归并发时产物目录互相覆盖

- **类别**：流程约定
- **现象**：并发跑几小时后，部分 test 的日志缺失或内容错乱。
- **根因**：产物文件名只用了 test 名，多个 shard 的同名用例写进同一目录。
- **正确做法**：产物文件名统一为 `<test>__seed<seed>`，并发再拼 shard id；写盘前先校验目标目录唯一性。
- **适用范围**：所有并发回归场景。
- **证据**：`.dv-agent/regression/<日期>/results/summary.csv`（行数少于计划条数）。
- **写入位置**：`.dv-agent/knowledge/regression_conventions.md`（项目级，默认）或 `dv-sim-regression` skill 的 `references/regression_setup.md`（通用条目，已评审）
- **记录日期**：<日期>　**来源**：<项目/模块>
```

字段要求：

| 字段 | 要求 |
|---|---|
| 编号 | `<SKILL>-<序号>`，全局唯一，不复用 |
| 类别 | 协议坑 / RTL 怪癖 / 调试手法 / 工具用法 / 流程约定 |
| 现象 | 可观察到的客观现象，不写主观感受 |
| 根因 | 一句话说清为什么发生 |
| 正确做法 | 可执行的动作，含命令或配置片段 |
| 适用范围 | 什么条件下适用、什么条件下不适用 |
| 证据 | 日志/波形/结果文件路径，没有证据就不要写成结论 |
| 写入位置 | 目标 skill 与文件 |
| 记录日期 / 来源 | 日期与项目名 |

## 3. 回灌到哪个 skill：判定表

| 经验类型 | 回灌目标 | 建议落点 |
|---|---|---|
| 协议握手/时序的坑 | 看是激励侧还是检查侧 | 激励侧 → `dv-stimulus`；比对/规则侧 → `dv-checker` |
| 环境搭建、filelist、UVM 版本、bind 绑定 | 环境侧 → `dv-tb-env`；与回归调度相关 → `dv-sim-regression` | 对应 skill 的 references |
| 随机化约束求解、场景设计 | `dv-stimulus` | `references/` 下的激励类文件 |
| scoreboard / 参考模型比对坑 | `dv-checker` | 同上 |
| 覆盖模型、bin 定义、ignore 使用 | `dv-coverage` | 同上 |
| SVA 语义、序列/属性写法、disable iff | `dv-assertion` | 同上 |
| 仿真器差异、回归调度、seed、CI 接入 | `dv-sim-regression` | `dv-sim-regression` skill 的 `references/regression_setup.md`、`compile_fix.md`、`eda_runner.md` |
| 收敛判据、遗留处置、稳定性判定 | `dv-closure` | `dv-closure` skill 的 `references/closure_criteria.md`、`stability.md`、`hole_filling.md` |
| 报告模板、数据口径、追溯纪律 | `dv-report` | `dv-report` skill 的 `references/report_templates.md`、`knowledge_capture.md` |
| 工具链解析、后端选择、降级策略 | `dv-toolchain` | `dv-toolchain` skill 的 `references/` 下对应文件 |

判定顺序：**先问「下次谁会踩到」**——是写激励的人、写 checker 的人，还是跑回归的人。答案就是目标 skill。同一经验涉及多处时，正文写在主要责任方，其他地方加一行指针。

### 落点分两级：先项目侧，再 skill 侧

| 级别 | 落点 | 适用 | 门槛 |
|---|---|---|---|
| 项目级（默认） | `.dv-agent/knowledge/<主题>.md` | 只在本项目/本模块成立的经验：特定 IP 的怪癖、某协议的私有约定、某工具链在本机的坑 | 无门槛，随时可写 |
| skill 级（提升） | 目标 skill 的 `references/<文件>.md` | 跨项目通用的方法论与判据 | 满足「通用」判定，且经评审 |

「通用」判定（三条全满足才算）：①换个项目同样成立；②不含项目私有信息（路径/账号/模块名/IP 专有约定）；③其它项目的人看了能直接照做。

不满足就不要提升——把项目私有信息塞进共享 skill 会污染所有人的上下文，且升级 skill 时容易分叉。

## 4. 回灌自检清单

写完逐项核对：

- [ ] 条目编号唯一，格式 `<SKEL-###>`。
- [ ] 现象与根因都是客观描述，没有「可能」「大概」这类模糊词。
- [ ] 正确做法是可执行动作，含具体命令、配置项或文件路径。
- [ ] 适用范围写清楚了「不适用」的情况。
- [ ] 证据路径真实存在，且指向的是原始材料而不是本报告。
- [ ] 写入的是 skill 的 `references/` 下文件，不是 SKILL.md 正文（正文有长度上限）。
- [ ] 已判断落点级别：项目私有经验写 `.dv-agent/knowledge/`，只有通过「通用」三判定的条目才提升到 skill。
- [ ] 条目内容与目标 skill 的领域一致，没有串门（编译坑不要写进 dv-coverage）。
- [ ] 在本次报告的「经验回灌」小节列出条目编号与落点，能一一对应。
- [ ] 同一经验没有在多个 skill 里重复全文（除指针）。

## 5. 常见反模式

- 只在会话里说「记下来了」：没落盘 = 没回灌。
- 把整个调试过程复制进 references：只写「现象 → 根因 → 正确做法」，过程留在 `.dv-agent/evidence/`。
- 把项目私有信息（机器名、账号、绝对路径）写进通用 skill：这些属于项目 `.dv-agent/`。
- 条目写成无信息量的口号（如「注意随机性」）：没有现象与根因的条目直接删掉。
- 回灌了但没在报告里列出：别人无法确认这条经验已被吸收。
