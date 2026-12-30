# 从样例自动合成程序

给出三次测量，输入 1 得到 4，输入 2 得到 7，输入 −2 得到 5。直线 `3*x+1` 能解释前两次测量，却把 −2 算成了 −5。Chaos 会把这次错误记录为反例，尝试在直线后追加绝对值，得到 `abs(3*x+1)`。

你可以只提供数据。搜索、继承和筛选的代码在 [`std/induction`](INDUCTION.md) 中，使用 Chaos 自身实现。这些示例离线运行，无需模型密钥。

如果旧函数在新任务上反复失效，可以[按最近六次验收反馈选择搜索策略](STRATEGY.md)，在继承和从头搜索之间切换，调整下一轮最多尝试的候选数。下文仍使用默认的固定策略。

## 用自己的数据试一次

在源码仓库根目录运行下列命令。安装版将 `./bin/chaos` 换成 `chaos`，项目目录包换成 `./chaos`。替换数组里的整数即可试用其他读数。

```sh
./bin/chaos run --example synthesize --input-json '[{"input":1,"expect":4},{"input":2,"expect":7},{"input":-2,"expect":5}]'
```

传入列表只搜索，不写入记忆。结果中 `tried` 为 2，`steps` 是 `[["mul",3],["add",1],["abs"]]`。直接在 Chaos 里使用下面的代码，可以把这个数据值变成普通函数，再交给 `map`。

```chaos example=synthesis-start
import "std/induction" as I;

let rows = [{input:1,expect:4},{input:2,expect:7},{input:-2,expect:5}];
let r = I.synthesize(rows);
if r.status == "matched" {
  [r.tried,r.steps,map(I.compile(r.steps),[-3,0,3])]
} else { r.status }
```

结果是 `[2,[["mul",3],["add",1],["abs"]],[8,1,10]]`。此时只检查了给出的三条样例。其他函数也可能符合这些观测。

## 一次学习，重启后调用

[完整示例](../examples/feedback/synthesize.chaos)只提供读数和独立验收数据。选择一个新数据库，依次运行下面五条命令。项目目录包将每条命令中的 `--db ./lab.sqlite3` 换成 `--persistent`，保持在同一目录。

```sh
./bin/chaos run --example synthesize --db ./lab.sqlite3
./bin/chaos run --example synthesize --db ./lab.sqlite3 --input-json -8
./bin/chaos run --example synthesize --db ./lab.sqlite3 --input-json '"limit"'
./bin/chaos run --example synthesize --db ./lab.sqlite3 --input-json '"reject"'
./bin/chaos run --example synthesize --db ./lab.sqlite3 --input-json -8
```

| 阶段 | 可核验的行为 |
| --- | --- |
| 初次学习 | 生成距离函数 `abs(2-x)` 和增益函数 `2*x+1`。组合这两者得到 `meter`，通过验收后一次提交三项，修订号为 1 |
| 读取 | 输入 −8，距离为 10，仪表读数为 21。`limited` 尚未登记，返回 `null` |
| 添加上限 | 从额外观测发现旧仪表有时读数偏高。新函数引用 `meter` 并追加上限 9，修订号变为 2 |
| 拒绝一次错误学习 | `drift` 的训练数据符合增益函数，但留出输入 5 应得到 8，实际得到 11。本次返回 `rejected`，修订号仍为 2 |
| 再次读取 | 同一输入 −8，`meter` 返回 21，`limited` 返回 9。原函数的源码保持不变 |

这组命令使用项目 `workspace` 下的记忆键 `lab.synthesis.v1`。省略数据库参数只保留本次进程中的状态。以前保存的名称不可覆盖，重复初始学习请换新数据库。

## 接口和决策记录

### 纯搜索

`I.synthesize(train,library={},budget=10)` 是同步函数。仅 `budget` 必须按名称传入。它不访问项目记忆，也不调用外部工具。调用方可以传入由 Agent 或普通函数提出的配方。

- `train` 是 2 到 8 条输入各异的整数样例。输入绝对值最多一百万，输出绝对值最多十亿。
- `library` 最多包含 8 个名称，每个名称映射到 1 至 6 步操作。允许整数加法、乘法、绝对值和上限，常量绝对值最多 1000。所有配方在搜索前检查。名称和模型返回的文本都不会作为源码执行。
- `budget` 为 1 到 12 的整数，限制实际试算的不同候选数。生成、验证、记忆回放和用户代码仍共享运行时步数和超时限制。接近默认 30,000 步时，减少候选数或拆小任务批次。
- `matched` 表示第一个符合训练数据的候选。`exhausted` 表示预算已用完且仍有待试候选。`unresolved` 表示当前搜索规则没有更多候选。后两种状态的 `steps` 均为 `null`，不返回近似答案。

```chaos example=synthesis-limit
import "std/induction" as I;

let prior = {calibrate:[["mul",3],["add",1]]};
let rows = [{input:-2,expect:5},{input:0,expect:1},
            {input:1,expect:4},{input:2,expect:7},{input:6,expect:10}];
let r = I.synthesize(rows,prior,budget=2);
[r.status,r.tried,r.steps,map(fn(t) { t.errors },r.trace)]
```

返回 `["exhausted",2,null,[2,1]]`。把预算增至 3，程序会再试一次上限修正，得到 `min(abs(3*x+1),10)`。搜索不会把验证不完整的配方当成结果。

每条 `trace` 记录包含配方、来源 `origin`、历史函数名 `parents`、错误数 `errors` 和按输入升序遇到的首个错误 `counterexample`。派生候选的 `fromIndex` 指向此前记录的序号，从 0 起算。根候选的序号引用为 `null`。多个来源给出相同配方时只试算一次，保留首次生成路径。

### 生成与竞争规则

1. 按名称排列旧函数。按输入排序，取每对相邻训练点，尝试求出斜率和截距都符合范围的整数直线。再加入原值和绝对值。只去掉完全相同的操作列表。
2. 用编译出的函数逐个预测训练读数。对当前错误数最少的可扩展候选及并列项，尝试修改。若负数读数只差符号，尝试取绝对值。若预测超过观测到的最大值且期望恰好是该最大值，尝试设置上限。对旧函数或非线性输出，也会尝试重新拟合整数直线。绝对值基础函数即便量纲不同也保留重新拟合的机会。
3. 旧函数间可以按执行顺序组合。优先试一个完整配对，其他配对排在队尾。旧函数直接命中的样例少于两条时，局部修正也排到队尾，给独立生成的方案留出机会。超过六步的组合直接跳过。
4. 第一项训练全对即停止。这里的优先顺序是有界启发式规则，不保证找到最短程序或唯一解。如果多个配方都合理，可用 [explore](DISCOVERY.md) 在额外允许测量的输入中寻找分歧。额外数据必须与最终验收数据分开。

### 持久学习与兼容性

使用 `await I.learn(key,[task])` 自动读取已验证的配方。任务格式沿用[函数归纳](INDUCTION.md)，每项须有名称、训练样例和至少一条输入不重合的留出样例。每个任务先用默认预算搜索，只让一个冻结的候选进入 `program_probe`。失败就结束，不根据留出答案再次搜索。结果中 `tasks[i].search` 是训练轨迹，`attempts` 是最终测试记录。即使搜索返回 `matched`，也要检查整批是否为 `stored`。

同一批前面已通过验收的程序可作为后续任务的继承来源。整批都通过才使用原有版本比较机制一次写入。拒绝或并发冲突不会发布本批的部分成果。记忆仍保存原有格式，读取用 `await I.recall(key,name)`。搜索的 `parents` 记录生成来源，持久化的 `parent` 则表示真正引用的最长已验证前缀，其余操作保存在 `suffix` 中。

显式传入 `I.learn(key,tasks,workers)` 仍走[原有多提议者流程](INDUCTION.md)。它可以比较多个通过留出样例的候选，评估泛化时需另外保留新样例。自动模式下，若人为反复查看验收错误并修改训练数据，也应重新准备独立测试。

## 对照实验

从源码根目录运行以下命令，使用未占用的输出文件名。[实验驱动](../examples/feedback/synthesis_study.py)负责提供数据和独立评分。[交互报告](../examples/feedback/synthesis-report.chaos)展示候选、错误、生成的源码和每题结果。

```sh
python3 -m examples.feedback.synthesis_study --html synthesis.html > synthesis.json
```

用 3 个斜率、2 个截距和 3 种后续变化构成 18 个无噪声整数任务。训练输入为 −2、0、1、2、6。冻结候选后，用独立求值器在 −10、−4、−1、3、4、7、12 上运行，七点全部正确才算该项通过。每个预算从头运行。

| 提供的旧函数 | 试 1 个 | 最多 2 个 | 最多 3 个 | 最多 4 个 | 上限为 4 时总尝试数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 空库 | 0 | 9 | 15 | 18 | 48 |
| 同设备的校准函数 | 0 | 12 | 18 | 18 | 42 |
| 另一设备，截距符号相反 | 0 | 0 | 9 | 15 | 63 |

同设备组提前知道正确的线性校准关系，节约了 6 次候选尝试。这个指标不包含获得旧函数的成本，也不衡量运行耗时。另一设备组仍有 3 项未解出。两项额外反例分别展示正数样例不足时继承旧函数造成的误判，以及有限搜索没有找到平方函数的情况。以上数据不足以推断真实设备、有噪声测量或一般软件工程任务的表现。

### 研究背景

[Solar-Lezama 的反例引导合成](https://people.csail.mit.edu/asolar/papers/Solar-Lezama09.pdf#page=8)讨论用验证器产生反例推动候选改进。这里的反例仅来自有限训练样例，不包含全输入空间的形式验证。[DreamCoder](https://arxiv.org/abs/2006.08381)研究可复用程序库与引导搜索的协同学习。这里采用显式配方继承和确定性排序，没有训练神经搜索器。
