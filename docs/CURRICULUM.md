# 自主课程与能力评估

仪表起初只报告差值 X − Y。随后，它又送来横向值 X、合计 X + Y、加权值 X + 2Y 和乘积 X × Y。四个新目标同时出现，库里却只剩两个空位。下一课学什么？如果第一课没通过，还要一直重试吗？

`std/curriculum` 从带名称的数值观测中发现未登记的任务，比较它们与已有函数的差距。每轮只做一次选择，学习、重构或者暂时保留现状。程序可以持续接收新通道，调用者不必预设课程顺序。信号的名称、输入和独立验收方法由环境提供。

## 从命令行体验一次决策

下列命令在源码根目录运行。安装后用 `chaos`，项目包用 `./chaos`，Windows 用 `.\chaos.cmd`。示例离线运行，不需要模型密钥。

```sh
./bin/chaos run --example curriculum
./bin/chaos run --example curriculum --input-json '"all"'
```

第一条命令只展示差值，Bot 学会它后返回 `accepted`。第二条从另一份空库开始，一次展示五个通道。Bot 发现乘积通道 `fault` 在四个坐标轴输入上都等于零，差距最小。但在两个新的验收点上，正确值分别为 2 和 −4，零函数没通过。输出中 `reason` 是 `holdout`，`tasks` 仍为空。两条命令都不会写入记忆。

## 用同一个库连续学习

使用新数据库运行下面的[示例](../examples/feedback/curriculum.chaos)。输入数字是**预期的记忆版本号**。第一轮只有差值，后面每轮都提供同样的五个信号，具体学习顺序由程序选择。

```sh
for step in 0 1 2 3 4 5 6 7 '"status"'
do
  ./bin/chaos run --example curriculum --db ./course.sqlite3 --input-json "$step"
done
```

项目包可运行 `./chaos run --example curriculum --persistent --input-json 0`，接着依次将末尾的 0 替换为 1 至 7，最后换成 `'"status"'`。用同一目录恢复，键名为 `lab.curriculum.v1`。

| 输入 | 选中的任务 | 本轮结果 | 模块数 | 已学任务 | 记忆版本 |
| --- | --- | --- | ---: | ---: | ---: |
| 0 | 差值 | 新建模块 | 1 | 1 | 1 |
| 1 | 乘积 | 验收失败，只记住失败 | 1 | 1 | 2 |
| 2 | 横向值 | 跳过乘积，学习 X | 2 | 2 | 3 |
| 3 | 合计 | 从 X 出发补学 Y | 3 | 3 | 4 |
| 4 | 加权值 | 空间不足，记下需求 | 3 | 3 | 5 |
| 5 | 加权值 | 用 X 和 Y 重组旧任务，释放一个位置 | 2 | 3 | 6 |
| 6 | 加权值 | 腾出位置后学会 X + 2Y | 3 | 4 | 7 |
| 7 | 暂停 | 只剩被拒绝的乘积，返回 `blocked` | 3 | 4 | 7 |

查询时用独立输入 `[5,2]` 读取四项已学任务，预期 `diff=3`、`x=5`、`blend=7`、`heavy=9`。若重复提交旧版本，会收到 `conflict` 和最新版本号。先读状态，确认下一轮应该使用的观测。

## 先看计划，不执行训练

下面的程序让两个读数竞争同一轮学习机会。每条观测由输入向量 `x` 和该点测得的 `signals` 组成。

```chaos example=course-plan
import "std/neural" as N;
import "std/plasticity" as P;
import "std/curriculum" as U;

let state = U.create(P.create([N.dense([[0]],[0])]));
let rows = [
  {x:[1],signals:{triple:3,gain:2}},
  {x:[-1],signals:{triple:-3,gain:-2}}
];
let p = U.plan(state,rows);
[p.action,p.name,p.gap,p.gaps.triple]
```

结果为 `["learn","gain",2.0,3.0]`。当前还没有已学函数，以零函数为参照，两倍增益的平均绝对差更小。之后每个候选会与零函数以及每个已登记函数分别比较，取最小的平均绝对差。同一个参照函数必须覆盖整个窗口，不能逐行换参照。差距相同时按名称升序选择。各通道应先统一量纲，数值范围小的信号容易先被选中。

## 用一个函数提供独立验收

`U.step` 选定任务后才调用 `examine(name)`。它可以是普通函数、异步函数或 Agent。验收点与本轮观测点必须互异。

```chaos example=course-examine
import "std/neural" as N;
import "std/plasticity" as P;
import "std/curriculum" as U;

let start = U.create(P.create([N.dense([[0]],[0])]));
let rows = [{x:[1],signals:{quiet:0,gain:2}},
            {x:[-1],signals:{quiet:0,gain:-2}}];
fn examine(name) {
  if name == "quiet" { [{x:[2],y:1}] } else { [{x:[2],y:4}] }
}
let first = await U.step(start,rows,examine,[[3],[-3]],[[5]]);
let next = await U.step(first.state,rows,examine,[[3],[-3]],[[5]]);
let predict = P.compile(next.state.bank,"gain");
[first.reason,next.name,next.accepted,predict([4])]
```

第一次验收失败，第二次改学增益，得到 `["holdout","gain",true,8.0]`。下一轮要传回完整的 `first.state`。只取出 `bank` 重新调用 `U.create` 会清除课程反馈。

## 把并发观测绑定到后台进程

`U.controller` 返回一个接收 [Process 上下文](PROCESSES.md)的异步函数。启动或定时唤醒时，空输入返回 `waiting`。消息携带输入向量列表时，各观察函数由同一任务组调度，按原输入顺序收集结果。下例在内存中演示两次调用。

```chaos example=course-process
import "std/neural" as N;
import "std/plasticity" as P;
import "std/curriculum" as U;

let state = U.create(P.create([N.dense([[0]],[0])]));
async fn observe(p) { {gain:p[0]*2} }
fn examine(name) { [{x:[2],y:4}] }
let run = U.controller(observe,examine,[[3],[-3]],[[5]]);
let first = await run({state:state,input:null});
let next = await run({state:first.state,input:[[1],[-1]]});
[first.output.reason,next.output.name,next.output.reason,next.state.turn]
```

得到 `["waiting","gain","accepted",1]`。在真实项目里，将上面的导入、两个函数和 `let run = U.controller(...)` 放入 `course.chaos`，导出 `export {run};`。用下面的入口创建进程并发送一组读数。项目需要 `process.manage` 权限。可将两个函数替换为项目注册的 Agent，工具权限仍由宿主分配。

```chaos
import "std/neural" as N;
import "std/plasticity" as P;
import "std/curriculum" as U;

let state = U.create(P.create([N.dense([[0]],[0])]));
let process = process_from({kind:"process",name:"course",module:"course.chaos",
                            export:"run",intervalSeconds:null,maxTurns:100});
await process_start("course",process,state);
await process_send("course",[[1],[-1]],message_id="reading-001")
```

进程一次只处理一条消息。每个 `output` 都包含决策原因，学习轮还会列出候选差距、跳过的通道和更新次数。暂停时进程继续等待新消息，`limit` 时结束。Process 自己保存检查点，使用这种方式时无需再调用 `U.revise`。观察者应适合并发调用，单轮中的异常无法撤销已经发生的外部操作。

## 接口与反馈规则

| 接口 | 作用 |
| --- | --- |
| `U.create(bank)` | 从 [P.create 或已有库](PLASTICITY.md)创建独立课程，返回 `{schema:1,turn:0,bank,history:[]}` |
| [`await U.explore(state,rows,examine,capacity=null,limit=48)`](STRUCTURE.md) | 从旧任务取投影，用独立验收决定是否加入新网络 |
| `U.plan(state,rows,budget=4,search=null)` | 只读决策，返回 `action,name,reason,gap,gaps,drift,skipped`。无需验收函数 |
| `await U.step(state,rows,examine,probes,review,budget=4,rate=0.5,search=null)` | 只执行一轮。返回决策、实际操作、原因、是否采纳、更新次数、释放位置数及下一份状态 |
| `await U.collect(points,observe,width=0)` | 先验证输入，再并发采集。默认从首点推断宽度。观察者对每个向量返回一个同名通道记录 |
| `U.controller(observe,examine,probes,review,budget=4,rate=0.5,search=null)` | 返回进程函数。回调和中间预测只在运行时存在 |
| `await U.revise(key,expected,rows,examine,probes,review,initial=null,budget=4,rate=0.5,search=null)` | 按记忆版本读取并原子提交。首次传入零轮课程作为 `initial`。需要 `memory.read` 和 `memory.compare_exchange` |

表中带默认值的参数均按名称传递。每轮允许 0 到 8 次梯度更新，学习率必须为正。只要选择了 `learn`，就会为该名称请求一次验收数据，容量或预算不足时也会请求。重构和保留不请求验收标签。版本读写冲突时不会自动重试回调。

- **输入**。每组有 2 至 8 个不同的输入向量，每个宽度为 1 至 4，与种子一致。每行有 1 至 8 个同名通道，通道名非空且最多 64 字符。输入、信号和用于评分的旧函数输出绝对值不得超过 9007199254740991。整数与等值浮点数算同一点。
- **学习**。未登记通道按差距由小到大尝试。`training`、`holdout` 会让这个名称暂时退出候选。相同代的 `budget` 失败可以通过提高预算重新开放。预算为零时仍可复用或组合模块。
- **重构**。当上次出现 `capacity` 且相同需求仍在，下一轮可执行[独立复验](CONSOLIDATION.md)。发现集与复验集分别由 `probes` 和 `review` 提供。重构还必须保持本轮输入上所有旧函数的输出，即使某个旧通道没有出现在本轮信号中。已失败的重构在同代近期记录内不重复。
- **保留**。已学通道与新观测不一致返回 `drift`，先核对设备和标定。全部可见通道已掌握返回 `mastered`，候选都暂不可用返回 `blocked`。这三种情况都不会增加学习轮次。可继续提供新通道，或用新的课程重新评估已修正的信号。任务数达到 8 后不能再登记新任务。
- **记忆**。最近 9 次普通尝试各记录名称、任务数、预算和结果，能同时容纳 8 个通道及一次失败的重构。失败也会推进课程轮次并返回 `stored`，只有 `accepted=true` 才会改变模块库。`retained` 不写入，`conflict` 只返回当前版本和状态码。检查点不包含原始样本或活函数，宿主仍可有独立运行日志。

可选的 `search={capacity:4}` 允许在普通课程阻塞后进行[结构搜索](STRUCTURE.md)。单独保留最近 8 次搜索的反馈。全零目标等待新数据，不记一次失败。默认关闭，现有实验结果保持不变。

底层 `P.points` 校验输入，`P.survey(bank,rows)` 共享一次批量预测，返回 `{gaps,drift}`。使用 `guard=true` 时另返回全零目标名 `quiet` 及绑定本批观测的 `learn`、`compact` 和 `structure` 闭包，供课程复用预测。不要把闭包写入记忆。即使输入尺寸合法，深层模型或大批次仍可能超出默认 30,000 步的单次求值预算。

## 复现实验与局限

从源码目录运行[实验脚本](../examples/feedback/curriculum_study.py)，打开生成的[交互报告](../examples/feedback/curriculum-report.chaos)。请选用新文件名。

```sh
python3 -m examples.feedback.curriculum_study --html course.html > course.json
```

所有方案从同一空库开始，最多 8 轮，3 个单层线性模块。每项在另外 12 个输入上全部答对才算通过。更新次数包括验收未通过的梯度训练，不包含搜索、预测和重构开销。

| 方法 | 通过通道 | 更新次数 |
| --- | ---: | ---: |
| 依据差距和反馈选课 | 4/5 | 20 |
| 每轮清空课程反馈，保留已学模块 | 1/5 | 32 |
| 第一次满载即停止 | 3/5 | 16 |
| 24 种固定顺序中达到最高分且最省的方案 | 4/5 | 12 |

固定差值作为第一课后，其余四项有 24 种排列，其中 16 种通过了四项。自主方案在这个任务流中达到了相同的最高分，仍多用了 8 次更新。乘积需要非线性能力，当前实验的线性网络及其加减组合无法表示它。只看这组读数无法证明能适应任意任务。

设计参考 [Graves 等人的自动课程学习](https://proceedings.mlr.press/v70/graves17a.html) 和 [Portelas 等人的参数化环境教师算法](https://arxiv.org/abs/1910.07224)。这里使用确定性的观测差距、近期失败记录和容量反馈。实验没有训练通用教师模型，也没有对真实设备进行在线训练。
