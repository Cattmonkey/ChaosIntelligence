# 仿生控制、强化学习与策略遗传

**规划器想走四格，局部控制器只放行两格，设备实际移动一格。哪一层应该学习？**

从仓库根目录运行下面三条命令。默认全程使用本地仿真，无需模型密钥、GPU 或机器人。包含这些模块的目录包可直接运行 `./chaos run --example circuit`，已安装的 CLI 使用 `chaos run --example circuit`。

```sh
./bin/chaos run --example circuit
./bin/chaos run examples/feedback/credit.chaos --config :memory:
./bin/chaos run examples/feedback/agent-heredity.chaos --config :memory:
```

[第一份程序](../examples/circuit.chaos)从位置 4 出发，目标是 10。两层网络从候选中选出 4，两个局部函数并发检查驱动和夹持，驱动最多允许 2。仿真器确认执行 2，测得位置 5。程序保存三条不同信号。

| 信号 | 这一次 | 用途 |
| --- | --- | --- |
| 距离目标还有多远 | 10 − 5 = **+5** | 规划下一步。本例把目标差作为价值网络的状态特征。 |
| 动作效果是否符合预测 | 5 − 6 = **−1** | 重新估计单位动作能移动多远。 |
| 结果是否好于价值估计 | −1 − (−3) = **+2** | 更新已执行动作的价值。未达目标也可能得到正的学习信号。 |

第一轮结束后，程序用实际位移比较三种增益，选出 0.5。第二轮单独测试一个新目标，从 5 到 5.5。控制器把期望移动量 0.5 加上 0.5 的修正，执行 1，预测和观测都为 5.5。这里环境满足预设的线性关系，单个样本足以确定比例。在有噪声、延迟或多种负载的环境里，一次成功不能证明参数可迁移。

## 设计假设与依据

本设计提出一个可检验的工程假设。**在局部控制频繁改变提案时，以确认执行的动作解释观测，以独立测试决定参数能否跨任务保留，可以减少把局部干预误学成环境变化的情况。** 高层策略仍可学习提案的效果，此时应把仲裁器明确纳入高层环境。必须先说明所估计的量，再选择训练样本。

- [运动控制研究笔记](MOTOR_CONTROL_RESEARCH.md)讨论准备活动、额叶与小脑的相互作用、前向预测及肢体感觉反馈。程序从中借鉴了并发准备、预测动作后果和局部约束。各层可以交换信息，同一个函数也可以同时承担多项工作。
- [Option-Critic](https://arxiv.org/abs/1609.05140)研究跨时间步的策略及终止条件。这里用显式有效期和版本表示可复用意图，终止条件由程序提供。
- [深度 Q 网络](https://www.nature.com/articles/nature14236)展示了神经网络近似动作价值的路径。本模块采用标量动作价值、单步更新与周期冻结目标，训练样本、探索和回放次序显式传入。
- [Evolution-Guided Policy Gradient](https://papers.nips.cc/paper_files/paper/2018/hash/85fc37b18c57097425b52fc7afbb6969-Abstract.html)结合进化搜索和梯度学习。这里把任务内的网络更新与跨任务参数筛选拆成两个函数。每个候选可以从相同的初始网络出发，先训练再评分。
- [EvoPrompt](https://openreview.net/pdf?id=ZG3RaNIsO8)和 [Promptbreeder](https://arxiv.org/abs/2309.16797)研究语言模型参与提示演化。Chaos 允许 Agent 提出有界数值向量，由固定程序评分。要改变函数或宏源码，另走[有测试的源码改进流程](FEEDBACK.md#在编程时改进宏)。

这些工作提供设计线索。这里的“大脑、小脑、肢体”表示职责类比，遗传特指软件策略参数的选择和传递。没有模拟生物组织，没有直接修改大模型权重。尚无证据证明本组合普遍优于其他学习算法。

## 一个程序里的三种时间尺度

| 何时运行 | 保存什么 | 由谁决定 |
| --- | --- | --- |
| 新目标、方案到达或旧意图将到期 | 工作键、意图、版本和截止轮 | `plan` 可调用 Agent 或函数，状态持有者用 `adopt` 接纳 |
| 每个控制轮 | 观测、实际动作、预测、残差、奖励和学习记忆 | 局部函数和修正函数并发运行，单一 `advance` 接收仲裁结果，`adapt` 更新记忆 |
| 一组样本或任务结束后 | 参数边界、代次、各候选的分项成绩和来源 | `heredity.step` 比较候选，程序显式选取下轮状态 |

核心转移是 `step({state, turn}) → Task<{state, output, done}>`。这些函数共享[词法任务组](TASKS.md)、[反馈流](FEEDBACK.md#反馈是一个函数)和[持久进程](PROCESSES.md)。无需额外调度器。应用可从 `F.frames` 逐帧读取证据，或将同一个 `step` 导出给 Process。程序把新状态作为值返回，旧状态仍可重放。外部动作已经发生时，重放数据不代表可以再发送一次命令。

### 动作与权限

`circuit_decide(actuators, proposal, correction, limits)` 是纯原语，`C.decide` 是它的别名。四份记录使用完全相同的通道名。每个通道的静态描述为 `{minimum,maximum,unit}`，可直接采用 `robot_info(robot).actuators`。通道数为 1 到 16。单位由调用方保持一致，运行时不转换单位。

```chaos example=circuit-decision
let profile = {drive:{minimum:-6, maximum:6, unit:"grid"}};
let d = circuit_decide(profile, {drive:4}, {drive:0.5}, {drive:[-2,2]});
let stop = circuit_decide(profile, {drive:4}, {drive:0.5}, {drive:null});
[d.action.drive, d.limited, stop.action, stop.blocked]
```

对通道 i，令静态区间为 Aᵢ，局部许可区间为 Lᵢ，提案为 pᵢ，预测修正为 dᵢ。先求 Iᵢ = Aᵢ ∩ Lᵢ，再把 pᵢ + dᵢ 截到 Iᵢ。两层边界由同一次投影满足。任一局部返回 `null` 或交集为空，整个 `action` 为 `null`。格式错误、反向区间、非有限数或漏通道会报错。结果同时保留 `proposal, correction, limits, limited, blocked`。

这条性质只适用于独立的逐通道区间。它无法保证合力、碰撞、动态稳定性或跨轴约束。阻止新动作也不会主动停止正在运行的设备。[Robot](NATIVE_ROBOTS.md) 的能力授权、有效租约、新鲜观察、命令时限、一次准入、停机和独立保护仍需保留。

### 允许规划比控制慢

`C.create(key, actuators, intent, observation, memory=null, ttl=1)` 从第 0 轮、第 0 版开始。工作键为非空且最多 128 字符的字符串，每次独立执行使用不同键。观测是 1 到 64 维数值列表。记忆和检查点必须在 Process 的 JSON 大小预算内。

`C.plan(state, planner, ttl)` 返回冷任务。规划函数只收到 `{turn,revision,observation,intent}`，返回各通道的数值提案。生成草稿时使用发起轮计算截止轮。有效期为 1 到 1000000 轮。当前已完成 t 轮时，仅当 t 小于截止轮，下一轮才可使用意图。状态持有者在轮间调用 `C.adopt(state, draft)`，检查工作键、当前版本、发起轮和有效期，成功后版本加一。多个同版草稿中只可按顺序接纳一个。版本检查依赖单一状态持有者，不能认证外部消息，也不能排除使用旧快照另起一条分支。

下面让规划函数等到局部动作完成后才返回。若控制器偷偷等待了新规划，双方就会互相等待。

```chaos example=circuit-slow-plan
import "std/circuit" as C;
import "std/feedback" as F;
let profile = {x:{minimum:-2, maximum:2, unit:"grid"}};
let s = C.create("demo", profile, {x:2}, [0]);
let gate = channel();
async fn slow(brief) { await channel_receive(gate); {x:-1} }
fn predict(c) { [c.observation[0] + c.action.x] }
fn move(c) {
  {id:c.id, executed:c.action, observation:predict(c), reward:0, done:false}
}
let step = C.controller({x:fn(c){[-1,1]}}, fn(c){{x:0}}, predict, move, fn(c){c.memory});
async with task_group() as group {
  let pending = group.spawn(C.plan(s, slow, 3));
  let first = await F.run(step, s, 1);
  await channel_send(gate, true);
  let next = C.adopt(first.state, await pending);
  [next.turn, next.observation, next.revision, next.expires]
}
```

输出为 `[1,[1],1,3]`。从检查点续跑要传 `F.run(step, next, 2, offset=next.turn)`。每次调用要求 `ctx.turn == state.turn + 1`。在长期 Process 中，可在导出的转移函数里先接纳来自 `ctx.input` 的草稿，再把更新后的状态传给控制器。不要把活动的 Task、Agent 或设备租约写进检查点。

计时单位是控制轮。局部控制不等待尚未接纳的规划，但会等待所有局部检查、预测、执行和本轮学习。任务组正常退出也会等待子任务。耗时的模型提案或跨代评分应放在轮间或独立进程中，避免拖住控制。这里没有硬实时调度保证。

### 一次转移的函数合同

`C.controller(limbs, correct, predict, advance, adapt)` 返回异步转移函数。回调可返回普通数据或一个新建的冷任务。参数以数据副本传入。不要让不可信回调捕获有特权的闭包，数据投影无法隔离函数自身已经拥有的权限。

| 回调 | 收到 | 返回 |
| --- | --- | --- |
| `limbs[name]` | `{name,turn,demand,observation}`，只含本通道需求和公共观测 | 本轮区间或 `null` |
| `correct` | `{turn,observation,intent,memory}` | 完整修正向量，与各局部函数并发计算 |
| `predict` | `{id,observation,action,memory}` | 用仲裁后的动作预测下一观测，维数保持不变 |
| `advance` | `{id,observation,action}` | 恰好包含 `id,executed,observation,reward,done` 的确认记录 |
| `adapt` | `{memory,evidence}` | 下一轮记忆 |

动作标识为 `[key,revision,turn]`。回执中的标识和通道值必须按 Chaos 的严格相等规则完整匹配，含数值类型。奖励为数，终止标志为布尔值。确认执行的命令与传感器测得的物理结果是两项数据。仿真器直接给出二者。真实适配器必须自行核实确认和后续观测，不能用请求内容填补未知结果。

成功帧的 `output` 保存 `status="observed", id, before, decision, prediction, residual, receipt`，轮数加一。意图过期或通道阻止时，分别以 `expired` 或 `blocked` 结束本次运行，原状态不变，不执行、不学习。回执缺失或不符会抛错。模拟设备测试中，只返回传输回执的持久进程进入 `needs_reconciliation`，没有再次发送。标识匹配本身无法证明证据真实，生产设备还需要可信适配器、唯一消息和独立核对。

从持久化帧或在线回调学习时，用 `let t = C.sample(evidence, ["drive"])` 投影需要的通道。它会重新核对观察状态、动作标识、整份已执行动作与回执，拒绝空通道列表、重名或未知通道。输出 `{id,state,executed,reward,nextState,terminal}`。状态为前后观测，动作向量按给定的名字顺序排列，不受记录遍历顺序影响。学习器输入若包含目标，需要对两端观测应用一致的特征变换。跨多条记录去重由调用方按 `id` 完成。

## 价值学习与跨代选择

`std/reinforce` 基于 [std/neural](FEEDBACK.md#在反馈循环中训练神经网络) 的全连接网络。输入按状态、动作顺序拼接，输出单一价值。用 `Q.create(model, rate=0.05, gamma=0.95, sync=8, stateWidth=null)` 创建在线和目标网络。可显式固定状态维度，否则首次学习时绑定。学习率为正，折扣在 0 到 1 之间，同步间隔为正整数。

- `Q.value(q, state, action)` 返回在线估计。`Q.choose(q, state, actions, explore=null)` 返回 `{index,action,values}`。默认取首个最大值，也可指定探索索引。候选来自调用方，下一步可行动作也要重新计算。
- `Q.learn(q, state, executed, reward, nextState, nextActions, terminal)` 返回 `learner, prediction, target, error, loss, synced`。终局目标 y 为奖励 r。非终局 y = r + γ max Q_target(s′, a′)，最大值只在给定的下一步动作上取。用 y − Q_online(s, u) 作为时序差分误差，梯度更新平方损失的一半，满指定步数才替换冻结网络。把返回的 `learner` 传给下一步。
- 只有把确认过的动作送入 `learn` 才具备所需归因。单独调用数值函数时，运行时无法识别向量的来源。高层策略若选择的是提案，可以单独记录提案价值。训练复杂任务还需要探索、采样、回放与独立验证，单步学习不保证收敛。

下面比较三个学习率。每个候选在同一个初始网络上做一次相同的终局学习，然后用另外两个状态的已知目标评分。

```chaos example=circuit-selection
import "std/heredity" as H;
import "std/neural" as N;
import "std/reinforce" as Q;
let s = H.create([0.25], [0.1], [1]);
let network = [N.dense([[0.5,1]], [0], "relu"), N.dense([[0]], [0])];
fn score(c) {
  let q = Q.create(network, rate=c.genes[0]);
  let u = Q.learn(q, [0], [1], 1, [], [], true);
  map(fn(x) { -abs(1 + x*0.25 - Q.value(u.learner,[x],[1])) }, c.cases)
}
let r = await H.step(s, [0.75], [-1,1], score, cut=0, index=0, delta=-0.25);
[r.winner, r.state.genes, length(r.trials)]
```

`H.create(genes, lower, upper)` 定义 1 到 16 维有界软件参数。`H.cross(state, mate, cut, index, delta)` 取父代前 cut 维和配对方后缀，在指定下标加上扰动并裁到边界。上例从 0.75 减去 0.25 得到 0.5。

`H.step(state, mate, cases, score, cut=…, index=…, delta=…, propose=null)` 接受 1 到 16 个比较样本。可选提案函数只收到 `parent,mate,child,lower,upper,generation`，必须返回边界内的等宽数字列表。相同向量按严格相等去重。评分函数并发接收 `{genes,cases}`，返回与样本等长的成绩列表，越大越好。请使用确定性评分并避免并发共享可变状态。

新候选必须对**每一个**不同竞争者在全部项目上不差，并至少在一项上更好。平局或无唯一支配者时保留原参数。这一规则保证固定评分表上已接受的新参数无单项退步，但可能拒绝有用的折中，对未见任务没有保证。返回 `state,accepted,winner,lineage,trials`。每次成功评估代次都会增加，包括保留父代的情况。需要长期审计时，另存 `lineage`、`trials` 和对应评分样本的版本。

[持续学习手册](CONTINUAL_LEARNING.md)给出从动作帧到回放样本的完整协议，以及对整个网络执行 `H.review` 的例子。遇到相同观测对应不同目标时，可用 `Q.route` 显式选择专门策略。

[世界模型与短程规划](WORLD_MODELS.md)用 `C.sample` 提取的实际动作学习位移。用 `W.adopt` 把通过检验的首步意图交给当前检查点，下一轮仍由这里的控制器修正和限幅。

### 让大模型参加提案

[智能体评审示例](../examples/feedback/agent-heredity.chaos)把目标匹配、证据质量和延迟惩罚编码成三个权重。在四项合成任务上，父代得分为 `[4,8,5,4]`，配对方得分为 `[9,3,5,2]`，子代 `[3,3,1]` 得分为 `[9,8,9,4]`。保留的第五项报告任务从 2 变为 8。一次合成审计不足以估计通用能力。

已按[模型配置](MODEL_CONFIGURATION.md)设置项目且接受可能产生的费用后，才使用以下选项。它允许 `planner` 角色通过 `learning-heredity` 路由提交一份额外方案。示例不向模型传评分任务、答案或审计样本，不提供工具。它解析长度至多 128 字符的 JSON 数组，格式、维度或范围不满足要求会拒绝本轮。评分程序保持固定。

```sh
./bin/chaos run examples/feedback/agent-heredity.chaos --input-json '{"useModel":true}'
```

## 实测结果与反例

设环境位移 z = b·u，u 是已确认的动作，p 是原提案。若忽略干预，用 p 拟合过原点的最小二乘直线，非零输入下斜率为 b·Σ(pu)/Σ(p²)。训练中若总有 u = p/2，就会学到 b/2。换用 u 且 Σ(u²) 非零时，理想无噪声条件下得到 b。若真正想预测的是包含相同限幅器的整个系统，提案反而是合理的输入。两者的目标不同。

[配对程序](../examples/feedback/credit.chaos)用渐进更新检验这个方向。增益起点为 1，每次向观测位移除以输入动作所得的比值靠近一半。训练提案为 `[4,-4,4,-4]`，静态范围 ±4。两组读取相同位移，只有估计器的输入字段不同。测试用未参与拟合的 ±1 动作测预测误差，再针对 ±0.5 的目标从同方向幅度 1 或 2 中选择一个动作。累计奖励为两次实际跟踪误差绝对值之和的相反数。

| 训练条件 | 估计器输入 | 最终增益 | 留出平均绝对误差 | 累计奖励 | 越界次数 |
| --- | --- | --- | --- | --- | --- |
| 无干预 | 任一字段 | 0.53125 | 0.03125 | 0 | 0 |
| 限幅至 ±2 | 执行动作 | 0.53125 | 0.03125 | 0 | 0 |
| 限幅至 ±2 | 原提案 | 0.296875 | 0.203125 | −1 | 0 |

这是固定一维模型上的构造例。没有局部干预时两组必须一致。换成时变增益、耦合执行器、随机延迟或不可信观测后，应重新测试。若预测改善但独立任务回报不改善，只能报告预测收益。若系统把观测错配给另一个动作，应先修正证据关联，再讨论学习算法。
