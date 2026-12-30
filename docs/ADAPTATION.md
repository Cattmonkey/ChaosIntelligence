# 响应变化与跨智能体学习

同样是预测失准，小车可能只是变慢，也可能已经倒退。一个问题是「下一步还要不要走」，另一个问题是「别的小车学到的东西，能不能给我用」。Chaos 把两次决定分开。临时判断只对当前观测负责，共享权重另交给独立任务检验。

## 先跑四次

从仓库根目录运行。目录包将 `./bin/chaos` 换成 `./chaos`，安装版用 `chaos`。这四次都使用本地数值计算和软件仿真，不调用设备或在线模型。

| 命令 | 应当看到 |
| --- | --- |
| `./bin/chaos run --example adapt` | 预测前进 1 格，只走了 0.25 格。原计划返回 `drift`，核对方向和收益之后允许再走一步，最终位置是 0.5 |
| `./bin/chaos run --example adapt --input-json -0.25` | 方向反了，返回 `blocked` 和 `action=null`，维持在 −0.25 |
| `./bin/chaos run --example transfer` | 共享的初始权重改善了两项验证成绩，`accepted=true` |
| `./bin/chaos run --example transfer --input-json 0.25` | 平均误差更小，但第一项退步，`regressed=[0]`，拒绝替换 |

用 `./bin/chaos examples show adapt` 查看[完整控制器](../examples/feedback/adapt.chaos)，用 `./bin/chaos docs show adaptation` 查看本章。

## 如何判断可不可以再走一步

已知起点 x、实际执行的动作 u 和下一次读数 y。假设每个坐标独立响应，真实位置为 x + g × u，读数与真实位置的偏差至多为 ε。只要 u 非零，增益 g 就落在两个端点 (y − x ± ε) / u 之间。负向动作也能用于估计，程序会调整上下界顺序。

```chaos example=adapt-response
import "std/dynamics" as D;
let t = {id:["probe",0,1],state:[0,0],executed:[1,-1],
         reward:0,nextState:[0.25,0.25],terminal:false};
let r = D.response(t,noise=0.125);
[r.positive,r.axes[0].lower,r.axes[0].upper,r.axes[1].status]
```

`D.response(sample,noise=ε)` 接受[动作样本](WORLD_MODELS.md)，要求状态和动作等宽，各坐标共用一个非负误差界。每一轴返回 `lower`、`upper` 和 `status`。全区间大于零为 `positive`，全区间小于零为 `reversed`，包含零为 `ambiguous`，未执行该轴动作为 `unobserved`。最后一种情况没有上下界。任一轴无法确定正向响应，恢复程序都保留拒绝。

### 让每一种可能的环境和它自己比较

下面四分之一格的读数可能代表 0.125 至 0.375 之间的实际增益。在这个范围内，再前进一步至少能将目标距离减少 0.125 格。如果额外要求收益严格超过 0.125，就应停步。

```chaos example=adapt-recovery
import "std/dynamics" as D;
import "std/neural" as N;
import "std/world" as W;
let model = D.create(1,1,models=[[N.dense([[0,1]],[0])]]);
let t = {id:["cart",0,1],state:[0],executed:[1],reward:0,
         nextState:[0.25],terminal:false,nextActions:[[1],[0],[-1]]};
fn cost(path) { abs(2-path.states[0][0]) }
let p = W.plan([model],t,[[[1]],[[0]],[[-1]]],cost,maxError=0.5,maxSpread=0);
let q = W.recover(p,[2],noise=0.125);
let strict = W.recover(p,[2],noise=0.125,margin=0.125);
[p.status,q.action,q.trials[q.index].improvement,strict.status,strict.action]
```

`W.plan` 和 `await W.propose` 检测到 `drift` 后把原始样本存入 `evidence`，跳过候选推演、评分和并发提案。**默认仍然拒绝行动。** 调用方可显式选择 `W.recover(p,target,noise=ε,margin=0)`。它只接受未终止的漂移结果，且样本必须含合法的 `nextActions`。恢复在这份已知可行动作清单内选择，不会重新运行智能体或从原计划猜测权限。

这次选择使用固定的一步目标，即所有坐标到目标的绝对距离之和。原评分函数、后续路线以及原来的分歧阈值不延续到这套目标。如果任务需要其他约束，请先将允许的动作限制在能够满足约束的范围内，或保留原拒绝结果。

对候选动作 a，在同一个假设增益 g 下，单轴的改善量为

```text
停步的误差 = |目标 − x − g × u|
行动的误差 = |目标 − x − g × (u + a)|
改善量     = 停步的误差 − 行动的误差
```

该差值分段线性。最小值可能出现在区间两端，或停步恰好到达目标的折点。行动误差前有负号，它的折点向下弯，不会单独形成更低的值。各轴独立时，把每轴的最小值相加得到该动作的 `improvement`。取改善量最大的动作，同分取清单中先出现的动作。只有超过非负 `margin` 和抵消浮点微小差异的 `guard` 之和才可入选。它使用普通浮点运算，不提供形式化的数值误差保证。

例如起点 0、目标 2、u = a = 1，增益在 1 到 1.375 之间。若分别比较两种选择的最大误差，继续走是 0.75，停步是 1，看起来值得走。但当 g 为 1.375 时，停步只差 0.625，继续走会差 0.75。最小改善量为 −0.125，程序拒绝。

返回值保留 `recovery.drift`、`recovery.bounds`、目标和余量。只有 `ready` 产生动作。交给 `W.adopt(state,q)` 时，程序重算整份判断、核对检查点和通道名，仅签发下一轮有效的意图。它不修改原网络，不将预测写入回放，也不保证硬件停止。和[常规规划](WORLD_MODELS.md)一样，仍由局部控制器决定实际执行动作。计划数据必须来自可信调用链。

**适用条件**为起点准确、误差界可靠、各轴独立、停步位置保持、执行动作与比较时一致，且增益再保持一个动作周期。若两次观测都带噪、存在惯性、限幅改变了动作或环境再次变化，原改善量不能直接沿用。执行回执仍是下次学习的依据。

## 33 组带噪对照

在仓库根目录运行[单组实验](../examples/feedback/adapt-study.chaos)，或用 SDK 批量生成[离线报告](../examples/feedback/adapt-report.chaos)。报告文件名须未被使用。

```sh
./bin/chaos run examples/feedback/adapt-study.chaos --config :memory:
python3 -m examples.feedback.adapt_study --html adapt.html
```

沿用[上一轮实验](WORLD_MODELS.md)的目标 2、预测增益 1 和漂移阈值 0.5。新选的 11 个增益均不在上一轮网格中，各配上 −0.125、0、0.125 三种读数偏差。每组先执行 +1，规划器只收到读数，仿真器按隐藏的真实位置计算最终误差。三种策略在未漂移时保持相同决定。平均值包含拒绝组，拒绝时记停步误差。

| 策略 | 平均终点误差 | 拒绝次数 | 相对漂移即停的改善 / 持平 / 退步 |
| --- | ---: | ---: | --- |
| 漂移即停 | 1.1799 | 22 | 0 / 33 / 0 |
| 把读数当成准确位置 | 1.1383 | 14 | 7 / 25 / 1 |
| 容许 ±0.125 的观测误差 | 1.1439 | 17 | 5 / 28 / 0 |

读数同为 0.0625，真实增益可能是 −0.0625、0.0625 或 0.1875。点估计三次都继续走，平均误差最低，却误判了一次反向移动。区间法三次都停，避开了反向误判，也错过了两次改善机会。这个网格用于说明取舍，不代表线上成功率。

单独的换向反例中，首步增益 0.25，第二步变成 −1。继续行动让终点误差从 1.75 增至 2.75。两种恢复方法都受影响。该反例未计入固定增益均值。

## 神经网络中哪些部分可以改变

`std/neural` 的 `train`、`adapt` 和 `reptile` 支持命名参数 `plasticity`。每层各给一个 0 到 1 的数，按比例缩放该层权重和偏置的学习率。省略时全部取 1。冻结某层的参数仍允许梯度经过该层。

```chaos example=adapt-layers
import "std/neural" as N;
let net = [N.dense([[2]],[0]),N.dense([[3]],[0])];
let local = N.adapt(net,[{x:[1],y:5}],rate=0.25,plasticity=[0,1]);
[net[1].weights,local[0].weights,local[1].weights,local[1].bias]
```

`N.adapt(model,samples,rate=…)` 复制初始网络，按顺序对 1 到 16 条 `{x,y}` 样本逐条更新，返回新的层列表。x 为输入向量，y 为标量标签。使用正学习率，同一任务内的顺序会影响结果。这里只支持纯 Chaos 的标量输出全连接网络。

## 如何共享经验，又不覆盖已有能力

```chaos example=adapt-meta
import "std/neural" as N;
fn task(k) { [{x:[0,1],y:k},{x:[0,-1],y:-k}] }
let start = [N.dense([[0,0]],[0])];
let r = N.reptile(start,{A:task(0.5),B:task(1.5)},rate=0.5,step=1);
let local = N.adapt(r.model,[{x:[0,1],y:1.125}],rate=0.5);
[N.predict(start,[0,2]),N.predict(r.model,[0,2]),N.predict(local,[0,2])]
```

`N.reptile(model,tasks,rate=…,step=…)` 完成一次批量外层更新。tasks 为按名字区分的 1 到 8 个任务，每项有 2 到 16 个有序样本。每个任务都从相同初始权重出发，经本地适应后得到自己的参数。外层把每个任务的参数变化等权平均，再乘以大于 0 且不超过 1 的 step 加回初值。返回候选 `model` 和按名称排序的 `tasks` 步数记录。每轮只处理调用方提供的数据，不会自动联网、持久化或安装到其他智能体。结构上限和运行预算分开计算，较大组合可能超过默认 30,000 步或 Process 大小限制。

[五台小车的迁移示例](../examples/feedback/transfer.chaos)展示如何把这一步交给程序复核。

1. A、B 提供模拟位移，用动作 +1 和 −1 各训练一次，得到共享初值。
2. C、D 都从原初值和候选初值分别出发，各用同一条 +1 样本校准，再用没参与校准的 +2 样本评分。调用 `await H.review` 并发比较两份结果，只有全部验证项不退步且至少一项改善才采纳。
3. E 完全不参与选择。默认运行时，共享初值预测位移 2，单次校准后预测 2.1875，实际位移 2.25。当 C 的增益改为 0.25，两台验证车的平均误差从 0.375 降到 0.25，但 C 从 0.125 增到 0.375，复核保留原初值。

示例把不同任务放在同一进程中，展示初始权重迁移。它没有测量分布式通信或大模型微调性能。仅凭校准后的最终误差也无法区分「初值更好」和「学得更快」。

## 研究依据

[快速运动适应研究 RMA](https://arxiv.org/abs/2107.04034)将基础策略与适应模块分开。[自适应预测控制研究](https://arxiv.org/abs/1909.13473)用观测与已知误差约束更新可行参数集。[稳健基线比较研究](https://arxiv.org/abs/1607.03842)启发了在同一环境下比较两种决策的做法。这里采用一步、独立坐标的解析计算，没有复现机器人实验或继承相关论文的控制保证。

元学习更新依据 [Nichol 等对 Reptile 的描述](https://arxiv.org/abs/1803.02999)。[Raghu 等关于快速学习和特征复用的研究](https://arxiv.org/abs/1909.09157)启发了冻结部分网络层的对照。这里的可塑性是数值参数，不是生物神经组织模型。
