# 参考模型 / 黄金模型的写法与自校验

## 一句话原则

参考模型的**唯一价值**是它和 DUT 用不同的实现路径得到同一个结果。路径相同 = 没有检查价值。

## 合法性判据：期望值来源分四类

| 类别 | 例子 | 是否合法 | 说明 |
|---|---|---|---|
| 独立实现 | 用规格文字重写一份算法、用另一套语言/库实现 | ✅ 首选 | 与 DUT 无共享代码 |
| 标准/黄金模型 | 用标准算法、官方参考模型、已知向量 | ✅ 首选 | 有第三方可信来源 |
| 协议规范条文 | AXI 握手规则、APB setup/access 相位 | ✅ 合法 | 属于规则检查器，不属于数据模型 |
| 按 DUT 逻辑翻译 | 照 RTL 逐行写成 SV | ❌ 反模式 | 与 DUT 同源，一起错，比对必过 |

反模式的识别信号：

- 模型函数里出现和 RTL 一样的变量名、一样的中间信号名、一样的状态编码。
- 模型与 DUT 共用同一个 package 里的 helper 函数。
- 模型是「把 RTL 的 always 块翻译成 SV」而不是「按规格描述算法」。
- 改了 DUT 的 bug 之后模型不用改——说明模型根本没独立。

**处理办法**：能用独立实现就重写；不能重写的（例如行为由 spec 未定义的实现细节决定），就把该检查点降级为「只比对 DUT 不变量」，并在 `checker_spec.md` 里写明「该点期望值不可独立获得」。

## 黄金模型写法模板

```systemverilog
// 1) 纯函数：输入 -> 输出，无副作用，不依赖 DUT 任何信号
function automatic <type> <name>_ref(input <type> in);
  <type> tmp;
  tmp = <independent implementation>;
  return tmp;
endfunction

// 2) 有状态时：显式建模状态，接口与 DUT 解耦
class <name>_ref_model extends uvm_component;
  `uvm_component_utils(<name>_ref_model)
  protected <state_t> state;

  function void reset_model(); state = <init>; endfunction

  function <out_t> step(input <in_t> tr);
    // 只按规格推进，不看 DUT
  endfunction
endclass
```

写作要求：

- 模型状态与 DUT 状态**不共用变量**，不引用 DUT 的任何层次路径。
- 模型接口用「激励语义」描述（写了什么、期望读到什么），不是「DUT 端口语义」。
- 复位由模型自己处理（收到 reset 序列就清状态），不假设 DUT 清得对。
- 模型函数尽量标 `automatic`、无副作用，便于被断言或双模型复用。

## 模型自身怎么被验证（三种手段，至少做两种）

### 1) 双模型比对（cross-check）

写两份**互相独立**的模型（不同算法路径、不同数据结构），逐笔比对两份模型的输出。

- 成立前提：两份模型确实不同源。若两份都从同一份 RTL 翻译而来，这只是把反模式乘二。
- 判据：两份模型在全部定向场景与随机回归里输出完全一致；一旦不一致，先怀疑模型，再怀疑 DUT。
- 适用：算法型模块（CRC、哈希、编解码、定点运算）。

### 2) 与断言互证（mutual proof）

用一条独立写的 SVA 断言检查 DUT 的不变量，断言与模型互不引用。

- 例：模型算出「输出 = 输入的 CRC32」，同时写一条断言检查 DUT 输出位宽/取值范围/与某个已知输入常量相符。
- 判据：模型判定与断言判定在同一次仿真中对同一批事务给出一致结论。
- 优点：断言在 DUT 内部、模型在 TB 内部，两边同时错才互相掩盖。

### 3) 激励无关性检查（stimulus independence）

证明模型输出只由输入决定，与激励的到达方式、时序、随机化程度无关。

做法：

- 同一批输入用两种不同激励方式（定向 sequence / 随机 sequence、不同 seed）驱动，比较模型输出一致。
- 打乱输入到达顺序（事务乱序注入），模型输出集合不变。
- 判据：换 seed、换激励顺序、换 transaction 分组方式，模型输出不变。
- 意义：若模型输出随激励方式变化，说明模型偷看了 DUT 或激励侧状态。

## 补充：已知向量自校验

对有标准答案的算法（哈希、CRC、编解码），在模型里直接内置若干组已知输入/输出向量，并在模型自检阶段先跑一遍：

```systemverilog
  task self_check();
    foreach (known_vectors[i]) begin
      if (<name>_ref(known_vectors[i].in) != known_vectors[i].out) begin
        `uvm_fatal("MODEL_SELFTEST",
          $sformatf("known vector #%0d mismatch at t=%0t", i, $time))
      end
    end
  endtask
```

判据：模型自检在每次仿真开始时通过，否则该模型的所有比对结果不可信。

## 交付前检查表

- [ ] 模型与 DUT 无共享代码、无共享状态变量。
- [ ] 模型期望值来源已分类标注（非「按 DUT 翻译」）。
- [ ] 至少两种自校验手段已实施并有记录。
- [ ] 已知向量自检通过。
- [ ] 模型对复位、非法输入、边界长度的行为已定义。
