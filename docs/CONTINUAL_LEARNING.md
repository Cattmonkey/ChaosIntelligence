# 持续学习、经验回放与策略复核

智能体刚学会 B，下一次计算应该继续练 B，还是复习 A？本章用同一个两层小网络、相同的更新次数和不同的验证目标回答这个问题。三个示例默认完全离线，不调用大模型和设备。

```sh
./bin/chaos run --example retention
./bin/chaos run --example consolidate
./bin/chaos run --example consolidate --input-json 1
./bin/chaos run examples/feedback/specialize.chaos --config :memory:
```

仓库根目录使用上面的命令。包含新版标准模块的目录包使用 `./chaos run --example retention`，安装版使用 `chaos run --example retention`。通过 `chaos docs show continual-learning` 读取本页。

## 让采集、学习与采用各自有证据

[互补学习系统研究](https://doi.org/10.1016/j.tics.2016.05.004)讨论快速记住一次经历与缓慢提取跨经历结构的分工。这里把它转化为软件设计假设。**局部控制只交付已确认的经历，训练可以晚一点发生，采用候选还要通过另一组检查。** 这样既能让多个学习方案比较同一段经历，也可以在设备已离线时复算。这里没有复现生物组织。

| 阶段 | Chaos 操作 | 保存的证据 |
| --- | --- | --- |
| 观察和动作 | [控制器](CIRCUITS.md)产生 `observed` 帧 | 提案、限制、回执、实际执行动作与下一观测 |
| 短期记忆 | `R.record` 用 `C.sample` 重新核对回执 | 运行键、版本、轮次、状态、动作、奖励、后继状态和可行动作集 |
| 离线学习 | `R.draw` 取出样本，`R.fit` 按顺序调用 `Q.learn` | 候选网络、每次更新对应的样本标识、预测、目标、误差与同步标记 |
| 策略复核 | `await H.review` 并发比较完整策略 | 原成绩、候选成绩、改善和退步的项目下标、选择结果 |
| 持久化与使用 | [Process](PROCESSES.md) 保存状态，或由有权限的程序做版本比较写入，`Q.route` 按上下文选取策略 | 已提交的模型、所属版本、任务上下文 |

经验回放只重算数值。导入标准库不会启动训练，不会再次调用模型、工具或机器人。项目可以让控制器只写入样本，另一个 Process 根据消息在轮间学习。直接在 `adapt` 中等待训练会延长本轮时间。调度器仍是协作式的。

同一份样本也能用于[预测动作后果](WORLD_MODELS.md)。将一条回放样本交给 `D.learn` 可以学习状态变化。评估下一步计划时使用未参与训练的新观测，保留训练前的模型快照。

[跨智能体学习实验](ADAPTATION.md)从多个任务学习共同的网络初值，再让每个新智能体用一条本地样本校准。`H.review` 用独立验证项决定是否采纳这份共享初值。

当旧任务需要保留原函数时，可以让[新任务复用冻结的神经模块](PLASTICITY.md)。既有权重不变，训练只发生在新分配的模块上。可用空间耗尽时仍能添加满足要求的组合。

要跨进程保存可调用的计算步骤，参见[函数归纳](INDUCTION.md)。该实验保留函数间的引用和回归样例，并用额外读数比较两代函数在未见输入上的表现。

## 如何记录一次真实执行

下例用一份可检查的仿真回执说明投影过程。控制器请求 3，实际只执行了 1。重复投递同一份回执，不会再占一个位置。

```chaos example=replay-action
import "std/replay" as R;
let id = ["cart",0,1];
let e = {status:"observed", id:id, before:[0],
         decision:{proposal:{drive:3}, action:{drive:1}, blocked:[]},
         receipt:{id:id, executed:{drive:1}, observation:[1], reward:2, done:true}};
let empty = R.create(["cart"], ["drive"], capacity=2);
let m = R.record(empty, e);
let batch = R.draw(R.record(m,e), 2);
let t = batch.samples[0];
[t.executed, t.reward, length(batch.samples), batch.nextOffset]
```

- `R.create(runs, channels, capacity=1)` 按运行键分别预留空间。每个键对应一个控制器运行，通道列表决定动作向量顺序。两份名单各含 1 到 16 个不重复的非空字符串。每个运行保留最近 capacity 条，所有运行预留的总数不超过 16。某个高频运行不能挤掉其他运行的样本。开始新一轮独立实验应使用新键和新快照。
- `R.record(memory, evidence, nextActions=[])` 只接受 `C.sample` 能核对的数据。非终局须提供下一观测下的 1 到 16 个可行动作向量，终局必须为空。后继动作集由调用程序在采集时确定。记录时不接收单纯的“已发送”回执。数据校验不能鉴别伪造记录，采集端应为可信适配器。
- 同一运行可以从中途开始记录。下一条必须轮次连续、意图版本不回退、前后观测严格相等。终局后不允许继续追加。仍在窗口内的同一标识若投影结果相同就保持原样，结果不同则拒绝。窗口外过时的重送也被拒绝。这里使用 Chaos 严格相等，整数和浮点数的表示要保持一致。
- `R.draw(memory, limit, offset=0)` 从每个运行最新的一条开始，按声明顺序交错，再取各自的次新记录。返回 `{samples,nextOffset}`，到末尾即停止并将下一偏移置零。每次取 1 到 16 条，空记忆返回空列表。遍历期间应固定快照，写入新数据后重新从零开始。取样不消耗记忆。
- `R.fit(learner, samples)` 是同步函数，每批显式传入 1 到 16 条样本。可用 `R.draw` 的结果，也可以提供字段完全相同的离线对照数据。同一批允许有意重复训练同一条记录，拒绝同一标识对应不同数据。顺序会影响梯度和目标网络同步。记录阶段去重和训练阶段重复利用是两件事。

样本字段精确为 `{id,state,executed,reward,nextState,nextActions,terminal}`。标识为 `[工作键,意图版本,控制轮次]`，观测宽度为 1 到 64，动作宽度为 1 到 16。连续使用同一网络时，特征顺序、单位、状态和动作维度必须保持一致。模型依赖目标差等附加特征时，应先对两端观测应用相同特征变换，不能只改变一端。运行键不会隐式进入网络。

`fit` 返回 `{learner,updates}`。每个更新记录含 `id,prediction,target,error,loss,synced`。它沿用[单步 Q 学习](CIRCUITS.md#价值学习与跨代选择)，非终局只在记录的后继动作集上取最大值。训练产生新值，原网络可用于分叉对照。容量上限与计算预算分别生效。每个 Process 状态和输出各有 40000 字符的 JSON 限制，大模型或长批次可能先超过字符或步数限制。应缩小批次，传递上次返回的 learner。

## 平均分提高时也可以拒绝替换

```chaos example=review-old-skill
import "std/heredity" as H;
fn scores(c) { map(fn(i) { c.policy[i] }, c.cases) }
let r = await H.review([10,3], [9,9], [0,1], scores);
[r.accepted, r.regressed, r.improved, r.state]
```

输出为 `[false,[0],[1],[10,3]]`。总分从 13 升到 18，第一项却从 10 降到 9，因此保留旧策略。完整的[复核程序](../examples/feedback/consolidate.chaos)先取得一份真实的仿真控制帧，再生成候选网络。默认输入下两项验证从 `[0,-1]` 变为 `[0,0]`，候选通过。输入 1 时成绩变为 `[-0.5,-0.125]`，候选被拒绝，保留的网络仍为 0 次更新。

`H.review(current,candidate,cases,score)` 接收完整可序列化策略与 1 到 16 个验证案例。评分函数收到 `{policy,cases}` 的独立副本，返回同样长度的数值列表，越大越好。不同策略在同一任务组并发评分，完全相同的策略只评一次。各请求和结果各自遵守 Process 数据预算。每项不差且至少一项提高才接纳。返回 `{state,accepted,before,after,regressed,improved}`，下标从零开始。该规则与 `H.step` 共用评分与逐项比较逻辑。它只能约束给定验证集，评分有噪声时建议先按固定种子重复评测。

复核结果只是一份数据。多个学习者共用模型时，在训练前用 [M.read](STDLIB.md) 取得值和版本。通过复核后再调用 `M.compare_exchange(key, original.revision, result.state)`。若 `swapped` 为 false，说明已有其他写入，应重新读取、比较。不要拿新版本号直接提交旧候选。校验样本与最终审计样本应分开。反复用同一组指标作筛选会使它们失去独立性。

## 两个目标需要相反动作时

[同一状态、不同任务的研究](https://arxiv.org/abs/2106.02940)区分了遗忘和任务冲突。给定相同观测和可行动作，一个忽略目标的确定性策略只会返回一个答案。若两个目标要求相反动作，增加复习次数也不能消除这种信息缺失。

```chaos example=route-goal
import "std/neural" as N;
import "std/reinforce" as Q;
let policies = {push:Q.create([N.dense([[0,1]], [0])]),
                pull:Q.create([N.dense([[0,-1]], [0])])};
let actions = [[1],[-1]];
[Q.route(policies,"push",[0],actions).action,
 Q.route(policies,"pull",[0],actions).action,
 Q.route(policies,null,[0],actions)]
```

`Q.route(policies, context, state, actions)` 使用程序提供的上下文键选择网络。返回 `{context,index,action,values}`。目标为空、未知或最高分并列时返回 `null`，由上层请求新的目标或暂停动作。已知策略的坏参数仍抛错。原有 `Q.choose` 保留首个最高分优先的约定。上下文应在选择动作之前取得，不能用事后奖励反推。路由结果仍须交给局部控制器和设备权限检查。

[推拉实验](../examples/feedback/specialize.chaos)训练拉动策略，比较整体替换与按目标保留两套网络。整体替换使成绩从 `[1,0]` 变为 `[0,1]`，分开保存得到 `[1,1]`。在未用于选择的相同读数 −0.75 上，两个目标分别输出 +1 和 −1，目标缺失时输出空值。这是显式路由的构造例。若部署时没有可靠的任务标签，应评估新增观测或状态估计所需的代价。

## 等预算的遗忘实验

[训练程序](../examples/feedback/retention.chaos)使用一个 ReLU 隐藏单元和线性输出。动作固定为 +1，状态为正时奖励 +1，状态为负时奖励 −1。训练状态分别为 +1 和 −1。旧任务 A 学完一次后加入 B，再从相同检查点分叉，分别复习 B 或 A。两支都经历三次梯度更新、两条不同的经历。这里测量固定动作的价值误差，无法据此推断机器人成功率。

默认示例在 ±0.75 上比较。遗忘量定义为最终旧任务绝对误差减去学完 A 时的旧任务绝对误差。继续练 B 的遗忘量为 0.902558，回放 A 为 0.026978，同时新任务误差增加 0.562749。遗忘量也允许为负，此时旧任务有所改善。

### 在八种初值上复算

下面命令在源码根目录运行。[实验驱动](../examples/feedback/retention_study.py)用宿主 SDK 分别运行同一份 Chaos 程序并汇总，单次实验预算为 70000 步。训练和预测仍由 Chaos 标准模块执行。[报告模板](../examples/feedback/retention-report.chaos)读取实测结果生成离线页面。输出文件须尚不存在。

```sh
python3 -m examples.feedback.retention_study --html retention.html
```

逐一改变隐藏层的初始状态权重，取 ±0.25、±0.5、±0.75、±1。其余参数一致。每组使用未参加训练的六个状态 ±0.25、±0.5、±0.75。下表先在各任务的三个点上取平均绝对误差，再对八组等权平均。数值越低越好。

| 训练顺序 | 旧任务 A | 新任务 B | 新旧等权 | B 占 80% |
| --- | ---: | ---: | ---: | ---: |
| A 后的基线 | 0.451823 | 1.441406 | 0.946615 | 1.243490 |
| A → B → B | 1.227640 | 0.509322 | 0.868481 | 0.652985 |
| A → B → A | 0.629441 | 1.029905 | 0.829673 | 0.949812 |
| 仅 B → B | 1.589090 | 0.312617 | 0.950854 | 0.567912 |

回放 A 在 8 组中都改善了旧任务，但仅 1 组同时改善新任务。等权时回放胜出 6 组，在初值 −0.5 和 −0.25 时反而较差。B 占 80% 时只胜出 1 组。若 B 的评价权重是 w，回放的平均误差变化为 −0.598199 × (1 − w) + 0.520584 × w。两方案的均值在 w 约为 53.47% 时相交。这个数值取决于实验分布和评价定义，不能作为生产系统的固定阈值，更不能用它倒推出最佳训练比例。

仅 B 的参照组只有两次更新。它帮助识别训练历史的影响，不参与等预算胜负统计。八种确定初值并非随机样本，不能推断置信区间或真实应用的获胜概率。后续实验应分别改变任务顺序、奖励尺度、回放比例和存储容量，并保留从零学习的完整曲线。

## 研究来源与设计边界

- [CLEAR](https://proceedings.neurips.cc/paper/2019/hash/fa7cdfad1a5aaf8370ebeda47a1ff1c3-Abstract.html)研究在强化学习中混合新旧经验及行为克隆。这里仅使用记录重放与单步 Q 更新，没有实现完整 CLEAR。
- [Fedus 等](https://proceedings.mlr.press/v119/fedus20a.html)单独考察经验容量与更新频率。这也是实验分开记录样本条数和梯度更新次数的原因。
- [GEM](https://proceedings.neurips.cc/paper/2017/file/f87522788a2be2d171666752f97ddebb-Paper.pdf#page=3)和 [Continual World](https://arxiv.org/abs/2105.10919)讨论任务序列上的迁移和遗忘评价。这里比较可复算的误差差值，尚未测量整条前向迁移学习曲线。
- [RECALL](https://arxiv.org/abs/2311.11557)讨论奖励尺度和分布偏移的影响。即使各任务的样本数量相等，它们对梯度的影响也可能相差很大。
