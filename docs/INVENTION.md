# 自主探测与网络构造

三只开关接到一台仪表上。单独打开任意一只，读数都是零。只能再测一次时，你会同时打开哪两只？下次接线可能变化，上一次的经验还管用吗？

`std/discovery` 让程序自己生成测量点，决定何时停止探测，再从选中的两条输入轴构造一个标量网络。你提供读数函数和独立验收函数。它们都可以是普通函数、异步函数或受权限约束的 Agent。程序每次接入一项新能力，保留最近通过的版本。

要同时保留多个可调用函数、组合尚未直接测量的新目标，并记录每项能力在后续任务中的贡献，请继续阅读[开放式能力进化](GROWTH.md)。

## 先运行一次

源码目录用 `./bin/chaos`，解压项目包用 `./chaos`，Windows 项目包用 `.\chaos.cmd`，安装版用 `chaos`。这个[本地 Bot 示例](../examples/feedback/invent.chaos)不需要密钥、设备或网络。

```sh
./bin/chaos run --example invent
./bin/chaos run --example invent --input-json '"short"'
./bin/chaos run --example invent --input-json '"reject"'
```

| 运行 | 如何看结果 |
| --- | --- |
| 默认 | `queries=7`。先测 4 个基准点，再依次测 XY、XZ、YZ。发现 YZ 后，第 8 个候选通过。对新点 `[8,3,-4]` 预测为 `-12` |
| short | 只许合拨一次。XY 没有交互，返回 `quiet`。下轮优先测 XZ。没有训练或索取验收标签 |
| reject | 用相同读数生成相同候选。第二个验收值相差 1，结果为 `holdout`，不会采用新网络 |

这三次运行相互独立。想带着经验继续，请用后面的持久化示例。

## 先看计划，再执行

`plan` 是纯函数。轴编号从零开始，`base` 是原点及各单位向量，`order` 列出本轮最多尝试的轴对，`mixed` 是对应的输入点。基准点并发测量，联合测量依次进行，遇到第一个非零交互就停止。

```chaos example=invention-plan
import "std/discovery" as D;
let p = D.plan(D.create(3),budget=2);
[p.order,p.mixed]
```

上例会先试 XY，再试 XZ。下面把预算提高到 3。模拟仪表在 `observe` 内部计算读数。探测器只接收数值，验收器在候选确定后才获得通道名。

```chaos example=invention-start
import "std/discovery" as D;
import "std/plasticity" as P;

async fn observe(x) { {signal:x[1]*x[2]} }
fn examine(name) { [{x:[7,-2,3],y:-6},{x:[0,4,2],y:8}] }
let r = await D.step(D.create(3),observe,examine,budget=3);
let y = if r.accepted { P.compile(r.state.bank,r.name)([8,3,-4]) } else { null };
[r.reason,r.pair,r.queries,r.tried,y]
```

预期得到 `["accepted",[1,2],7,8,-12.0]`。注意先检查 `accepted`。下一轮任务可能已改变，即使通道名相同，上轮的函数也可能不再适用。

## 一次没测到怎么办

```chaos example=invention-quiet
import "std/discovery" as D;
fn observe(x) { {meter:x[1]*x[2]} }
fn examine(name) { throw "No candidate should be examined" }
let a = await D.step(D.create(3),observe,examine,budget=1);
let next = D.plan(a.state,budget=1);
[a.reason,a.queries,next.order[0],a.state.adoptedAt]
```

返回 `["quiet",5,[0,2],0]`。下次把 `a.state` 传给 `step`。如果用命令行，可以每次启动新进程，每次只合拨一次。请在新的实验数据库中依次运行。

```sh
./bin/chaos run --example invent --db ./probes.sqlite3 --input-json 0
./bin/chaos run --example invent --db ./probes.sqlite3 --input-json 1
./bin/chaos run --example invent --db ./probes.sqlite3 --input-json 2
```

在项目包内用 `./chaos` 并把 `--db ./probes.sqlite3` 替换为 `--persistent`。参数是期望的记忆版本号。前两轮没有测到交互，第三轮优先选择 YZ，验收通过后版本变为 3。重复传 2 将返回 `conflict` 和当前版本，传 3 才开始下一轮。示例使用独立键 `lab.probes.v1`。

## 选择与验收规则

1. 对轴 i 和 j，比较两次增量 `f(eᵢ + eⱼ) − f(eᵢ)` 与 `f(eⱼ) − f(0)`。两者相同时继续试下一对。加法或恒定偏置本身不会产生交互。全部相同只说明这些点没测出交互。
2. 遇到非零差异时构造 `xᵢ + xⱼ` 和 `xᵢ − xⱼ` 两列。沿用[结构搜索](STRUCTURE.md)的单列、双列拟合，选择线性、平方或 ReLU 激活和输出权重。上例选出平方与两个系数 0.25、−0.25。不同的读数也可能选出单个 ReLU。
3. 重新运行全部观测点。拟合窗口最多 8 点，总观测最多 11 点。超出的至多 3 个较早联合测量点只参加回放，仍能否决候选。验收输入必须与本轮所有观测和彼此互异，整数形式的浮点坐标也会参与查重。每个候选仅验收一次。
4. 成功时把通过的轴对排在最前，没测到交互的排到队尾。失败时把本轮试过的轴对移到队尾，保留上次通过的网络。连续没有检测到交互的探测次数达到轴对总数时，交换下一轮前两对并清零计数，减少与周期变化同步错过的情况。检测到交互也清零。
5. `turn` 是完成的轮数，`adoptedAt` 是最近通过的轮次，初值为 0。`misses` 只记录连续未测到交互的次数。状态还含格式版本、输入宽度、顺序与最近的模块库，不保存回调、原始读数或验收样本。

| 接口 | 约定 |
| --- | --- |
| `D.create(width)` | 输入宽度 2 至 4。初始顺序按轴编号排列 |
| `D.plan(state,budget=2)` | 只预览。联合测量预算为 1 至 6，最多测完全部轴对 |
| `await D.step(state,observe,examine,budget=2,limit=12)` | 完成一轮。两个预算都用命名参数，`limit` 为 1 至 64，当前两列至多有 9 个候选。基准测量另计 |
| `D.controller(observe,examine,budget=2,limit=12)` | 返回可导出的[进程](PROCESSES.md)转移函数。初始状态用 `D.create`。输入 `null` 等待，发送 `true` 推进一轮。事件提供结果、探测顺序与误差 |
| `await D.revise(key,expected,observe,examine,initial=null,budget=2,limit=12)` | 需要 `memory.read`、`memory.compare_exchange`。首次用 `initial=D.create(3)`，后续省略。记录未命中的经验。版本过期时不测量，提交时发生竞争则丢弃本轮写入，不自动重试 |

`observe(x)` 必须始终返回同名、单字段记录，名称非空且最多 64 字符，值为绝对值不超过 9007199254740991 的整数或浮点数。`examine(name)` 返回 1 至 6 项 `{x,y}`。数据格式错误或回调抛错会中止本轮。已经进行的测量不会自动撤销，应使用可安全并发的只读观测或模拟器。跨轮隔离测试集由调用者负责。

结果里的 `probes` 只计联合探测，`queries` 包括基准测量，`tried` 只计搜索候选。`quiet` 表示没测到交互，`budget` 表示候选预算耗尽，`training` 表示没有精确匹配或回放失败，`holdout` 表示验收未通过。只有 `accepted` 会替换模型。

需要在已有模块库旁单独试验时，使用 `P.prepare(bank).fresh(rows)` 创建同种子、同容量的空库观测。调用观测对象的 `construct(name,[i,j],limit,extra=[])`，其中 `i < j`，`extra` 是回放用的 `{x,y}` 列表。仅当 `reason == "candidate"` 时调用返回值的 `review(tests)`。若要保留多项旧能力，使用[自主课程](CURRICULUM.md)的模块库和迁移流程。

## 复现实验

在源码目录执行以下命令。请使用新的输出文件名。[实验脚本](../examples/feedback/invention_study.py)运行 96 轮，调用 [Chaos 报告程序](../examples/feedback/invention-report.chaos)生成可离线打开的交互页。

```sh
python3 -m examples.feedback.invention_study --html invention.html > invention.json
```

三对输入、四种倍率形成 12 台模拟仪表。分段组每四轮换一对，轮换组每轮都换。每个候选用两个点验收。两组全部结束后，每个通过的模型还要在另外六个点上完全正确才计分。没有新模型的轮次也计入分母。

| 策略 | 每组总读数 | 分段通过 | 轮换通过 |
| --- | ---: | ---: | ---: |
| 每轮从 XY 开始，只试一次 | 60 | 4/12 | 4/12 |
| 保留顺序，清空连续落空次数 | 60 | 6/12 | 1/12 |
| 保留顺序和连续落空次数 | 60 | 6/12 | 5/12 |
| 每轮从 XY 开始，最多试三次 | 72 | 12/12 | 12/12 |

总读数包括基准测量，不含验收和事后复测。轮换序列参与了探测规则调整，结果用于回归检查。独立测点只能检验已接入函数在这些输入上的表现，不能证明策略对任意环境有效。

**适用边界**　当前实现针对小型、确定、可重复测量的单输出任务。三阶交互、只在其他幅度出现的信号、噪声、非零截距和多对同时起作用都可能导致漏检或拟合失败。测量点和候选结构来自有限集合，输入空间与验收标准由应用提供。一次求值还受运行时步数和超时限制。
