# 世界模型与短程规划

一台小车想向前走两格。第一步预测能走一格，结果只走了四分之一格。下一步该继续走、改选动作，还是暂停？在 Chaos 中，**世界模型**是一个从状态和动作预测下一状态的函数。规划器用它比较不同走法，控制器用新观测纠正判断。

从仓库根目录试两次，只改变模拟器对动作的响应。全程离线。

```sh
./bin/chaos run --example world
./bin/chaos run --example world --input-json 1
./bin/chaos examples show world
```

目录包使用 `./chaos`，安装版使用 `chaos`。用 `chaos docs show world-models` 查阅本章。

[完整示例](../examples/feedback/world.chaos)先做一次校准。控制器请求移动 2 格，局部限制只允许 1 格。预测和校验都使用实际执行的 1 格。校准后，评分函数比较三种两步走法，选择连续两次前进，但只提交第一步。

| 校准后的响应系数 | 预测位置 | 观测位置 | 绝对误差 | 下一次规划 |
| --- | --- | --- | --- | --- |
| 默认 0.25 | 1 | 0.25 | 0.75 | 超过 0.5，返回 `drift` 与 `null` |
| 指定 1 | 1 | 1 | 0 | 返回 `ready` 与 `[1]`，等待调用方采纳 |

## 从实际动作学习

世界模型关注状态如何改变。价值网络估计一个动作能带来多少回报。两者能共享[同一份经验](CONTINUAL_LEARNING.md)，各自使用不同的训练目标。下面只训练位移，用两次独立的仿真观测，检验从另一个位置出发会走到哪里。

```chaos example=world-learn
import "std/dynamics" as D;
fn sample(key,u) {
  {id:[key,0,1], state:[0], executed:[u], reward:0, nextState:[u], terminal:true}
}
let a = D.learn(D.create(1,1,rate=0.5),sample("plus",1));
let b = D.learn(a.model,sample("minus",-1));
[a.prediction,a.residual,D.predict(b.model,[3],[1]),b.model.steps]
```

- `D.create(stateWidth,actionWidth,rate=0.1,models=null)` 创建一个模型。状态有 1 到 64 维，动作有 1 到 16 维。默认每个坐标拥有独立的零初始化线性网络，起始预测是位置不变。也可传入每个坐标一个 [std/neural 网络](FEEDBACK.md)，每个网络的输入宽度为两种宽度之和，输出标量。
- `D.predict(m,state,action)` 将状态和动作顺序拼接，分别预测增量，再加回起始状态。各坐标网络都能读到所有输入坐标。
- `D.learn(m,t)` 以观测增量为目标，对每个网络做一次梯度更新。返回新 `model`、更新前的 `prediction` 和观测减预测的 `residual`。原模型可以保留和复用。模型记录更新次数 `steps` 和最后的样本标识 `lastId`。
- `R.transition(t)` 检查并复制带后继动作集的七字段回放样本。使用 `requireMask=false` 时也接受 `C.sample(frame.output,channels)` 的六字段记录。已有的 `nextActions` 始终受检。价值学习 `R.fit` 仍要求七字段样本。字段核对不能证明数据来源，实际控制应从已确认的回执取样。

## 把目标写成函数

下面有两个模型。对同一动作，一个预测前进一步，另一个预测前进两步。两步后的分歧达到 2，超过容差 1，这条路线被排除。另一条路线选择原地等待。最后一次规划收到明显偏离预测的观测，直接停止建议。

```chaos example=world-select
import "std/neural" as N;
import "std/dynamics" as D;
import "std/world" as W;
fn model(k) { D.create(1,1,models=[[N.dense([[0,k]],[0])]]) }
let t = {id:["cart",0,1],state:[0],executed:[0],nextState:[0],terminal:false,reward:0};
fn cost(path) { abs(2 - path.states[1][0]) }
fn decide(sample) {
  W.plan([model(1),model(2)],sample,[[[1],[1]],[[0],[0]]],cost,
         maxError=0.5,maxSpread=1)
}
let p = decide(t);
let q = decide(set(t,"nextState",[1]));
[p.status,p.action,p.trials[0].status,p.trials[0].spread,q.status,q.action]
```

调用 `W.plan(models,sample,candidates,cost,maxError=…,maxSpread=…,channels=…)` 时，给出 1 到 4 个模型和 1 到 8 条等长路线，每条含 1 到 4 个动作向量。方括号依次表示候选、时间步、动作坐标。可由多个智能体并发提出候选，收齐后按固定优先级排序，避免把返回速度当作偏好。

1. **核对刚发生的动作。** 在训练这条观测之前，使用冻结的模型和 `sample.executed` 重算预测。`error` 取所有模型、所有坐标的最大绝对误差。终止样本返回 `terminal`，否则误差严格大于 `maxError` 时返回 `drift`。两种情况都不推演、不调用评分函数。
2. **从观测位置分叉。** 每个模型从 `sample.nextState` 独立推演整条路线。若存在 `nextActions`，只有首步必须在其中，其余步骤在重新规划时再核对。首步不允许的候选标记为 `masked`，跳过推演。
3. **比较模型分歧。** 在每一时刻、每个坐标上计算各模型预测的最大值减最小值。全过程最大值 `spread` 严格大于 `maxSpread` 时标记为 `uncertain`，跳过评分。单个模型分歧恒为 0。两个容差均需非负，混合不同物理单位前应先统一尺度。
4. **按任务评分。** 每个保留的模型轨迹调用一次同步函数 `cost(path)`。`path.state` 是初值，`path.actions` 是动作序列，`path.states` 只含每步之后的预测。任一模型返回 `null` 即否决该路线，标记为 `veto`。其他情况按最差模型的代价取最小值，同分优先取先给出的候选。请使用无副作用的普通数值函数。回调仍具备调用方授予的能力。
5. **读取结果。** `trials` 保留逐条状态、按模型排列的预测轨迹、分歧、代价和最差代价 `score`。有可用路线时返回 `ready`、从 0 开始的 `index` 与首步 `action`。全部排除时返回 `blocked`。只有 `ready` 携带动作。非法结构、评分错误和预算耗尽会抛错。

计算量随模型数、候选数、步长、坐标数和网络规模增长。以上为结构上限，较大组合可能超过默认 30,000 步和检查点大小限制。先缩小候选集，用短时域验证，再按宿主预算扩大实验。

## 让智能体并发提案

[并发示例](../examples/feedback/agent-world.chaos)让一个谨慎的策略先等待，一个直接的策略连续前进。二者共享同一个目标与评分函数。离线运行时，结果 `scores=[1,0]`，索引 1 胜出。

```sh
./bin/chaos run examples/feedback/agent-world.chaos --config :memory:
```

`await W.propose(models,sample,workers,horizon,cost,maxError=…,maxSpread=…,channels=…)` 与 `W.plan` 共用预测、筛选和返回协议。差别在于给出 1 到 8 个函数，让每个函数提出一条指定步长的路线。调用先返回冷任务。开始执行后，程序先检查观测，遇到终止或漂移时不启动提案函数。

每个函数都收到独立的 `{state,horizon,width,channels,nextActions}`。没有动作集时 `nextActions` 为 `null`。函数可直接返回路线，或返回产生路线的 Task。任务组并发执行，逐个校验结构，按声明顺序收集。失败会取消同组未完成的工作，已发生的外部请求无法撤回。规划器不会传递模型权重、执行句柄或完整历史。

若已配置[项目模型](MODEL_CONFIGURATION.md)，可去掉 `--config :memory:`，添加 `--input-json '{"useModel":true}'`。**这会向项目的规划模型发送一次提案请求，可能计费。** 示例模型只看到起点、目标和可选动作，工具列表为空。程序将模型回复按 JSON 数据解析并检查每步取值，模型没有评分权。演示只比较计划，不发送设备指令。

## 只采纳首步

在[仿生控制器](CIRCUITS.md)中，给 `C.sample` 与 `W.plan` 传入同一份有序通道名。候选向量也要遵守这个顺序。样本本身仅存动作向量，系统无法从数值反推出通道含义。省略 `channels` 时可离线比较，不能直接采纳。

`W.adopt(frame.state,p)` 核对运行键、版本、轮次、观测、通道、首步和候选选择，经 `C.adopt` 返回一个新检查点，版本加一，意图仅下一轮有效。实际动作仍需由控制器的修正、限幅、否决与执行回执确认。新状态不能重复使用旧计划。计划是普通数据，应从受信的调用链传递，跨进程共享时由宿主负责版本比较与原子提交。

**`null` 表示没有建议，`[0]` 表示明确请求执行零动作。** 规划器不会撤销设备命令或代替紧急停车。收到拒绝时，示例不再推进模拟器。实际系统应交由独立控制器决定后备动作。预测轨迹没有执行回执，不可直接用于经验回放。若模型最后一次更新恰好用了当前样本标识，规划器会报错。完整的训练和验证历史仍由调用方分开管理。

## 停步一定有利吗

在仓库根目录运行[对照程序](../examples/feedback/world-study.chaos)。第一条命令复现单组，第二条使用 SDK 批量运行十组并生成可排序的离线报告，输出路径须尚不存在。

```sh
./bin/chaos run examples/feedback/world-study.chaos --input-json 0.25 --config :memory:
python3 -m examples.feedback.world_study --html world.html
```

固定目标为 2，初始位置为 0，首步均为 +1。环境在校准后把实际位移改成动作乘以未知系数，取 −1、0、0.25、0.5、0.75、1、1.25、1.5、2、2.5。三个分支共享首次观测，模型保持冻结。第二步重规划按 +1、0、−1 的顺序打破平局。拒绝时用停步位置计分，各组权重相同。

| 策略 | 平均终点绝对误差 | 最终位置超过 2 | 拒绝第二步 |
| --- | ---: | ---: | ---: |
| 固定执行原计划 | 1.55 | 4 组 | 0 组 |
| 每步重规划，容差 10 | 1.1 | 3 组 | 0 组 |
| 每步重规划，容差 0.5 | 1.025 | 3 组 | 5 组 |

五次停步中，1 组改善、3 组持平、1 组变差。响应反向时，停步使误差从 4 减到 3。响应只有四分之一时，继续走仍接近目标，停步使误差从 1.5 增至 1.75。**偏差大小能提示模型失准，不能单独判断继续行动的代价。** 这是固定小样本的软件实验，没有测量真实机器人或大模型表现。

## 研究依据和下一步

[PETS 第 5 页](https://arxiv.org/pdf/1805.12114#page=5)启发了多模型比较、执行首步后重新规划的设计。[MBPO](https://proceedings.neurips.cc/paper/2019/hash/5faf461eff3099671ad63c6f3f094f7f-Abstract.html)讨论从真实数据出发的短程推演。这里使用确定性网络和有限候选枚举，不主张复现两篇论文的训练算法。[MOBILE](https://proceedings.mlr.press/v202/sun23q.html)讨论状态预测不确定性与价值误差的区别。实验分别报告预测误差、终点误差和拒绝次数。

[后续 33 组带噪实验](ADAPTATION.md)使用不同于本页的增益，比较漂移即停、点估计和区间估计。`W.recover` 可在调用方明确选择一步距离目标时重新比较允许的动作。它保留原始漂移证据，不会自动改变本章的默认行为。
