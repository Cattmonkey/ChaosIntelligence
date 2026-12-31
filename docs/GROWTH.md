# 开放式能力进化

一台仪表有两个读数。智能体已经学会预测它们，能不能自己提出第三种值得测的量？如果以后大家只用第三种，前两个函数还有什么价值？

`std/growth` 把提案、验收和使用分开。智能体可以主动组合已学函数。只有外部验收通过，组合才进入能力库，成为可调用、可再次组合的函数。后续任务有了独立结果，程序才能累计贡献。开放的是目标序列，单轮搜索和能力库都有上限。

## 三次运行，三种结果

已有 `G.create` 生成的能力库可以通过 `A.adopt(bank)` 接入[开放式认知架构进化](ARCHITECTURE.md)，保留原有依赖和反馈。

在源码目录运行[这个 Bot](../examples/feedback/growth.chaos)。解压项目包后换用 `./chaos`，Windows 项目包用 `.\chaos.cmd`，已安装命令则用 `chaos`。示例离线运行，无需模型密钥。

```sh
./bin/chaos run --example growth
./bin/chaos run --example growth --input-json '"decline"'
./bin/chaos run --example growth --input-json '"reject"'
```

| 情况 | 如何读输出 |
| --- | --- |
| 默认 | 先学到 `left = x²`、`right = y²`，再提出 `(left + right)²`。两个独立点误差都是 0，能力库增至 3 项。新输入 `[2,3]` 得到 `169` |
| 暂无需求 | 验收器返回空列表，结果为 `declined`。两个旧函数都保留 |
| 数据反驳 | 第二个验收点实测 26，候选预测 25。结果为 `holdout`，误差为 `[0,1]`，新函数未入库 |

## 让智能体提出一个还没有标签的目标

`step` 从有记录的读数中选择学习目标。随后给 `explore` 的只有探测坐标，第三项读数没有参与构造候选。验收器保存另一组测量结果。在真实项目中，先由独立的任务、仪表或用户决定什么结果有用，再提供样本。不要让候选给自己出答案。

```chaos example=growth-goal
import "std/growth" as G;

fn examine(q) {
  if q == "left" { [{x:[3,-2],y:9}] }
  else if q == "right" { [{x:[-3,1],y:1}] }
  else { [{x:[3,4],y:625},{x:[-2,1],y:25}] }
}

let points = [[0,0],[1,0],[0,1],[-2,-2]];
let rows = [{x:x,signals:{left:x[0]*x[0],right:x[1]*x[1]}} for x in points];
let r = await G.step(G.create(2),rows,examine);
let t = await G.step(r.state,rows,examine);
let v = await G.explore(t.state,[[1,2],[2,0],[1,1]],examine);
let y = if v.accepted { G.compile(v.state,v.name)([2,3]) } else { null };
[r.name,t.name,v.reason,v.goal.parents,y]
```

得到 `["left","right","accepted",["left","right"],169]`。想先看提案，用 `G.propose(t.state,probes)`，它返回目标记录或 `null`，不改动状态。目标包含名称、父函数、输入表达式、激活函数、权重和拟替换项。它是数据，不能执行任意源码。

在每轮开头，两个函数的累计分数之和决定哪一对排在首位。游标轮转查看各对函数的和、差及其平方与 ReLU，每轮最多检查 6 个组合。跳过越界、常量或与已有输出列完全重合的候选。新颖性只针对这几个探测点。即使拒绝提案也要传递返回的 `state`，让下一轮继续探索。走完一圈可能再次提出相同结构。

## 学会没有单独标签的中间计算

下面只有四次方的读数。库里没有平方函数。搜索器尝试加入一个中间平方，再对结果平方。只有完整输出通过验收，中间计算才会随它一起保存。

```chaos example=growth-hidden
import "std/growth" as G;
fn check(name) { [{x:[4],y:256}] }
let rows = [{x:[x],signals:{power:x*x*x*x}} for x in [-2,-1,0,1,2]];
let r = await G.step(G.create(1),rows,check);
[r.operation,r.subgoals,G.compile(r.state,r.name)([3])]
```

这里的 `["construct",[[0,"square"]],81]` 表示对第 0 轴增加平方子表达式，新输入 3 得到 81。每个节点有一到两个输入表达式，分别做同一种变换后加权求和。表达式可以引用原始轴、较早的节点、两者的和差或单项平方。保存的是有向无环图。`G.compile(state,name)` 返回绑定当前快照的函数，只计算所需依赖，每个共享节点在一次调用中执行一次。之后换用新状态，已有调用者仍然使用原来的版本。

## 使用以后再记分

```chaos example=growth-feedback
import "std/growth" as G;
fn check(name) { [{x:[3,-2],y:if name == "energy" { 9 } else { 7 }}] }
let points = [[0,0],[1,0],[0,1],[-2,2],[2,1]];
let rows = [{x:x,signals:{energy:x[0]*x[0],load:x[0]*x[0]+x[1]}} for x in points];
let a = await G.step(G.create(2),rows,check);
let b = await G.step(a.state,rows,check);
let r = G.assess(b.state,{name:b.name,born:b.born,x:[4,1],y:17});
let m = G.value(r.state);
[r.correct,r.credited,m.energy.uses,m.energy.transfers,m.load.score]
```

这里返回 `[true,["energy","load"],0,1,1]`。用户只要求负荷，能量函数仍因参与成功计算获得一次间接贡献。

- `G.value(state)` 按名称返回直接测评次数 `uses`、命中次数 `hits`、最近 4 次直接结果 `recent` 和间接贡献 `transfers`。单纯调用函数、训练和验收都不计分。
- 每次直接命中加一分，失误减一分。命中时每个不同的上游依赖加一分，共享路径不重复计入。总分为 `2 × hits − uses + transfers`。它衡量有记录的参与情况，不能证明某个上游不可替代，也没有计算经济收益。
- `G.assess` 接受 `{name,born,x,y}`。本地同步反馈可以省略版本 `born`，延迟反馈必须携带原版本。请使用新测量点。每个节点记录本轮学习和验收的坐标以及最近 8 个直接测评坐标，用于检测重复。整数坐标与等值浮点坐标视作同一点。更长时间、跨节点的去重由调用方负责。快照包含这些坐标，请保存在可信存储中。

## 让 Bot 在多个进程之间继续学习

在全新的数据库上运行。序号是期望的存储修订号，第二次发送 2 演示过期事件不会再执行验收。解压项目包也可以将 `--db ./growth.sqlite3` 替换为 `--persistent`。

```sh
for n in 0 1 2 2 3 4 5; do
  ./bin/chaos run --example growth --db ./growth.sqlite3 --input-json "$n"
done
./bin/chaos run --example growth --db ./growth.sqlite3 --input-json '"status"'
```

最终修订号为 6。第三项能力经历了命中、失误、命中，直接得分 1。两个上游函数各得到 2 次贡献。中间那次故意提供 101，预测为 100。

| 入口 | 用法 |
| --- | --- |
| `G.controller(observe,examine)` | 返回可交给 Process 的状态转换函数。初始状态用 `G.create(width)`。输入 `null` 表示等待 |
| `await G.revise(key,expected,event,observe,examine,initial=G.create(width))` | 初次创建给出初始状态，以后省略 `initial`。返回 `stored`、`retained` 或 `conflict` 及修订号。并发冲突时重新读取状态，不自动重做外部调用 |
| `{learn:points}` | 并发调用 `observe(x)` 取得命名读数。选中候选后调用 `examine(name)` |
| `{explore:probes}` | 直接提案，调用 `examine(goal)`。此时参数是记录，允许返回空列表表示暂时不接纳 |
| `{assess:{name,born,x,y}}` | 只用新结果评估对应版本，不再次访问观察器或验收器 |

观察器、验收器可以用普通函数、异步函数或已获授权的 Agent。两个事件共用验收器时，请区分字符串和目标记录。只将状态数据写入存储。版本冲突能够阻止旧状态覆盖新状态，无法撤销已经发出的外部请求。状态中的 `turn` 计学习尝试和送审提案，`born` 标记函数诞生的轮次，`events` 计直接测评，持久化修订号记录写入次数。

## 控制预算和退出条件

- `G.create(width,capacity=6)` 支持 1 到 4 维，保留 1 到 6 项能力。一个观测窗口有 3 到 6 个不同输入，各行含相同的 1 到 6 个非空通道名，名称最长 64 字符。探测也需要 3 到 6 个不同坐标。验收需提供 1 到 6 组 `{x,y}`，与当轮输入互斥。数值绝对值上限为 2⁵³−1。当前要求预测与标签精确相等，适合可复核的确定性任务。
- `G.plan(state,rows)` 只选目标。对每个未学的非零通道，用零向量和每个已学函数的整列预测分别计算绝对误差总和，取最小值作为差距。优先选择差距小的通道，同分按名称排序。稳定窗口中，失败目标等本轮其余目标尝试后再试。已学通道读数不一致时返回 `drift`，保留旧图。全零或均已掌握时返回 `quiet` 或 `mastered`。
- `step`、`controller` 和 `revise` 的 `limit` 默认为 32，范围 1 到 64。先用最近学到的函数和原始输入，再尝试和差、平方，复用 `std/structure` 的无偏置拟合。返回的 `operation` 区分 `learn`、`compose`、`construct`、搜索失败和保留。遇到 `budget` 可增加候选数，`training` 表示没有找到可复现当前数据的候选。运行时另有步骤上限，复杂图、大窗口或耗时回调请分轮运行并降低每轮预算。
- `explore` 未找到提案时可能返回 `quiet`、`duplicate` 或 `capacity`。达到容量后默认停止增加。显式设置 `replace=true` 才会考虑替换未被依赖、至少直接测评 3 次、最近一次失败且总分为负的最低分叶节点。学习时还保护当前可见通道。提案需另有两个可用父函数。新候选未通过，原图保持不变。成功替换后可在 `retired` 查看旧名。

## 复现实验

在源码目录运行[实验脚本](../examples/feedback/growth_study.py)，输出静态交互报告与可复核数据。

```sh
python3 -m examples.feedback.growth_study --html growth.html > growth.json
```

实验使用固定的合成仪表数据，每轮允许 48 个候选。直接学习能量、负荷、风险共尝试 21 个候选。跳过负荷后，程序自己构造中间和式，累计尝试 33 个候选。清空历史和学习另外两项的对照组在同一设置下均未通过风险任务。改变两次后续标签后，风险命中由 8/8 变为 6/8。

报告的「自主提案」页还固定了一个外部目标。第一次提案被 3 个验收点否决。提供一次合计函数的成功使用记录后，系统优先选择了另一对父函数，新提案通过 3 个验收点和 4 个额外复测点。结论只适用于该实验，迁移到实际任务仍需独立数据。

只需要自动决定下一次测量位置时，可以先读[自主探测与网络构造](INVENTION.md)。
