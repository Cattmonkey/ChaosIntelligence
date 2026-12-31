# 神经可塑性与模块生长

一台传感器有横向 X 和纵向 Y 两路读数。Bot 需要同时报告 X、Y 和合计 X + Y。既然前两项都会，第三项就可以直接相加。如果将需求改成 X + 0.5Y，现有连接不够用，Bot 可以保留 X，训练一个小网络去学习剩余的 0.5Y。

`std/plasticity` 把这个过程做成 Chaos 标准库。**每次学习返回一份新状态，原任务仍然指向原来的网络。** 学习时搜索模块之间的连接，调用时可以把一项或多项任务编译为普通函数，交给 [Bot](NATIVE_BOTS.md)、[元学习策略](COGNITION.md)或自己的程序。

## 一分钟看懂一次学习

在源码根目录运行[示例](../examples/feedback/plasticity.chaos)。安装后用 `chaos`，解压项目包用 `./chaos`，Windows 用 `.\chaos.cmd`。下面五条命令各自从已经学会 X 和 Y 的快照开始，离线计算，不保存本轮结果。

```sh
./bin/chaos run --example plasticity
./bin/chaos run --example plasticity --input-json '"compose"'
./bin/chaos run --example plasticity --input-json '"reuse"'
./bin/chaos run --example plasticity --input-json '"budget"'
./bin/chaos run --example plasticity --input-json '"reject"'
```

在输入 `[4,-2]` 上查看 `result.outputs`。所有场景都会保留 `x=4` 和 `y=-2`。

| 输入 | 操作 | 梯度更新 | 结果 |
| --- | --- | ---: | --- |
| 默认 | `residual` | 4 | 训练剩余误差，`blend=3` |
| `compose` | `compose` | 0 | 直接连接两个模块，`sum=2` |
| `reuse` | `reuse` | 0 | 给 X 增加一个任务名，`backup=4` |
| `budget` | `budget` | 0 | 需要新模块，预算不足，保持第二代 |
| `reject` | `reuse` | 0 | 训练时像 X，验收发现限幅，拒绝新增任务 |

`operation` 说明尝试了什么，`reason` 说明是否采纳及原因。Bot 每次只有一轮，失败时返回 `exhausted`。也可把自己的 `{"task":…,"budget":…}` 作为输入。示例起始模型只接受二维向量，自定义任务请使用新的任务名。

## 从空库开始，退出终端后继续学习

若要亲自完成整个实验，选择一个新数据库。每个数字都是提交前预期的记忆版本号。下面是 macOS 或 Linux 源码版的命令，每轮都启动一个独立进程。

```sh
for revision in 0 1 2 3 4 5 6
do
  ./bin/chaos run --example plasticity --db ./plasticity.sqlite3 --input-json "$revision"
done
./bin/chaos run --example plasticity --db ./plasticity.sqlite3 --input-json '"status"'
```

解压版可以逐次执行 `./chaos run --example plasticity --persistent --input-json 0`，将末尾的 0 依次换成 1 至 6。最后换成 `'"status"'` 只读查看。退出后再从同一目录运行即可恢复，项目记忆键为 `lab.plasticity.v1`。重复提交过期版本只会返回 `conflict` 和当前版本号。

前两轮新建 X 和 Y，接着依次组合、复用、相减，再训练一个补足误差的模块。最后一次因容量已满返回 `retained`，所以版本仍为 6。状态查询时，输入 `[4,-2]` 的六项输出按任务顺序为 `4, -2, 2, 4, 6, 3`。这组数字命令保存每轮训练结果。默认的单轮 Bot 示例始终独立运行。

## 从零训练一个可调用函数

模型为 [std/neural](FEEDBACK.md#在反馈循环中训练神经网络) 的全连接层列表。以下程序从两个点学习两倍增益，用第三个点验收，再对两个新输入求值。

```chaos example=plasticity-grow
import "std/neural" as N;
import "std/plasticity" as P;

let state = P.create([N.dense([[0]], [0])]);
let job = {
  name:"gain",
  train:[{x:[1], y:2}, {x:[-1], y:-2}],
  holdout:[{x:[2], y:4}]
};
let r = await P.learn(state, job, rate=0.5, budget=2);
let gain = P.compile(r.state, "gain");
[r.operation, r.updates, gain([3]), gain([-2])]
```

得到 `["grow",2,6.0,-4.0]`。实用程序应先检查 `r.accepted` 再调用新任务。失败时 `r.state` 仍能执行原有任务。

## 零训练预算下组合两项能力

下面显式给出已知的二维模型。模块编号从 0 开始。每项任务通过 `left` 选中一个网络，`right` 为空时直接使用它。否则计算左边的输出加上 `sign` 乘右边的输出。

```chaos example=plasticity-compose
import "std/neural" as N;
import "std/plasticity" as P;

fn axis(i) { {left:i, right:null, sign:1} }
fn sensor(a,b) { [N.dense([[a,b]], [0])] }
let prior = {
  schema:1, generation:2, capacity:2, seed:sensor(0,0),
  modules:[sensor(1,0),sensor(0,1)], routes:{x:axis(0),y:axis(1)}
};
let job = {
  name:"sum",
  train:[{x:[1,0], y:1}, {x:[0,1], y:1}],
  holdout:[{x:[2,-1], y:1}]
};
let r = await P.learn(prior, job, budget=0);
let read = P.readout(r.state, ["x","y","sum"]);
let v = read([4,-2]);
[r.operation, r.updates, v.active, v.outputs.x, v.outputs.y, v.outputs.sum]
```

两个空位都用完了，第三个任务仍能接入。输出为 `["compose",0,[0,1],4,-2,2]`。两个网络各执行一次。换一个输入时重新计算，不复用上一轮的值。

### 由元学习策略决定是否调用

将已有的任务函数交给 `C.bind`。例中手动给出一棵树，实际运行时可替换成 `C.evolve` 复核后的 `state`。当校准信息不足时走暂缓分支。

```chaos example=plasticity-dispatch
import "std/neural" as N;
import "std/plasticity" as P;
import "std/cognition" as C;

let bank = {
  schema:1, generation:1, capacity:2,
  seed:[N.dense([[0,0]], [0])],
  modules:[[N.dense([[1,-1]], [0])]],
  routes:{difference:{left:0, right:null, sign:1}}
};
let policy = {schema:1, generation:1,
              tree:{signal:"ready", yes:{route:"inherit"}, no:{route:"abstain"}}};
fn unused(x) { throw "unexpected route" }
let dispatch = C.bind(policy, {
  fresh:unused, inherit:P.compile(bank,"difference"), observe:unused
});
let a = await dispatch({ready:true}, [5,2]);
let b = await dispatch({ready:false}, [5,2]);
[a.invoked, a.output, b.invoked, b.output]
```

这里的 `ready` 是应用提供的布尔信号，模型不会从任务名称猜测调用条件。结果为 `[true,3,false,null]`。

## 每一轮如何分配计算

1. **检查输入**。训练集与验收集的所有输入都须互异。`[1,0]` 与 `[1.0,-0.0]` 按同一个输入处理。重复任务名会报错。模型、任务和快照均检查结构及数值。
2. **先试已有模块**。使用 `N.batch(model,inputs)` 缓存每个模块在训练集上的预测。单模块只要每个绝对误差都不超过 `tolerance` 就有资格入选。在合格者中优先选平方误差和最小的模块。
3. **再试两个模块的连接**。没有单模块合格时，按模块编号依次尝试不同模块的和、正向差、反向差。沿用同样的误差规则。同分保留最先检查的候选。4 个模块最多检查 4 个单模块和 18 个组合。
4. **按需生长**。仍无解时，比较每个单模块和零输出的训练平方误差和。若有严格改善，保留最好的单模块，新网络学习目标值减去它的输出。否则新网络直接学习原目标。两者都从 `seed` 复制初值，调用 `N.adapt` 按输入顺序训练一遍。只有全部训练样本都能获得一次更新、模块也还有空位时才开训。
5. **一次验收**。用最终组合的实际输出检查训练误差，达标后才检查独立验收点。每个点都达标才能追加任务和必要的新权重。一次失败就保留原状态，不根据验收答案改选第二条连接。

## 接口与持久化

| 接口 | 约定 |
| --- | --- |
| `P.create(seed,capacity=3)` | 创建空库。1 至 4 个模块位置，最多 8 项任务。默认每个网络与种子同形，1 至 3 个全连接层，输入和各层宽度均为 1 至 4，最终输出一个数 |
| `await P.learn(state,task,rate=0.5,tolerance=0,budget=8,plasticity=null)` | 纯数据学习。后四项为命名参数。任务为 `{name,train,holdout}`，名称非空、最多 64 字符。提供 2 至 8 个训练点和 1 至 6 个验收点，格式为 `{x:数值向量,y:数值}` |
| `P.compile(state,name)` | 返回一个接收向量、输出标量的函数。保留编译时的快照 |
| `P.readout(state,names)` | 指定 1 至 8 个互异的已有任务名，返回接收向量的函数。输出 `{outputs,active}`，其中 `active` 为本次执行的模块编号 |
| `await P.revise(key,expected,task,initial=null,…)` | 和 `learn` 使用相同的学习参数。先按版本读取项目记忆，通过验收后才比较版本并原子写入。新键必须传入空库，已有键省略 `initial` |
| [`P.compact(state,probes,review)`](CONSOLIDATION.md) | 搜索更小的共享模块集合并独立复验。返回新快照，无梯度更新 |
| [`await P.consolidate(key,expected,probes,review)`](CONSOLIDATION.md) | 在已有记忆键上执行重构。复验、覆盖和版本检查都通过才写入 |
| `P.snapshot(state)` | 检查完整模块库并返回独立的数据快照 |
| `P.prepare(state)` | 在访问传感器之前验证并冻结模块库。返回输入宽度 `width` 与绑定快照的 `survey(rows)`，后者等价于启用 `guard` 的观测。只在内存中使用 |
| [`P.prepare(state).fresh(rows)`](INVENTION.md) | 只沿用已检查的输入宽度、容量和种子，建立独立的空库观测。返回的 `construct(name,[i,j],limit,extra)` 可从两条输入轴构造投影，再验收一个候选。原库不变 |
| [混合结构](STRUCTURE.md) | 结构搜索验收成功后，`schema=2` 的库允许不同层数和激活。输入宽度保持一致，原有 `compile`、`readout`、`learn` 与重构流程继续可用 |
| [`P.survey(state,rows)`](CURRICULUM.md) | 对一组观测做共享推理，返回未学通道的差距 `gaps` 与旧通道失配名单 `drift` |

`rate` 为正数，`tolerance` 为非负数，默认要求完全匹配。浮点任务宜按业务允许的误差指定容差。`plasticity` 按层设置 0 到 1 的倍率，0 冻结该层，默认全部为 1。它只作用于新训练的网络。

**三个不同的限制**。容量是最多能存多少个网络。`budget` 为每轮最多 0 至 8 次梯度更新。即使为 0，组合搜索、预测与验收也需要计算。语言还有独立的执行步数与超时限制，默认求值器为 30,000 步。较深网络和大量样本合用时可能先触发执行限制。建议按任务分轮，用小模型验证单次开销。

`learn` 返回 `state`、`accepted`、`operation`、`reason`、`route`、`tried`、`updates`、`trainError` 和 `errors`。`tried` 统计检查过的已有连接，`updates` 记录实际训练步数，包含最后未采用的训练。`trainError` 为最大训练绝对误差，没有候选时为 `null`。`errors` 逐点列出验收绝对误差，没有送验时为空。只有 `state` 中的连接已被采用。未通过的 `route` 只供检查。

保存时需要 [项目记忆](STDLIB.md#stdmemory版本化共享记忆) 的 `memory.read` 和 `memory.compare_exchange`。例如在已定义上文 `state` 与 `job` 的程序中，首次写入使用 `await P.revise("meter.bank",0,job,initial=state)`。重启后可用 `M.read("meter.bank")` 读取，`M` 为 `std/memory`。确认 `exists` 后用 `P.compile(cell.value,"gain")` 恢复函数。继续学习时传入读取的 `cell.revision` 和新任务。

- `stored` 表示写入成功，`retained` 表示本轮未写入。状态中的 `generation` 是任务数，存储版本 `revision` 属于记忆键。
- `conflict` 只返回状态和当前版本。先重读再决定如何处理，不自动覆盖其他智能体的成果。
- 保存内容只有种子、参数、路径和版本信息，不含训练样本、活函数或工具权限。请使用可信的项目存储，结构检查无法确认外部权重的来源。

## 对照实验与局限

用源码中的[实验脚本](../examples/feedback/plasticity_study.py)复算，再用 [Chaos 报告](../examples/feedback/plasticity-report.chaos)查看连接、逐轮变化和未通过的案例。每次使用新文件名。

```sh
python3 -m examples.feedback.plasticity_study --html plasticity.html > plasticity.json
```

模拟传感器依次学习 X、Y、X + Y、横向备份 X、X − Y、X + 0.5Y、X + 2Y。每轮用 4 个训练点与 3 个验收点，另用 6 个独立输入重测已出现的每一项任务。六点全部正确才算通过。任务名由调用方提供。

| 方法 | 七轮后通过 | 任务网络数 | 梯度更新总数 |
| --- | ---: | ---: | ---: |
| 共享与重组 | 6/7 | 3 | 12 |
| 每项独立训练 | 7/7 | 7 | 28 |
| 在同一网络连续训练 | 1/7 | 1 | 28 |
| 始终使用第一个网络 | 2/7 | 1 | 4 |

前六项全部通过时，共享方案使用 3 个网络、12 次更新，逐项训练需要 6 个网络、24 次更新。对同一个输入读取全部六项时，共享计算把 9 次模块调用合并为 3 次。这里没有统计种子、路由、搜索与验收开销，不能据此推算总耗时或总内存下降比例。

**两个边界**。第七项在现有连接规则与容量下无法表示。系统没有移除旧任务。另一组实验中，限幅 ±3 的传感器在训练与验收范围内和普通 X 完全一致，验收通过后，独立测试只答对 4/6。旧函数保留和新任务泛化是两件事。

如果多个模块之间存在可利用的冗余，可以显式尝试[重构](CONSOLIDATION.md)。新实验采用不同的任务顺序，使 X − Y、X、Y 三个模块可以压缩为 X 和 Y。这里的 X、Y、0.5Y 在现有连接规则下仍然需要三个位置。

设计借鉴 [Rusu 等的渐进式神经网络](https://arxiv.org/abs/1606.04671) 对既有能力的保留与迁移，以及 [Yoon 等的动态扩展网络](https://arxiv.org/abs/1708.01547) 对按需增加容量的研究。这里实现的是有界标量网络和显式函数组合。实验没有训练大模型、推断未知任务身份或操作真实设备。
