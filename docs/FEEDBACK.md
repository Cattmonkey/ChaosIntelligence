# 用反馈改进程序与语言扩展

当程序得到一个更好的结果，下一轮应该改变什么？Chaos 把决定权留给编程者。

| 允许变化的内容 | 程序怎样决定 | 如何验证 |
| --- | --- | --- |
| 下一步的状态 | `F.run` 或 `F.frames` 把一轮的返回值传给下一轮 | [停下来再续跑](../examples/feedback-machine.chaos)，检查和连续执行是否相同 |
| 动作的价值与控制参数 | 先核对实际执行的动作，再更新价值网络或筛选参数 | [仿生控制与动作归因实验](CIRCUITS.md) |
| 网络的权重 | 训练函数返回一份候选模型，程序选择保留哪一份 | [查看五轮验证结果](#查看五轮验证结果)，找出三次被拒绝的更新 |
| 神经模块与任务的连接 | `P.learn` 先试已有模块和两两组合，再决定是否增添网络 | [神经可塑性与模块生长](PLASTICITY.md) |
| 函数或宏的源码 | `F.refine` 比较候选，通过测试后再决定是否采用 | [改进宏](#在编程时改进宏)，同时检查计算结果和工具调用次数 |
| 项目中可调用的函数库 | `I.learn` 验证组合并提交，`I.recall` 回放后恢复函数 | [函数归纳与复用](INDUCTION.md) |

例如，`amplify!(read())` 应把读数乘三，又要求传感器只读一次。把 `read()` 写三遍，计算结果可能正确，读取次数却已改变。把这两条要求都写进测试，才能区分两个实现。

## 离线入口

在包含源码的仓库根目录运行。Windows 可将 `./bin/chaos` 换为 `.\bin\chaos.cmd`（如已安装命令，也可直接使用 `chaos`）。以下例子都无需密钥或外部设备。

```sh
./bin/chaos run examples/learning-language/main.chaos
./bin/chaos run examples/learning-core/main.chaos
./bin/chaos run examples/feedback-machine.chaos
./bin/chaos run examples/feedback/bell.chaos
./bin/chaos run examples/feedback/reservoir.chaos
./bin/chaos run examples/feedback/online-readout.chaos
```

| 要验证的问题 | 打开源码 | 应见结果 |
| --- | --- | --- |
| 能将学习结果变成可审阅的普通函数吗 | [训练与改写](../examples/learning-core/main.chaos) 和 [初始函数](../examples/learning-core/policy.chaos) | 初始输出 14，独立测试中候选输出 43，第一轮失败，第二轮通过 |
| 宏能否改进自己的求值方式 | [主程序](../examples/learning-language/main.chaos) 和 [初始宏](../examples/learning-language/dialect.chaos) | `before.total=14`，`after.total=42`，两者各读取一次，当前运行仍为 14 |
| 暂停和续跑是否改变结果 | [两计数器机](../examples/feedback-machine.chaos) 和 [指令解释器](../examples/counter-machine.chaos) | 直接执行与续跑都在第 5 步停机并得到 42，另一张表用完预算仍未停机 |
| 测量能否驱动下一条指令 | [Bell 电路](../examples/feedback/bell.chaos) | 两个分支各约 0.5，按首位纠正后第二位为零的概率约为 1，同时输出 OpenQASM 3 |
| 旧输入多久会消退 | [非线性储备池](../examples/feedback/reservoir.chaos) | 八步内两条状态轨迹的最大分量差从 0.5 降到约 0.00251 |
| 多练一次新任务，还是回放一次旧任务 | [等预算实验](../examples/feedback/retention.chaos) · [复现实测与分析](CONTINUAL_LEARNING.md) | 两组各做三次更新，分别检查旧任务退步和新任务误差 |
| 可以只训练读出层吗 | [训练与留出](../examples/feedback/online-readout.chaos) 和 [流式读出库](../examples/feedback/readout.chaos) | 训练 10 步，冻结权重后在不同初值上预测 6 步，留出均方误差约为 0.00000552 |

## 反馈是一个函数

把下一步写成 `step({state,turn})`。它返回 `process_step(state,output,done)`，分别表示下轮状态、本轮可见结果和是否结束。只需这一种形状，即可切换单步、异步流和长期任务。

```chaos example=feedback-controller
import "std/feedback" as F;

fn sense(c) { process_step(c.state, 42 - c.state) }
fn policy(gap) { min([2, gap]) }
fn advance(c) {
  let next = c.state + c.action;
  process_step(next, c.turn, next == 42)
}
let step = F.controller(sense, policy, advance);
let prefix = await F.run(step, 37, 2);
let end = await F.run(step, prefix.state, 4, offset = prefix.output);
[prefix.state, prefix.done, end.state, end.output, end.done]
```

结果为 `[41,false,42,3,true]`。第二次只消耗一轮。示例特意把轮号写入 `output`，其他程序可自己保存已完成轮数，传给 `offset`。有随机数、外部读数或闭包可变状态时，单靠轮号与状态无法保证重放相同。

| 导出 | 语义 |
| --- | --- |
| `F.controller(sense, policy, advance)` | 创建异步转移函数。`sense` 收到完整上下文副本，返回观测后的状态与观测值。若已完成，略过后两步。`policy` 只收到观测值的副本。`advance` 接收 `{state,turn,observation,action}`，返回下一帧。 |
| `F.frames(step, initial, limit, *, offset=0)` | 冷异步生成器。每次拉取最多执行一次转移，轮号从 `offset+1` 开始。没有初始帧，终帧只发一次。 |
| `await F.run(step, initial, limit, *, offset=0)` | 消费同一生成器并返回最后一帧。零轮时返回初态、`null`、`false`。用尽轮数不会伪造完成标志。 |
| `await F.refine(base, module, propose, cases, limit=4)` | 在固定测试下改进项目内一个源码模块，返回候选、基准、最佳报告与尝试记录。 |

轮数与偏移取非负整数。函数、可调用实例、Agent 或异步函数都可以实现回调。回调返回的冷 Task 由任务组接管一层，借来的运行中 Task 会被拒绝，嵌套 Task、生成器和活对象不能充当数据。每次交付前已关闭该步所属的任务组。取消不能撤销外部已经完成的动作。

状态、输出和动作使用 [Process](PROCESSES.md) 的有限 JSON 数据约束，单项最多 40,000 个紧凑 JSON 字符。复数可用 `numeric_encode` 与 `numeric_decode` 跨越边界。控制器的上下文副本与改进循环的测试副本还受 `json_copy` 的深度 32 限制。保存状态时只保存数据，须由调用程序重新提供同一转移函数。将控制器绑定导出为 Process 步进函数，可以让 `sense` 继续接收消息和轮次。普通 `F.run` 不创建持久任务。

对 Agent 指定 `policy` 时，控制器只传观测值。直接让 Agent 担任 `step` 则会交出完整状态。闭包捕获的值、Agent 自己的上下文和已授予的工具仍由调用方管理。控制信息的传递范围与能力授权是两个问题。

## 在编程时改进宏

[宏](MACROS.md) 改变表达式怎样展开。`F.refine` 可以改写已存在的普通模块或宏模块。程序入口和测试入口不能成为目标。每次只替换指定文件的完整源码，保持入口、其余文件和方言版本。编译使用原解析器和宏展开器。

1. 从 `current_program()` 取得当前源码版本，复制 1 到 16 条测试并先测基准。基准全过或预算为零时不调用提议者。
2. `propose` 收到 `{module,turn,source,failed,previous}`，返回完整源码字符串。`source` 是当前最佳版本，`failed` 是从 0 开始的失败索引，`previous` 是上一轮的判定，首轮为 `null`。协议不自动发送测试值、其他文件或真实回执。外部模型仍会收到选中模块的源码，敏感项目应使用本地函数。
3. 对可编译候选执行相同的 `program_probe`。每个用例有新解释器，显式 [fixtures](AGENT_TESTING.md) 可代替真实效果。同一次探测复用已编译入口，候选之间互相隔离。普通编译错误用错误码反馈，取消与资源耗尽中止本次改进。
4. 只有失败集合严格缩小，候选才成为下一轮的基础。已经通过的用例必须保持通过。`history[i].accepted` 表示内部择优，`failed=null` 表示未通过编译。默认最多 4 轮，可设 0 到 16，仍受运行时总预算限制。
5. `passed` 为真才会返回可用的 `candidate`。未全过时它是 `null`，`report` 保留最佳结果。基准已全过则返回原 Program。`baseline`、`report` 都带源码与用例哈希，可核对证据。

示例从一项开始生成加法表达式。首轮把参数直接展开两遍，零输入的结果仍为零，但读取次数变成两次。失败索引 2 触发下一轮引入局部绑定，只求值一次，再生成三个加数。你可以把生成器换成普通异步函数或返回完整源码的 Agent。让模型掌握任务要求时，可在包装函数里主动加入已筛选的规格或诊断。

默认只预览。持久采用使用 [Program](SELF_PROGRAMMING.md) 的 `program_adopt`，需要当前快照、`program.adopt` 和再次验证。旧运行保持原语义，后续运行读取新项目版本，可在[程序历史](PROGRAM_HISTORY.md)中复查。CLI 默认的内存项目随命令退出而消失，采用不会改写磁盘上的 `.chaos` 文件。无源码执行镜像不能反射丢失的原始模块。

这套机制通过 `program_edit` 的 `replace_source` 操作迭代项目的宏和函数。它没有修改解释器、替换标准库或给 Agent 新权限。省略 fixtures 时，程序可以捕获工具不可用的异常并返回后备结果。若需要检查是否有未声明的工具调用，可在用例中写 `fixtures:{}`。有限测试不能证明任意输入的正确性。采用前应审查源代码差异、依赖和真实运行时的效果。

## 让编程助手比较草稿

在 IDE 或 `chaos assist` 中，可以明确要求助手用 `draft.refine` 比较同一模块的多种写法，并给出固定输入、期望和边界条件。例如，在当前项目的 `main.chaos` 调用 `work.chaos` 的 `answer(input)` 时，可以这样提问。

> 请用 draft.refine 改进 work.chaos 中的 answer。输入 0、21、-3 应分别返回 0、42、-6。比较候选，保留调用接口，给我看修改和验证结果。

助手工具最多接收 4 份候选，运行同一个 `F.refine`。通过全部测试后，工具才会把选中的内容放入草稿。原本就通过或候选未全过时，草稿保持原状。助手仍可通过其他显式编辑工具继续工作，后续源码变化会让旧验证记录失效。最终的程序校验只检查结构，用户仍要审阅和应用提案。助手请求按已有模型配置计费。

## 把观测变成函数

运行 `./bin/chaos examples/learning-core/main.chaos`。本地 Agent 传递三组确定性观测，`std/neural` 学习单层线性模型。程序取整参数，为可独立部署的策略模块生成两个候选。[核心编译器](SELF_PROGRAMMING.md#核心编译器的自动自举)从程序树重写候选，`F.refine` 在同一组未参与训练的输入上检查它们。

忽略偏置的第一版未通过。第二版生成 `predict(x) = x * 3 + 1`。输出中的 `history` 给出失败索引和候选散列，`source` 是最终模块源码。没有采用或写盘，`active` 因而仍为 14，`checked` 为 43。参数取整是本例选择的策略，对一般数据应重新设计测试。

### 修改一次输入，检查原函数是否改变

从 0.159.0 起，在目录包里运行以下命令。源码版使用 `./bin/chaos`，安装版使用 `chaos`。已经生成 `chaos-lab` 的读者从第二条开始。

```sh
./chaos quickstart
./chaos run chaos-lab/main.chaos --input-json 14
./chaos run chaos-lab/main.chaos
```

第二条命令传入整数，只调用 `policy.chaos` 中的原函数，返回 `14`。第三条运行完整实验，输出 JSON。打开 `chaos-lab/index.html`，比较「测试结果」「改写记录」「原始观测」。例如，把 `chaos-lab/main.chaos` 中最后一个测试用例的 `input: 2, expect: 7` 改成 `input: 4, expect: 13`。再运行第三条，确认三个用例仍通过。

要重新导出修改后的报告，传入 JSON 字符串 `"report"` 并指定新文件名。macOS／Linux 终端使用以下命令。

```sh
./chaos run chaos-lab/main.chaos --input-json '"report"' --html chaos-lab/second.html
```

Windows PowerShell 调用目录包的 `.cmd` 入口时，用 `--%` 保留后续参数中的转义字符。

```powershell
.\chaos.cmd --% run chaos-lab/main.chaos --input-json \"report\" --html chaos-lab/second.html
```

运行自己的实验副本时要指定文件路径。`run --example evolve` 始终运行随包提供的版本。

## 在反馈循环中训练神经网络

[两层网络示例](../examples/learning-neural.chaos)用六次观测学习两个输入之差的绝对值。运行 `./bin/chaos examples/learning-neural.chaos`。对未参加训练的 `[0.75,0.25]`，预测从约 0.10 变到约 0.55，目标为 0.50。

```chaos example=neural-update
import "std/neural" as N;
let model = [N.dense([[0]], [0])];
let next = N.train(model, [1], 1, 0.5);
[N.predict(model, [1]), next.loss, N.predict(next.model, [1])]
```

输出 `[0,0.5,1.0]`。一次更新同时改变权重和偏置，旧模型仍可直接作对照。

| 调用 | 数据与行为 |
| --- | --- |
| `N.dense(weights, bias, activation="linear")` | 每行权重对应一个输出单元。激活支持 linear、softsign、relu、square。ReLU 在零处导数取零。square 计算 z²，导数为 2z。大输入可能放大数值和梯度。见[结构搜索](STRUCTURE.md)。 |
| `N.predict(model, x)` | 模型为非空层列表，层宽逐层匹配，末层输出一个数。 |
| `N.batch(model, inputs)` | 对 1 至 16 个等宽输入向量做批量预测，按输入顺序返回标量列表。模型结构只检查一次，每个输入仍单独检查。不更新参数。 |
| `N.gradients(model, x, target)` | 反向传播，返回预测、半平方误差、每层的权重与偏置梯度和输入梯度。 |
| `N.train(model, x, target, rate, plasticity=null)` | 单样本梯度下降，返回新模型和更新前的预测与损失。可选命名参数 `plasticity` 为每层学习率乘数，0 冻结参数，1 使用完整学习率。 |
| `N.adapt(model, samples, rate=…, plasticity=null)` | 按顺序用一个任务的监督样本更新网络并返回新层列表。 |
| `N.reptile(model, tasks, rate=…, step=…, plasticity=null)` | 各任务从同一个初值出发，等权合成参数变化，返回共享初值候选和步数记录。参见[跨智能体学习](ADAPTATION.md)。 |

模型是数值记录。可将 `next.model` 作为 `process_step` 的下一状态，保存模型和已读位置，恢复时用 `F.run` 的 `offset` 接续数据。状态仍受 Process 大小限制。此实现适合小型可复核网络。

若每轮收到一批观测，可在异步转移函数中用 `await T.batch(model, inputs, targets = labels, rate = 0.1)` 生成候选。返回记录记为 `step`，其中 `step.loss` 是更新前的平均半平方误差。纯全连接网络可直接用 `N.predict(step.model, x)` 复核。带卷积或 Transformer 的模型需要通过 `std/torch` 运行，见[层的输入布局与梯度](GPU_COMPUTE.md#卷积与-transformer)。

## 查看五轮验证结果

[控制器示例](../examples/torch-controller.chaos)用四个读数判断趋势。`[0, 1, 2, 3]` 对应 `+1`，逆序对应 `−1`。它把两条序列用于训练，用另两条变化更缓的序列选择模型，最后用不参与这两步的一条新序列预测。所有读数来自模拟，不调用模型服务或真实设备。

安装[可选 PyTorch 依赖](INSTALLATION.md#gpu-与-mac-m-系列)后，在源码仓库执行 `./bin/chaos examples/torch-controller.chaos`。先看 `accepted`，再比较 `errorBefore` 和 `errorAfter`。它们是验证集的均方误差，与训练函数报告的半平方误差不同。

下面是一次 `mps:0` 运行的结果，误差保留五位小数。初始验证误差为 `1`。只有候选误差严格下降时才换权重，否则沿用当前权重并将下一轮学习率减半。

| 轮次 | 这轮学习率 | 候选误差 | 保留的误差 | 决定 |
| --- | --- | --- | --- | --- |
| 1 | 0.25 | 0.06863 | 0.06863 | 接受 |
| 2 | 0.25 | 0.58820 | 0.06863 | 拒绝 |
| 3 | 0.125 | 0.16800 | 0.06863 | 拒绝 |
| 4 | 0.0625 | 0.04186 | 0.04186 | 接受 |
| 5 | 0.0625 | 0.05935 | 0.04186 | 拒绝 |

最后输出中的 `rate = 0.03125` 是第六轮会用的值。`prediction ≈ 0.99405` 是保留模型对 `[0, 1, 1.5, 2]` 给出的数值，不能当作准确率。这个实验只演示选择规则，评估真实任务还需要独立测试集。

### 自己取得每一轮的记录

复制示例后，在 `learn` 末尾用下面的表达式替换原来的 `process_step(...)`，让每轮输出公开分数、决策和当时使用的学习率。

```chaos
process_step(state, {turn: ctx.turn, rate: old.rate, loss: step.loss,
  candidate: error, kept: state.error, accepted: accept})
```

保留 `let start = ...;`，从 `let last = await F.run(...)` 开始到文件末尾替换为以下代码，运行副本即可得到五条记录。每轮消费一次 `F.frames`，无需重复训练。

```chaos
var history = [];
async for frame in F.frames(learn, start, 5) {
  await progress_emit("progress", frame.output);
  history = append(history, frame.output)
};
history
```

将副本命名为 `rounds.chaos`。在源码目录运行 `./bin/chaos run rounds.chaos --stream`，可以在[连续事件](REALTIME.md#从运行到追加指导)中找到五条公开进度，成功时最后一条 `run.result` 携带完整列表。去掉 `--stream` 则只输出最终列表。

`F.run` 和 `F.frames` 只在本次运行中传递状态。这里的记录没有保存权重，无法直接用来续训。跨重启续跑需通过[持续进程](PROCESSES.md)等机制保存模型、学习率、验证分数和已读位置。

## 面向不同计算后端

宿主用 `chaos.compute_backends.signal_tool` 接入定宽有限数字记录，用 `qiskit_tool` 注册事先批准的电路、兼容的 BackendV2 和总采样额度。两者复用 Registry、项目权限、取消和运行回执。分别授权 `signal.read` 和 `quantum.sample`。驱动调用可能阻塞，取消已提交的外部作业只会尽力尝试。示例没有启用云端服务。

从源码仓库运行[离线宿主](../examples/feedback/run_backends.py)。第一个命令使用合成记录。第二个命令需要可选 Qiskit、QASM 导入器和 Aer，版本与安装见[后端示例](https://github.com/Cattmonkey/ChaosIntelligence/tree/main/examples/feedback)。

```sh
python3 -m examples.feedback.run_backends
python3 -m examples.feedback.run_backends --aer --hybrid
```

[混合计算](../examples/feedback/hybrid.chaos)把单比特测量频率差作为网络输入。训练只访问五条已知角度的电路。另一个项目拿到冻结模型后，对两个未见角度重新采样，预测返回后才加入目标值。这个实验验证采样与学习接口，样本量不足以推断普遍精度或量子优势。用于生物计算探索的接口只读数值特征，未连接或控制生物设备。

[OpenQASM 3](https://openqasm.com/intro.html) 和 [IBM 动态电路](https://eu-de.quantum.cloud.ibm.com/docs/en/qiskit/classical-feedforward-and-control-flow) 描述了如何将测量值送回经典控制。Bell 示例从同一组门产生数值动作和电路文本。加上 `--input-json 0` 反转触发条件，第二位归零的概率应从约 1 变到约 0。导出只覆盖示例的五个指令位置。具体设备仍需检查门集、动态控制能力与时序。

[Cai 等人的储备池计算研究](https://www.nature.com/articles/s41928-023-01069-w)提供了非线性和衰减记忆的计算视角。[量子储备池反馈研究](https://www.nature.com/articles/s41534-025-01144-4)也讨论了读出与内部记忆的关系。这里采用纯数学模型和合成信号，将状态转移、读出、控制决策分开，便于替换计算函数。两组储备池数据均来自本机数值计算，没有接入生物设备。

候选生成与自动评价分离的思路也可参看 [AlphaEvolve](https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/)。Chaos 中的判定完全由调用方固定的测试及已有程序版本协议完成。群体并行和策略配置的演进分别见[群体计算](SWARM.md)与[行为配置改进](HARNESS_EVOLUTION.md)。
