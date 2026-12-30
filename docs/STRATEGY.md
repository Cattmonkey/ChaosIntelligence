# 按验收反馈调整搜索策略

一台仪表只显示大小，另一台保留方向。输入 1 和 2 时，两台都显示 4 和 7。旧函数 `abs(3*x+1)` 看起来合适。输入 −2 后，新仪表显示 −5，旧函数却返回 5。智能体应该记住这次误判，但不应该把这条验收答案拿去反复试错。

Chaos 把这个问题分成两步。`std/strategy` 根据最近六轮结果选择搜索方式和最多尝试次数。`std/induction` 用训练数据[合成程序](SYNTHESIS.md)，最多提交一个新候选接受独立验收。下一轮才使用本轮反馈。两者都用 Chaos 编写，离线即可运行。

想让智能体从不同设备的记录中学出分支，可以接着读[元学习与认知结构进化](COGNITION.md)。两种方法共用同一套合成与验收能力，策略存储键应分开。

## 四次命令观察一次调整

在源码目录用新数据库运行[示例](../examples/feedback/strategy.chaos)。安装版将 `./bin/chaos` 换成 `chaos`。项目目录包使用 `./chaos`，将每条命令的 `--db ./strategy.sqlite3` 换成 `--persistent`，保持在同一目录。

```sh
./bin/chaos run --example strategy --db ./strategy.sqlite3
./bin/chaos run --example strategy --db ./strategy.sqlite3 --input-json 1
./bin/chaos run --example strategy --db ./strategy.sqlite3 --input-json 2
./bin/chaos run --example strategy --db ./strategy.sqlite3 --input-json 3
./bin/chaos run --example strategy --db ./strategy.sqlite3 --input-json '"status"'
```

| 传入的版本 | 搜索方式 | 实际尝试 / 上限 | 发生了什么 |
| --- | --- | ---: | --- |
| 0，默认 | 继承 | 1 / 4 | 方向预测错了，验收拒绝 |
| 1 | 从头 | 1 / 4 | 新任务的 `4*x+2` 通过，下一次可以少试 |
| 2 | 从头 | 2 / 2 | 还没找到带上限的函数，预算已用完 |
| 3 | 从头 | 4 / 4 | 恢复上限，在另一组读数上得到 `min([abs(4*x+1),12])` |

最后一条命令只读。查看 `revision`、`policy.history` 和 `next`。示例用版本号选择下一项任务，重复提交旧版本会收到 `conflict`。如需从头演练，请换新数据库。示例仅写入策略键 `lab.strategy.v1`，不会发布函数。

## 在自己的智能体中使用

策略是可复制的数据。下面用两次手动反馈演示决策过程。函数 `finish` 绑定了本轮模式和预算，调用它生成下一份策略，原值可留给对照实验。

```chaos example=strategy-choice
import "std/strategy" as S;

let p = S.create(4);
let a = S.begin(p,true);
let b = S.begin(a.finish(1,"rejected"),true);
let c = S.plan(b.finish(1,"passed"),true);
[a.plan.mode,b.plan.mode,c.reason,c.budget]
```

结果为 `["inherit","fresh","acceptance",2]`。第二次用 1 个候选通过，下一轮给这种方式预留 2 次机会。若用完仍有候选，下一轮可以重新扩大预算。

```chaos example=strategy-budget
import "std/strategy" as S;

let state = S.begin(S.create(),false).finish(1,"passed");
let small = S.begin(state,false);
let more = S.plan(small.finish(2,"exhausted"),true);
[small.plan.budget,more.budget,more.reason]
```

结果为 `[2,4,"expand"]`。布尔参数表示有无旧函数。上面的手动反馈适合自定义搜索器，它只检查数据格式和预算。要让实际运行结果驱动更新，用下面的接口。

### 谁负责保存什么

在 Chaos 中导入 `import "std/induction" as I;` 和 `import "std/strategy" as S;`。下列异步调用都需要 `await`。任务格式为 `{name,train,holdout}`，每个样例含整数 `input`、`expect`。训练 2 至 8 条，验收 1 至 8 条，输入互不重复。库为名称到操作列表的映射，最多 8 项。范围与[函数归纳](INDUCTION.md)一致。

| 需要做的事 | 调用 | 效果 |
| --- | --- | --- |
| 取得已有经验 | `await I.priors("book")` | 从记忆读取并重放校验，返回 `{revision,library}`，不带原样例 |
| 固定搜索作对照 | `await I.assess(task,library,budget=4)` | 传空库即从头搜索，不写记忆 |
| 独立实验 | `await I.practice(S.create(),task,library)` | 返回本轮 `plan` 和下一轮 `policy`，调用者传递状态 |
| 多进程共享策略 | `await I.tune("policy",expected,task,library,limit=4)` | 只按版本写入策略摘要。首次传 0，随后使用返回的 `revision` |
| 将合格函数写入库 | `await I.learn("book",tasks,policy=p)` | 每批 1 至 3 项，使用已复验的库。整批通过才写入，调用者另行保留返回的策略 |

例如，下面的程序从 `input` 接收一项新任务，读取函数库，把试验结果记入独立的策略键。提交者负责传入自己最近看到的版本号。

```chaos
import "std/induction" as I;

let old = await I.priors("meter.functions");
let result = await I.tune("meter.strategy",input.revision,input.task,old.library);
if result.status == "conflict" {
  {status:"conflict",revision:result.revision}
} else {
  {revision:result.revision,mode:result.plan.mode,
   outcome:result.outcome,steps:result.steps}
}
```

- `assess`、`practice`、`tune` 返回的 `outcome` 可为 `passed`（通过）、`rejected`（验收拒绝）、`exhausted`（仍有候选但已达上限）、`unresolved`（队列已空）。只在通过时使用顶层 `steps`。`search` 是训练诊断，可能包含被拒的配方。
- `priors` 需要 `memory.read`。`tune` 和 `learn` 还需要 `memory.compare_exchange`。`tune` 的 `recorded` 表示已记下反馈，失败也能提供反馈。版本冲突时只返回状态和当前版本，不自动重试。策略键和函数库键分别更新，二者没有跨键事务。不要把同一轮同时提交给两个接口重复学习。
- `learn` 在 `stored` 或 `rejected` 时返回已尝试任务的策略，发生写入冲突时不返回下一份策略。从头搜索也可以在选定后链接库中完全相同的前缀。省略 `policy` 保留原有行为，自动搜索默认上限为 10。显式传提议者时不能同时传策略。
- 为不同设备或任务族使用不同的策略键。策略记录仅含版本格式、轮次、上限和最近六次的 `mode/budget/tried/outcome`。运行记录、诊断和函数库有各自的数据，可能包含样例。更改上限需换策略键。

## 怎样选择下一轮

`S.create(limit=4)` 支持 1 至 12。`S.plan(p,available)` 只预览。`S.begin(p,available)` 同时返回计划和反馈函数。判断按以下优先级执行。

1. 没有旧函数时从头搜（`empty`）。上一次缩减预算后耗尽，且当前有库时，沿用该方式并恢复上限（`expand`）。
2. 最近六次缺少某种方式，先采样（`sample`），都缺时优先继承。有两种记录时，上次被拒就切换（`switch`）。
3. 其余情况先比各方式通过轮数占比（`acceptance`），再比平均尝试数（`cost`），仍相同则从头搜（`tie`）。
4. 两种方式分别保留预算。该方式最近一次通过，就取实际尝试数加一且不超过上限。其他情况使用上限。

这里借鉴了 [Garivier 与 Moulines 对变化环境中滑动窗口的研究](https://arxiv.org/abs/0805.3415)。当前规则是确定性启发式方法，没有实现置信上界算法或最优性保证。候选次数和解释器步数分别计量。多任务批量复验仍受运行时资源限制。

## 对照实验与局限

两组模拟仪表各 12 轮。一组始终输出绝对值，另一组第 5 至 8 轮保留符号。每组第 3、7、11 轮还有限幅。每轮都提供已知正确斜率和截距的绝对值旧函数，这个设置对继承有利。三种方法每轮最多尝试 4 个候选。通过验收后再用 7 个额外输入独立复核，结果不反馈给策略。

| 方式 | 稳定组全对 | 切换组全对 | 总计全对 | 验收通过但复核失败 | 实际尝试 | 分配上限合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 自适应 | 10 | 8 | 18 / 24 | 1 | 32 | 69 |
| 始终继承 | 12 | 9 | 21 / 24 | 1 | 32 | 96 |
| 始终从头 | 3 | 6 | 9 / 24 | 5 | 40 | 96 |

自适应降低了分配上限，但与始终继承尝试了同样多的候选，少通过 3 轮。特别是第 8 轮，只用正数验收会放过错误的绝对值函数。对方向敏感的任务，应把负数加入独立验收。

另一次复测将限幅任务调到第 1、5、9 轮，重置策略。切换组第 5、9 轮用尽 2 次预算，第 6、10 轮均恢复为 4 次。复测使用相同任务，不计入上表。这些结果只覆盖小规模无噪声整数样例，不能据此推断通用学习能力或实际耗时。

在源码仓库根目录可用以下研究脚本生成[离线交互报告](../examples/feedback/strategy-report.chaos)和逐项轨迹。请使用新的输出文件名。

```sh
python3 -m examples.feedback.strategy_study --html strategy.html > strategy.json
```
