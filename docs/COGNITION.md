# 元学习与认知结构进化

仪表更换了主板，旧的校准函数还可信吗？从正数读数看，`401*x+1` 和 `abs(401*x+1)` 完全一样。补测一次负数就清楚了。但每换一台设备都测一次，值得吗？

`std/cognition` 让 Bot 从多台设备的记录中学习**何时复用、何时重学、何时补测、何时暂缓**。一次任务内，[程序合成](SYNTHESIS.md)寻找符合读数的函数。跨任务时，Chaos 用不同学习方法的得分修改一棵决策树。这一层学的是选择方法的条件，称为元学习。这里的认知结构指树上可检查、可替换的分支与操作。

## 先看一次决策

在源码根目录运行[原生 Bot 示例](../examples/feedback/cognition.chaos)。安装版用 `chaos`，解压的项目包用 `./chaos`，Windows 用 `.\chaos.cmd`。示例离线运行，每条命令都从各自的历史记录开始，不写共享策略。

```sh
./bin/chaos run --example cognition
./bin/chaos run --example cognition --input-json '"shift"'
./bin/chaos run --example cognition --input-json '"recover"'
./bin/chaos run --example cognition --input-json '"offline"'
./bin/chaos run --example cognition --input-json '"episode"'
```

| 输入 | 从结果里找什么 |
| --- | --- |
| 默认 | 换过主板，走 `observe`。在 −2 补测得到 −801。验收通过，预测 −5 对应 −2004 |
| `shift` | 原装主板现在也保留方向，旧经验误导了选择。验收返回 `rejected`，不交付函数 |
| `recover` | 用另外五台设备重新学习并复核。第二代把原装分支换为 `fresh`，无需补测就得到 −2004 |
| `offline` | 两个候选不同又无法补测。返回 `abstained`，预测为空 |
| `episode` | 从历史读数重新算一台设备的分数。重学 −10，复用 10，补测 9，暂缓 0 |

前四次运行对照 `tree`、`decision.path`、`decision.queries` 和 `decision.outcome`。示例只用是否换板这一个信号，重放事先计算的分数以缩短启动时间。每次实际执行最多提交一个候选，验收不通过时 Bot 用完这一轮就停止。实验脚本会重新计算全部历史分数。

## 用四个任务学一个分支

下面人为设定四份分数，先只看结构学习。信号 `stable` 在执行前就能得到。前两个任务决定改什么，后两个任务只负责复核。

```chaos example=cognition-choose
import "std/cognition" as C;

fn row(n, ok) {
  let f = if ok { -10 } else { 10 };
  {id:n, signals:{stable:ok}, scores:{fresh:f, inherit:-f, observe:9, abstain:0}}
}

let r = await C.evolve(C.create(),
  [row("a", true), row("b", false)],
  [row("c", true), row("d", false)]);
let decide = C.compile(r.state);
[r.operation, r.accepted, decide({stable:true}).route, decide({stable:false}).route]
```

结果为 `["split",true,"inherit","fresh"]`。给新任务调用 `decide` 时只传信号。用 `r.state` 取得实际采用的树，`r.candidate` 可能已被否决。修改后重新编译即可，正在运行的闭包保留原决策。

### 让学到的树调用自己的智能体

`C.bind` 接收树和三个操作，返回异步函数。这里用一个固定叶子单独演示调用。将 `C.create("observe")` 换成前例的 `r.state` 就能按条件分派。

```chaos example=cognition-bind
import "std/cognition" as C;

let send = C.bind(C.create("observe"), {
  fresh:fn(x) { x },
  inherit:fn(x) { x * 2 },
  observe:async fn(x) { x + 1 }
});
let r = await send({stable:true}, 41);
[r.route, r.invoked, r.output]
```

也可以传入单参数 Agent 或返回 Task 的函数。`await send(signals,request)` 只调用选中的操作一次，输入与输出需要能复制为 JSON。暂缓分支不调用操作，返回 `invoked:false` 和 `output:null`。自定义操作的预算、验收与外部副作用由应用管理。用原生 [Bot](NATIVE_BOTS.md) 时可以把检查放在 verify 中。

给 `inherit` 传入 [`P.compile(state,name)`](PLASTICITY.md) 可以直接调用已有的神经模块。用 `P.readout` 绑定多个读数，能让不同任务共享一次输入上的中间结果。

[重构模块库](CONSOLIDATION.md)后，已经绑定的函数仍引用旧快照。需要使用新连接时，将 `P.compile(result.state,name)` 重新交给 `C.bind`。

[自主课程](CURRICULUM.md)解决另一个选择问题。多路信号同时出现时，`U.plan` 决定先尝试哪一项。调用方可以把已学函数交给上面的策略使用。

## 怎样生成、复核和保存结构

- `C.create(route="fresh")` 返回 `{schema:1,generation:0,tree:{route}}`。树最多两层判断，最多四个叶子。分支为 `{signal,yes,no}`，同一路径不重复判断同一信号。
- `C.plan(state,signals)` 产生 `{route,path}`，路径逐项记录信号名和值。批量使用时先 `C.compile(state)`。提供 1 至 4 个布尔信号，必须覆盖整棵树，名称非空且最多 64 字符。
- `await C.evolve(state,training,review)` 接受 2 至 8 份训练记录和 1 至 6 份复核记录。每份为 `{id,signals,scores}`，两组合起来 ID 唯一，信号名一致。分数是整数，四种路线都要有记录。
- 每代只尝试一次改动。可以替换叶子、用一个信号拆开叶子，或将子树剪成叶子。训练总分必须增加，同分偏好较少分支。没有改善返回 `unchanged`。复核逐任务对照 `before` 与 `after`，要求至少一项改善且无一退步。只有通过后 `state.generation` 才增加。复核失败不再用同批复核数据另挑候选。
- `await C.revise(key,expected,training,review)` 用[版本记忆](STDLIB.md#stdmemory版本化共享记忆)保存通过的树。需提供 `memory.read`，写入时还需要 `memory.compare_exchange`。新键以版本 0 和默认 `fresh` 开始。返回 `stored` 表示写入成功，`retained` 表示本次未写入，`conflict` 表示读取或提交时版本不符。并发时重新读取后再做决定。存储版本与树的代数分开，使用专属键。保存的树不含操作、权限或历史读数。

## 从真实记录生成得分

`await C.episode(id,signals,task,library,readings,budget=4)` 只回放已有的 `[{input,expect}]`，不调用现场设备。两种搜索各自产生候选，补测路线按自身预算取搜索前缀，先完成选择，再对不同的最终候选做验收。通过得 10，拒绝得 −10，无解或暂缓得 0，每多测一次扣 1。只有补测路线可能扣分。分数没有计入训练或计算成本。

`await C.run(state,signals,task,library,pool,observe,budget=4)` 执行一次整数学习任务。沿用[函数归纳](INDUCTION.md)的数据格式。用 `{name,train,holdout}` 提供 2 至 8 个训练样例和 1 至 8 个独立验收样例，旧配方最多 8 个。补测池为最多 12 个整数输入。三组输入互不重叠，`I.validate` 在观测前完成校验。预算为 2 至 8 个候选。

| 路线 | 执行方式 |
| --- | --- |
| `fresh` | 空配方库，从训练读数重新合成 |
| `inherit` | 优先尝试传入的旧配方 |
| `observe` | 复用获得一半预算，向下取整，重学获得剩余部分。两边都找到同一程序时直接送验。程序不同则尝试选择一个能区分它们的输入，最多调用一次 `observe(x)`。无法区分就暂缓 |
| `abstain` | 不搜索、不观测、不提交候选 |

观测函数可以是同步函数、异步函数或 Agent，无法观测时传 `null`。只有 `outcome == "passed"` 才能取到 `steps`，用 `I.compile(steps)` 得到可调用函数。可检查 `tried`、`queries` 和 `history`。现场执行不会更新记忆，也不会用验收答案重新搜索。

## 三轮改动与两组迁移实验

研究复现用源码版的[实验脚本](../examples/feedback/cognition_study.py)和 [Chaos 报告模板](../examples/feedback/cognition-report.chaos)。每次选择新文件名。

```sh
python3 -m examples.feedback.cognition_study --html cognition.html > cognition.json
```

实验从暂缓开始，使用是否换板和机型新旧两个信号，在 14 台模拟仪表上训练，用另外 8 台复核。设备的斜率彼此不同。

| 轮次 | 提议 | 训练总分 | 独立复核分数 | 决定 |
| --- | --- | --- | --- | --- |
| 1 | 换板则补测，原装则复用 | 0 → 56 | [0,0,0] → [10,9,9] | 采用 |
| 2 | 原装新机重学，原装旧机复用 | 18 → 38 | [10,−10,9] → [10,10,9] | 采用 |
| 3 | 剪去所有分支，统一补测 | 0 → 36 | [−10,10] → [9,9] | 否决，第二台多测了一次 |

冻结第二代决策树，分别测试两组新设备。表中每格依次是通过台数、尝试候选总数、额外测量总数。每组 8 台，交付的函数还要在另外 6 个输入上复查。

| 环境 | 学到的树 | 一律补测 | 一律重学 | 一律复用 |
| --- | --- | --- | --- | --- |
| 历史关联保持 | 8 / 12 / 4 | 8 / 16 / 8 | 4 / 8 / 0 | 4 / 8 / 0 |
| 原装机型关联反转 | 4 / 12 / 4 | 8 / 16 / 8 | 4 / 8 / 0 | 4 / 8 / 0 |

第一组节约了四次现场测量。第二组有四次误判，全部被独立验收拦下。这说明省下的测量依赖于环境信号可靠。改版后可以先使用 `C.create("observe")`，收集新的独立记录再学。表中只比较部署期成本，不含收集历史记录的开销。

这些是受控数据上的有限实验。调用者要保证设备身份、分组独立、读数可信，避免把答案编码进信号，也要避免跨轮重复使用验收数据。系统只能检查批内 ID、结构和输入是否重复。两个布尔条件组成的学习器不能保证在任意环境泛化。

设计参考了 [Hospedales 等的元学习综述](https://arxiv.org/abs/2004.05439) 中的跨任务学习视角，以及 [Alet 等的模块化元学习](https://arxiv.org/abs/1806.10166) 对可组合模块的研究。这里用 Chaos 函数、有限树搜索和逐项复核实现，没有训练神经网络或改写解释器。
