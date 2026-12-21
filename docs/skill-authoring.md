# Skill 写作规范

dv-agent 的 skill 是给模型读的任务说明书，不是给人读的手册。规范围绕一件事：**让模型在正确时机加载、加载后知道做什么、做完知道什么算完、结论有据可依。**

## 文件形态

```
skills/<name>/
├── SKILL.md          # 说明书（唯一必需文件）
├── references/       # 模板、清单、模式库（按需）
└── scripts/          # 该 skill 专属的可执行工具（按需）
```

命名规则：

- 目录名 = frontmatter 的 `name`，kebab-case（如 `dv-debug`）。
- 宿主只识别**一级目录 bundle**（`<root>/<name>/SKILL.md`），嵌套的 `**/SKILL.md` 不会被发现。
- `references/` 里的文件名用小写下划线（`wave_forensics.md`）。

## frontmatter

```yaml
---
name: dv-debug
description: <一句话说明做什么>。触发场景：<场景1>；<场景2>；<场景3>。
whenToUse: <一句话说明什么时候该用它>
metadata:
  stage: debug
  order: 9
  upstream: dv-sim-regression
  downstream: dv-closure
---
```

| 字段 | 要求 |
|---|---|
| `name` | kebab-case，与目录名完全一致（审计强制） |
| `description` | **决定模型会不会在正确时机加载它**，必须包含具体触发场景（用户会怎么说），不能写「本 skill 用于 XX」这种空话 |
| `whenToUse` | 一句话，说明使用前提 |
| `metadata.stage` | 流程阶段名；基础设施用 `entry` / `infrastructure` / `shared` |
| `metadata.order` | 执行顺序；流程 skill 之间唯一 |
| `metadata.upstream` / `downstream` | 上游/下游 skill（逗号分隔），供路由与交接判断 |

> 描述写不好是最常见的失败模式：模型要么该加载时不加载，要么不该加载时乱加载。

## 正文小节（固定顺序）

```
# <中文标题>

## 目标          2~4 条：这个 skill 要达成什么
## 适用边界      什么时候不要用它 / 该交给哪个 skill
## 前置条件      需要的输入文件与工具（用逻辑动作名）
## 工作流程      编号步骤，每步含「做什么」+「这一步做完的判据」
## Done 判据     客观可核对（能用 yes/no 判断）
## 输出格式      落盘文件路径 + 对话里给用户看什么
## 常见陷阱      ≥5 条，每条「现象 → 根因 → 正确做法」
## 参考          列出 references 文件及各自何时读
```

- 顺序不可变：模型按小节预期定位信息。
- `## 适用边界` 是防串门的关键——每个 skill 都要写清「什么时候该交给谁」。
- `## Done 判据` 必须能被核对，不能是「质量良好」这类无法判断的话。

## 写作纪律

1. **中文正文 + 英文命令/标识符**：SV 代码、文件名、字段名、工具名保持英文原样。
2. **不写死工具链**：正文里不出现具体仿真器/波形工具的命令，只说逻辑动作（`sim.compile`、`wave.value`），由 `dv-toolchain` 解析。
3. **不臆造数据**：示例数值必须标注「示例」；用 `<block>`、`<case>`、`<日期>` 占位。
4. **长度**：SKILL.md 正文（不含 frontmatter）≤ 8192 字符，目标 3000~6000；细节推到 `references/`（单文件 1500~4000 字符）。
5. **祈使句、表格优先、不寒暄**。

## 引用规则

| 情况 | 写法 |
|---|---|
| 本 skill 内的资源 | `` `references/xxx.md` `` |
| 其它 skill 的资源 | `` `dv-xxx` skill 的 `references/xxx.md` `` |
| 外部 skill 的资源 | `` `dv_reviewer` skill 的 `references/xxx.md` `` |
| 共享约定 | `` `dv-shared` skill 的 `references/xxx.md` `` |

**禁止**裸跨 skill 路径（`` `dv-xxx/references/xxx.md` ``）：宿主只把**当前加载 skill** 的基目录交给模型，裸路径必然解析失败。`scripts/audit_repo.py` 会把这种写法报为 ERROR。

跨 skill 协作的正确姿势是**在正文里说明关系**（"要查波形命令先加载 `dv-toolchain`"），而不是给出对方目录下的相对路径。

## 与其它 skill 的边界

- 阶段边界按 `skills/dv-agent/references/dv_flow_map.md` 的划分，不要越界做别的阶段的事。
- 共享约定只定义在 `dv-shared`，需要时引用、不复制。
- 经验回灌：项目私有经验写 `.dv-agent/knowledge/`；只有通过「通用」三判定的条目才提升到 skill 的 `references/`（判据见 `dv-report` skill 的 `references/knowledge_capture.md`）。

## 提交前检查

```bash
python scripts/validate_skills.py     # 单 skill 合规
python scripts/audit_repo.py          # 跨 skill 自洽
python scripts/gen_manifest.py --write # 重新生成索引
python scripts/run_tests.py            # 单元测试
```

四项全绿再提交。
