# 编译 / 链接 / elaboration 错误分类与排查顺序

## 0. 总排查顺序（先做这五步，再进分类表）

1. **只看第一条 fatal error**：后续报错大多是级联噪声（找不到类型 → 派生类型全报错）。
2. **定错误阶段**：编译期（语法/类型/找不到文件）→ elaboration 期（实例化、参数、bind、层次不匹配）→ 运行期（`UVM_FATAL`、配置找不到、断言未生效）。阶段不同，去查的文件不同。
3. **定位到文件+行号**：报错信息里的 `file(line)` 是唯一入口，不要全局搜索关键字。
4. **一次只改一个变量重编**：同时改多处会引入新的掩盖性错误。
5. **改完必须重跑冒烟**：elaboration 错误常表现为「编译过了但环境没起来」，只重编不冒烟会漏判。

止损原则：超过 2 小时没定位到「第一条 fatal error」的原因，先把环境变量、filelist 顺序、UVM 版本三项核对一遍，再继续看代码。

## 1. 错误分类表

| 类别 | 典型报错特征 | 排查步骤 | 判据 |
|---|---|---|---|
| 缺包 / 找不到文件 | `cannot open file`、`No such file`、`file not found` | ① 检查 filelist 里的相对路径基准目录（以 workdir 为准）；② 检查 include 路径与 `+incdir+`；③ 检查包/库文件的先后顺序；④ 检查是否在仓库子目录里用错相对路径 | 报错从「找不到文件」变成「语法/类型错误」即算修好 |
| 宏未定义 / 宏未生效 | `undefined macro`、代码走进未定义分支 | ① 检查宏定义文件在 filelist 中是否早于使用方；② 检查 `+define+` 拼写与拼写位置；③ 检查宏名是否被同名局部变量遮蔽 | 加宏后行为分支确实切换（看日志分支打印，不是看编译通过） |
| UVM 版本不匹配 | UVM 类型/方法找不到、`uvm_pkg` 内部报错 | ① 核对 UVM 库版本与仿真器支持矩阵；② 检查 `UVM_NO_DEPRECATED` 等宏；③ 检查 `uvm_pkg` 的编译顺序与是否与 DUT 重复包含 | 能单独编译一个最小 UVM 环境；再逐步加回 DUT 与 TB |
| 顶层 / 参数不匹配 | elaboration 报实例化失败、参数个数不对 | ① 检查 top 名与 filelist 中模块名；② 检查 defparam / parameter override 路径；③ 检查接口端口连接与 modport | elaboration 阶段无参数/端口报错 |
| bind 未生效 | 断言或 checker 从未触发、`uvm_report_server` 无记录 | ① 确认 bind 文件在 filelist 中且在 top 之后；② 核对 bind 目标层次路径与真实层次一致；③ 确认 bind 模块不是被优化掉（顶层可达性） | 冒烟日志里能看到被绑对象被求值（哪怕被 disable），`bind` 计数不为 0 |
| 随机化求解失败 | `solve ... before` 失败、`randomization failed`、对象被约束成空 | ① 看约束冲突提示（常见 `inconsistent constraints`）；② 检查是否引用了未随机的变量；③ 检查 `dist` 权重是否全为 0；④ 检查前后置约束是否互斥 | 单条 sequence 连续 N 次随机化不再失败（N 取 5~10，示例） |
| 重复定义 / 包顺序 | `redefinition error` | ① 检查 `include` 与 `import` 是否重复引入；② 检查包被编了两次；③ 检查 filelist 中同一文件重复 | 编译无 redefinition 报错 |
| 位宽 / 类型不匹配 | `assignment width mismatch`、signed 比较告警 | ① 用 `xbit` 按 SV 语义算一遍期望值与实际位宽；② 检查是否把 4-state 值当 2-state 用；③ 检查隐式截断方向 | 算出的期望值与 RTL 实际值在位宽和符号上一致 |

## 2. 阶段速查：报错出现在哪就查哪

| 现象出现在 | 去查 |
|---|---|
| 编译期 | filelist、include 路径、宏、UVM 版本、类型/位宽 |
| elaboration 期 | top、参数、端口、bind、层次路径 |
| 运行期一启动就挂 | `config_db` 设置时序、顶层包导入、复位初始化顺序 |
| 运行期跑到某处挂 | 那一处的断言/检查器/scoreboard，转 `dv-debug` 定位 |

## 3. 记录要求

- 每次修编译问题，把「错误签名 → 根因 → 修法 → 验证方式」写进 `.dv-agent/evidence/<case>/root_cause.md`。
- 反复出现的编译坑要回灌到 `dv-tb-env` 的 references（环境/filelist/UVM 版本类）或 `dv-sim-regression` 的 references（回归调度类），格式见 `dv-report` skill 的 `references/knowledge_capture.md`（需加载该 skill 取其资源基目录）。
- 禁止用「关掉断言」「跳过该文件」的方式让编译通过而不留记录：必须写明跳过原因、影响范围、期限。
