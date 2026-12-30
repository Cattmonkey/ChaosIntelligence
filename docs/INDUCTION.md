# 从观测中生成可复用函数

一个传感器读到 1、2、3，校准结果分别为 4、7、10。你能确定负数输入的输出吗？`3*x+1` 与 `abs(3*x+1)` 都符合这三次观测。给出一个负数例子，就能排除其中一个候选。

`std/induction` 把提出方案、验证行为和保留函数分开。普通函数、异步函数和 Agent 都能提案。程序用真实样例筛选可执行的 Chaos 函数，把已验证的公共部分保存在项目记忆中。以后可以把它们传给 `map`，也可以组合成下一个函数。

当多个方案都符合观测时，使用 [`explore` 选择新输入，或用 `discover` 发现共享函数](DISCOVERY.md)。两者与下文的学习、编译和召回使用相同的配方。

只提供样例时，可以[自动合成程序](SYNTHESIS.md)。省略 `learn` 的第三个参数，程序会使用已验证配方和训练反例进行搜索，每项只提交一个候选接受留出测试。以下示例显式提供了提议者。

自动合成时可选[根据验收调整搜索](STRATEGY.md)。用 `await I.priors(key)` 复验并取出已有配方。只做实验用 `I.practice`，需要保存函数才用 `I.learn(key,tasks,policy=p)`。

用 `I.validate(task,library={},pool=[])` 复制并校验任务、旧配方与补测输入，得到 `{task,library,pool}`。补测输入不能与训练或验收输入重合。[元学习](COGNITION.md)复用这一步，在调用观测函数前检查数据。

## 先试一次跨进程学习

在仓库根目录选择一个新数据库。默认示例离线运行，不需要模型密钥。

```sh
./bin/chaos run --example library --db ./sensors.sqlite3
./bin/chaos run --example library --db ./sensors.sqlite3 --input-json -3
./bin/chaos run --example library --db ./sensors.sqlite3 --input-json '"reject"'
./bin/chaos run --example library --db ./sensors.sqlite3 --input-json -3
```

| 运行 | 应看见的结果 |
| --- | --- |
| 学习 | `stored`、修订号 1。先学会 `calibrate`，再将其与取绝对值组合成 `magnitude` |
| 重启 | 重新检查整个库。目标函数的 5 个样例全部通过，输入 −3 返回 8，并显示实际生成的源码 |
| 尝试学习新任务 | `rejected`。开始出现饱和的传感器在输入 4 时输出 10，当前两个提议者的组合无法解释它 |
| 再次重启 | 仍为修订号 1，原函数返回 8 |

安装版把命令换为 `chaos`。源码版和安装版默认使用内存数据库，指定 `--db` 才能跨命令保留数据。示例以项目 `workspace` 和键 `sensor.library.v1` 读写，请给实验单独分配数据库。多次学习同名函数会被拒绝，重新开始可使用新数据库。

完整目录包用下面的命令，记忆保存在项目的 `.chaos/cli.sqlite3`。IDE 有单独的项目记忆。省略 `--persistent` 只在当前进程内有效。

```sh
./chaos run --example library --persistent
./chaos run --example library --persistent --input-json -3
./chaos docs show function-induction
```

## 把新函数当成函数使用

下面的代码不读写数据库。前两点确定一个候选斜率和截距，接着在运行时编译它。第三个样例可以检查这个候选。

```chaos example=induce-affine
import "std/induction" as I;

let train = [{input:0,expect:1},{input:2,expect:7},{input:3,expect:10}];
let steps = I.affine(train);
let calibrate = I.compile(steps);
[steps, calibrate(3), map(calibrate, [-3,0,1])]
```

返回 `[[["mul",3],["add",1]],10,[-8,1,4]]`。现在在同一组运算后附加取绝对值和上限。编译的结果是当前解释器里的普通函数。

```chaos example=induce-compose
import "std/induction" as I;

let steps = [["mul",3],["add",1]];
let measure = I.compile(steps + [["abs"],["upper",10]]);
[type_of(measure), map(measure, [-4,-3,0,5])]
```

返回 `["Function",[10,8,1,10]]`。需要单独查看、测试或运行时，`I.program(steps)` 返回同一生成器构造的 Program。它导出 `learned`，以 `input` 作为入口参数。可用 `program_info(p).files["main.chaos"]` 检查源码。直接编译配方不会执行学习或验证，也不赋予它已验证状态。

## 接入自己的任务

把下面的程序保存为 `learn.chaos`，用 `./bin/chaos run learn.chaos --db ./lab.sqlite3` 运行。再次运行将复用已有函数。真实项目可以把学习和调用放到不同的入口中。

```chaos
import "std/induction" as I;

let key = "lab.functions";
let name = "deviation";
let initial = await I.recall(key,name);
if initial.status == "missing" {
  let job = {name:name,
    train:[{input:1,expect:4},{input:2,expect:7}],
    holdout:[{input:-2,expect:5},{input:4,expect:13}]};
  fn line(c) { I.affine(c.train) }
  fn magnitude(c) { [["abs"]] }
  let result = await I.learn(key,[job],{linear:line,absolute:magnitude});
  if result.status != "stored" { throw result } else { null }
} else { null };
let saved = await I.recall(key,name);
map(saved.call,[-3,0,2])
```

预期得到 `[8,1,7]`。读取需要 `memory.read`。提交还需要 `memory.compare_exchange`。`learn` 和 `recall` 返回冷任务，要在具有运行宿主的 CLI、IDE 或 SDK 项目中等待。仅使用纯求值器时可使用 `affine`、`compile`、`program`。

### 提议者知道什么

每个提议者只收到一份 `{id,train,library}`。其中 `library` 把已验证的名称映射到展开的运算列表，也包括同一批中前面通过的任务。不会传入当前任务的留出数据、历史训练数据或程序句柄。提议者可以直接返回一个配方，也可以返回一个产生配方的冷任务。自定义回调在原项目权限下运行，可能自行捕获上下文或产生外部效果。要隔离答案，需让宿主控制回调和数据来源。

[可运行示例](../examples/feedback/library.chaos)默认使用两个确定性提议函数。可选的 `--input-json '{"useModel":true}'` 会将其中一个换成真实模型，按 `function-induction` 路由和 `planner` 角色请求，每个任务一次，可能计费。请使用新的实验库。模型无工具，看到训练读数和已验证配方，返回值仅按短 JSON 操作列表处理。模型输出源码、格式错误或操作越界都会使本批失败。调用已经学会的函数无需模型。

### 显式提供提议者时怎样验证和保存

1. 先检查任务和记忆，单个提议者由任务组直接调用，多个提议者通过 [std/swarm](SWARM.md) 并发运行。先枚举单个方案，再枚举不同提议者两两按顺序组合的方案。按提议者名称排序，相同操作列表只测试一次，超长组合跳过。
2. 在已有函数中找出至少含两步的最长相同前缀。如果存在，生成代码直接调用它。满足这个长度条件的相同配方沿用原定义。程序名用内部编号，用户提供的名称和模型文本不会拼进源码。
3. 对每个候选调用 `program_probe` 执行训练和留出样例。所有样例通过才可入选。代价为新增操作数加一次可能的父函数调用，同代价保留首个。它只是结构大小的简单估计。留出样例参与了选择，评估泛化还要另取新输入。
4. 返回的 `tasks` 逐项列出 `winner`、`parent` 和 `attempts`。每次尝试包括来源、展开步数、代价、两组是否通过、首个留出失败的输入和实测值。一个任务无解则返回 `rejected`，不会保存前面通过的部分。
5. 全批通过后用[版本化记忆](STDLIB.md)一次提交，成功返回 `stored`。若其他调用已写入，返回 `conflict` 和当前修订号，调用者可以重新读取再决定。冲突、拒绝时报告中的胜出项均未由本次提交。提议者自行产生的外部效果不随提交回滚。
6. 记忆存放样例、父函数名、剩余操作、来源和程序及用例摘要。每次学习或召回先按顺序重建并回放整个库。摘要用于发现程序或有序用例变化，不能认证作者、名称和训练集切分。损坏或回放失败将报错。命中返回 `ready`、`call`、`program`、`checked` 和摘要等，缺失返回 `missing`。旧名称不可重写，改进版需选新名。

### 规模和边界

- 每库最多 8 项，每批 1 到 3 个任务。可选择自动合成，或显式传入 1 到 3 个提议者。名称为 1 到 64 个字符，不能全为空白。
- 每个任务含 2 到 8 个训练样例和 1 到 8 个留出样例。输入为绝对值不超过一百万的整数，同一任务中不得重复。期望值为绝对值不超过十亿的整数。
- 每个配方展开后为 1 到 6 步。支持 `["mul",n]`、`["add",n]`、`["abs"]` 和 `["upper",n]`。最后一种取当前值与上限的较小值，参数为绝对值不超过 1000 的整数。`affine` 用前两点的差商调用 `round` 取整，再按第一点求截距，系数越界会报错，其余数据交给测试判断。
- 结构上限与运行预算分别生效。多任务、多提议者、大库同时使用可能超过默认 30,000 步。建议先用单任务、小样本验证。拆批后各批单独提交。
- 当前支持有界整数表达式的提议、选择和复用。需要直接改写源模块时使用[反馈与程序改写](FEEDBACK.md)。这里不会覆盖当前源码、自动部署到设备或修改解释器。

## 研究实验与局限

在源码仓库根目录运行实验驱动，选择尚不存在的文件名。它通过四次独立 CLI 进程检查持久化，再用 [Chaos 实验程序](../examples/feedback/library-study.chaos)运行 18 个任务。每个任务使用自己的记忆键。所有参数、预测和期望值保存在 JSON 中。

```sh
python3 -m examples.feedback.library_study --html library.html > library.json
```

斜率取 2、3、4，截距取 −1、1。目标分别是直线、直线的绝对值和输入超过 5 后保持原值的直线。三组都使用线性、绝对值和按训练集中最大读数设上限三种提案。首次训练点为 1、2、3，筛选点为 −2、4。首次独立测试点为 −6、−5、−3、7、8、9，每个任务全部算对才计 1。

| 目标 | 通过筛选 | 首次独立测试全对 | 只拟合直线全对 |
| --- | ---: | ---: | ---: |
| 直线 | 6 | 6 | 6 |
| 绝对值 | 6 | 6 | 0 |
| 区间外饱和 | 6 | 0 | 0 |

首次训练和筛选中没有读数触及上限，无法区分直线和饱和传感器。第二轮给每个任务加入输入 7 的一次读数，保留所有旧定义。由于这条读数已参与训练，第二轮另取 −10、−1、0、5、6、10、20 同时比较新旧函数。旧版全对 12 项，新版全对 18 项。6 项新函数在原函数之后增加上限，其余 12 项沿用原定义。这个对照依赖预先设计的操作集和补测位置，不能说明任意程序都能自我改进。

[DreamCoder](https://arxiv.org/abs/2006.08381) 启发了跨任务提取可复用程序的思路。[LILO](https://arxiv.org/abs/2310.19791) 讨论了程序库压缩和可读性。[Voyager](https://arxiv.org/abs/2305.16291) 展示了可持续积累技能的智能体。这里采用确定性的前缀共享与样例回放，范围限于上述软件实验。
