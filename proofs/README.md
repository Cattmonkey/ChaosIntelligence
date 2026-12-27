# Chaos 纯计算核心的机械化证明

对任意确定型单带图灵机，`Tape.compile` 都能生成一棵有限的 Chaos 函数语法树。生成一次后，同一个函数可接收任意有限输入。它和原机器在同一步停机，输出状态和读写头两侧的每一个格子都能对应。原机器永不停机时，翻译也不会产生虚假的停止结果。

这给出了 **Chaos 纯计算核心在无界自然数与无界执行语义下的图灵完备性证明**。构造只用条件、整数运算和尾调用，无需模型、工具、量子或生物计算后端。另有一条独立的两计数器翻译，对照 [Chaos 指令表解释器](../examples/counter-machine.chaos)。

## 在源码目录复核

使用 [lean-toolchain](lean-toolchain) 指定的 Lean 4.14.0 和 Python 3.9 以上。验证器只用标准库。可将 `lean` 放入 PATH，或将 `CHAOS_LEAN` 设为它的可执行文件路径。若通过已配置的 elan 启动，工具链选择由本目录版本文件决定。

从仓库根目录执行以下命令。第一条严格复核定理，第二条在真实 Chaos 运行时复核样例。

```sh
python3 -B proofs/verify.py
python3 -B -m unittest discover -s tests -p test_mechanized_core.py -v
```

[verify.py](verify.py) 在新临时目录编译两个证明文件，然后运行 [Examples.lean](Examples.lean)。后者用 `Lean.collectAxioms` 检查 15 个主要结论的全部传递依赖，任何公理依赖或编译警告都会让复核失败。验证器再对比重新生成的程序和 [26 组输入及预期结果](vectors.json)。未安装 Lean 时，严格命令返回错误，常规测试会跳过重建并继续执行已保存样例。

### 看一次实际计算

生成二进制加一的完整 Chaos 函数，交给语言命令行运行。下面的临时目录保留生成的源码，便于打开检查。

```sh
work=$(mktemp -d)
python3 -B proofs/verify.py --emit increment > "$work/increment.chaos" &&
  ./bin/chaos run "$work/increment.chaos" --root "$work"
```

预期输出为 `{"status":"halted","pc":2,"a":0,"b":41,"steps":8}`。例子里，空白、二进制的 0 和 1 分别用三进制的 0、1、2 表示。最靠近读写头的格子存放在最低位。输入 `111₂` 打包得到 `222₃ = 26`。输出 `1000₂` 打包得到 `1112₃ = 41`。把调用里的预算 8 改成 7 会得到 `fuel_exhausted` 和状态 `(1,0,39)`。再用这个状态调用 `compiled(1,0,39,1)` 就能做完最后一步。

把生成选项改为 `--emit transfer`，可以查看两计数器如何用 75 步将 37 从第一个寄存器转到已有 5 的第二个寄存器，得到 42。

### 把同一个函数交给自举编译器

`--emit-core` 输出可供 [std/bootstrap](../chaos/stdlib/bootstrap.chaos) 处理的源码。`source` 和 `coreSource` 共用同一个 `Term.body`，后者省略类型标注和默认参数，并从 `input` 读取初始状态和预算，显式传入 `used = 0`。可选择 `increment`、`transfer`、`reverse` 或 `loop`。

```sh
work=$(mktemp -d)
python3 -B proofs/verify.py --emit-core increment > "$work/tape.chaos" &&
  ./bin/chaos bootstrap "$work/tape.chaos" \
    --input-json '{"pc":0,"a":0,"b":26,"fuel":8}' \
    --output "$work/rebuilt.chaos" &&
  ./bin/chaos run "$work/rebuilt.chaos" --root "$work" \
    --input-json '{"pc":1,"a":0,"b":39,"fuel":1}'
```

自举报告的 `program.result` 给出八步执行后的状态。最后一条命令复用生成的程序，从第七步的状态续跑，得到同样的 `pc=2, a=0, b=41`，本段 `steps=1`。

常规测试会为四套程序分别生成指令镜像与重写后的可执行镜像。同一套的所有输入复用这两个镜像。四套共有 26 组样例，两条执行路径都要逐项对照 Lean 源机算出的停机状态、寄存器和步数。测试中每套拥有独立的宿主预算，它和纸带或计数器的逻辑步数分别计量。

## 证明结构

| 文件 | 核验的性质 |
| --- | --- |
| [ChaosCore.lean](ChaosCore.lean) | 深嵌入的 `Expr`、`Term` 具有独立解释语义。`switch_eval` 证明有限分发表能静态展开为相等性分支。`Halts` 由有限推导定义。`halts_iff_run` 证明停机等价于存在足够的预算。 |
| 同一文件的 `Counter` | 用 `Fin n` 约束程序计数器和跳址，用自然数表示寄存器。任意合法表的 `inc`、`decjz` 和 `halt` 都能翻译。证明覆盖单步、任意步数、停机输出、发散和分段执行。 |
| [ChaosTape.lean](ChaosTape.lean) | 源机使用两列符号表示向两边无限补白的纸带。目标把它们分别打包成两个自然数。任意有限状态集、至少两个符号的任意有限字母表、向左、向右及原地转移均适用。`read_pack` 证明逐格可读。`universal` 和 `input_output` 给出程序及其完整输入输出性质。 |
| `run_exhausted`、`observed_iff` 与两条 `segmented` | 预算耗尽时恰好走完给定步数，当前状态仍可执行。先判停机，停机本身不消耗预算。生成函数向尾调用传入累计步数，和按剩余预算递归定义的观察结果相同。分段执行并合计步数与一次性执行相同。 |

## 可信边界

Lean 内核检查的是上面定义的函数语法树及其数学语义。图灵机到语法树的编译和停机等价是对所有机器的结论。它不提供判定任意程序是否会停机的算法。

[运行时测试](../tests/test_mechanized_core.py) 用 Lean 的源机器计算预期值，把目标树打印成可执行的 Chaos 源码，分别用真实求值器、格式化后的程序、可执行镜像运行。两计数器还与独立解释器对照。纸带另测 0 到 31 的二进制加一、10 个分段边界以及大整数。测试覆盖的打印器、解析器、优化器和宿主实现仍需工程验证。生产运行继续受时间、内存、数值和步数等资源限制，模型行为、工具效果与自动改写的正确性也在定理范围之外。
