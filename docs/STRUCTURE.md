# 自主神经结构搜索与跨任务迁移

一台仪表已经能算出横向读数 X、差值 X − Y、合计 X + Y 和加权值 X + 2Y。第五项读数在横轴和纵轴上总是零。上一次[自主课程](CURRICULUM.md)把它当作零函数，换到别的输入就错了。

让 Bot 看几个两个坐标都非零的点，允许它尝试一种新结构。它能利用旧函数学会乘积 XY 吗？再加一项 XY + X，是否需要第五个模块？

## 一条命令看结果

在源码根目录运行[结构搜索示例](../examples/feedback/structure.chaos)。安装版用 `chaos`，解压后的项目包用 `./chaos`，Windows 项目包用 `.\chaos.cmd`。全程可离线运行。

```sh
./bin/chaos run --example structure
```

快速示例预置了合计与差值两个函数。Bot 在第 14 次尝试找到候选，在两个独立输入上通过验收。查看输出中的 `architecture`，两个输入特征来自 `blend` 和 `diff`，激活为 `square`，输出权重为 `[0.25,-0.25]`。

```text
0.25 × (X + Y)² − 0.25 × (X − Y)² = XY
```

在没有参与搜索和验收的输入 `[4,-3]` 上，`prediction` 为 `-12`。乘积用来生成模拟传感器的标签。搜索器只能读取数值列，运算符、来源编号和系数由训练数据决定。可以把目标换成别的名称。

下列命令分别移除一项条件或改动验收读数。每次从独立快照开始，不写入记忆。

| 给上面命令追加的参数 | 改变的条件 | 预期结果 |
| --- | --- | --- |
| `--input-json '"full"'` | 只许用原有两个位置 | `capacity`，没有尝试 |
| `--input-json '"blind"'` | 只沿坐标轴观测 | `training`，等待非零信号，未调用验收 |
| `--input-json '"cold"'` | 没有可迁移的旧函数 | `training`，在两个原始轴上找不到合格结构 |
| `--input-json '"reject"'` | 第二个验收标签偏差 1 | `holdout`，候选与成功组相同，保留原库 |

没有旧函数或还不知道该测哪些点时，试试[自主探测与网络构造](INVENTION.md)。它会从空库生成双轴探测任务。这里保留 `cold` 作为只使用原始输入轴的对照。

## 接着上次的数据库学习

如果上一课已经运行到记忆版本 7，直接从第二段开始，把路径改为已有的实验数据库。否则在新数据库中先学前四项。不要在真实业务库里跑教学示例。

```sh
for n in 0 1 2 3 4 5 6
do
  ./bin/chaos run --example curriculum --db ./course.sqlite3 --input-json "$n"
done
```

```sh
./bin/chaos run --example structure --db ./course.sqlite3 --input-json 7
./bin/chaos run --example structure --db ./course.sqlite3 --input-json 8
./bin/chaos run --example curriculum --db ./course.sqlite3 --input-json '"status"'
```

在解压版中，把每条命令的 `./bin/chaos` 换成 `./chaos`，并把 `--db ./course.sqlite3` 换成 `--persistent`，始终使用同一项目目录。示例共享 `lab.curriculum.v1`。查询状态可以随时运行，重复输入旧版本会得到 `conflict` 与当前版本。

| 预期版本 | 发生了什么 | 写入后的版本 |
| --- | --- | ---: |
| 7 | 五个新训练点，允许四个位置。常规课程已阻塞，自动尝试 17 个候选并接入第四个网络 | 8 |
| 8 | 新任务 XY + X 直接组合第一和第四个模块，`operation` 为 `compose`，梯度更新为零 | 9 |
| 查询 | 输入 `[5,2]`，验证 `diff=3, x=5, blend=7, heavy=9, fault=10, shift=15` | 9 |

这里有更多可复用的读数，候选数与快速示例不同。版本表示提交次数，教学示例用版本选择一批传感器数据。自己的程序应当从环境获取观测，并独立管理版本。

## 在自己的程序里使用

下面从空库学习一个非线性信号。验收函数只在唯一候选通过训练检查后调用。它可以由普通函数、异步函数或项目注册的 Agent 提供。

```chaos example=structure-start
import "std/neural" as N;
import "std/plasticity" as P;
import "std/curriculum" as U;

let start = U.create(P.create([N.dense([[0]],[0])]));
let rows = [{x:[-1],signals:{power:2}},
            {x:[0],signals:{power:0}},
            {x:[2],signals:{power:8}}];
async fn examine(name) { [{x:[3],y:18}] }
let r = await U.explore(start,rows,examine);
let power = P.compile(r.state.bank,"power");
[r.reason,r.architecture.activation,r.architecture.weights,power([-4])]
```

得到 `["accepted","square",[2.0],32.0]`。新任务仍然是普通可调用函数。已创建的旧闭包继续使用各自的快照。

希望 Bot 自行判断何时换结构时，给原有课程接口加上 `search={}`，或写明容量和搜索预算。下面把一轮普通学习与下一轮只读计划连起来。

```chaos example=structure-next
import "std/neural" as N;
import "std/plasticity" as P;
import "std/curriculum" as U;

let state = U.create(P.create([N.dense([[0]],[0])]));
let rows = [{x:[-1],signals:{energy:1}},{x:[1],signals:{energy:1}}];
fn examine(name) { [{x:[2],y:4}] }
let opts = {capacity:3,limit:12};
let a = await U.step(state,rows,examine,[],[],search=opts);
let b = U.plan(a.state,rows,search=opts);
[a.reason,b.action,b.name]
```

得到 `["holdout","explore","energy"]`。下一次 `U.step` 传回完整的 `a.state`，使用新的独立验收点。运行时会检查本轮训练和验收输入互异。跨轮样本隔离由提供数据的程序负责。

| 调用方式 | 用途 |
| --- | --- |
| `await U.explore(state,rows,examine,capacity=null,limit=48)` | 直接在未登记通道中选择一个，尝试结构搜索。容量默认沿用旧值，显式设置时只能保持或增加到 4 |
| `U.plan(...,search={})` | 只读计划。沿用现有优先级，常规课程返回 `blocked` 时才选择 `explore` |
| `await U.step(...,search={capacity:4,limit:48})` | 每轮只做一件事，先尝试常规学习或重构，下一轮才可能进入搜索 |
| `U.controller(...,search={capacity:4})` | 把相同策略绑定到 [Process](PROCESSES.md)。结构搜索的输出包含 `architecture` 和 `tried` |
| `await U.revise(...,search={capacity:4})` | 对当前记忆版本执行并原子提交。冲突时不覆盖其他工作者的结果，不重放回调 |

`search=null` 是原有四个接口的默认值。结构搜索需要显式开启。常规学习的 `budget` 限制梯度更新，结构搜索的 `limit` 只限制试过的候选数，取 1 至 64。允许零梯度不等于禁止计算或改变状态。需要只读检查时请用 `plan`。

## 直接检查候选结构

`std/structure` 提供低层数值函数，不需要网络库。输入按列排列，目标按行排列。下例只给两列观测和目标，没有任务名或验收数据。

```chaos example=structure-columns
import "std/structure" as S;
let r = S.fit([[2,0,0,-2,2],[0,2,-2,0,2]],[1,-1,-1,1,0]);
[r.reason,r.activation,r.indices,r.weights]
```

得到 `["candidate","square",[0,1],[0.25,-0.25]]`。候选只符合训练集，尚未独立验收。

1. `S.fit(columns,targets,limit=48)` 接受 1 至 12 列、2 至 8 行，所有输入数值绝对值不超过 9007199254740991。全零目标没有足够信息，跳过搜索。
2. 先枚举单列，依次尝试线性、平方、ReLU。再按列编号枚举双列组合，每对依次尝试这三种激活。两列使用相同激活，至少需要三行。输出层无偏置。
3. 由非零目标所在行求单列系数，双列则另取一行构成独立方程。跳过近似相关的方向、零系数和越界系数，逐点核对全部训练值。按顺序选择首个完全匹配的候选，找不到时返回 `training` 或 `budget`。
4. 课程从单层线性网络及其加减组合中复制权重和偏置，按任务名排序，补入原始输入轴，对参数相同的投影去重。旧任务可以是任意名字。结构搜索不改写旧函数。
5. 生成两层全连接网络，重新运行全部训练输入，防止合并参数后出现舍入偏差。再用 1 至 6 个不同的独立输入验收，拒绝时不根据验收标签改选第二名。

`architecture` 记录激活、投影来源与输出权重。来源中的 `task` 是旧任务名，`axis` 是从零开始的输入维度编号，二者只填一项。`tried` 包括未通过的尝试。`errors` 列出验收绝对误差，未送验时为空。`updates` 只统计梯度更新。

## 兼容性与边界

- **旧库与新库**　原有 `schema=1` 模块必须与种子同形。结构验收成功后才切换到 `schema=2, mixed=true`，可保存不同形状的标量网络，输入宽度仍须相同。旧种子、旧模块及其路由不变。读取新快照需要支持此格式的运行时。升级前请保留原始数据库副本。
- **失败和恢复**　普通学习最近 9 次和结构搜索最近 8 次尝试按时间合并保存。同一代中，搜索失败的名称暂时跳过。上次为 `budget` 时提高候选上限，或上次为 `capacity` 时腾出位置或提高容量，可以重新开放。全零窗口不记入失败历史，有新观测可继续。已学通道发生漂移时两种路径都暂停。
- **精度与规模**　目前面向小规模、无噪声、要求精确匹配的标量任务。只从已有方向和输入轴中选择，不搜索任意深度或连续方向。浮点抵消、噪声和量纲差异都会影响结果。深网络、多个通道和大批次可能超过每次默认 30,000 步的求值预算。请分轮处理，先缩小窗口。
- **硬件**　搜索在 Chaos 解释器内运行。接入的全连接网络可交给 [std/torch](GPU_COMPUTE.md) 批量执行。GPU 使用浮点数，结果需按使用场景复核。

## 复现实验

从源码根目录执行[实验脚本](../examples/feedback/structure_study.py)，请用新文件名保存数据与[交互报告](../examples/feedback/structure-report.chaos)。

```sh
python3 -m examples.feedback.structure_study --html structure.html > structure.json
```

脚本从空库重放上一课的八轮观测，再比较五组条件。原库保持三个位置时无法增加网络。允许四个位置但只看坐标轴，或从空库仅用两个原始方向，都不能学会乘积。改错一项验收标签后，同一候选被否决。保留旧函数、增加一个位置并补充观测时，乘积通过验收。随后普通学习组合出 XY + X。最终六项读数在另外 12 个输入上全部正确，共 72 次预测。这是合成任务的结果，不能推广为任意任务的成功率。

设计参考[渐进式神经网络](https://arxiv.org/abs/1606.04671)中对历史特征的利用和[动态扩展网络](https://arxiv.org/abs/1708.01547)中按任务扩充容量的思路。这里复制已学投影，以确定性枚举和独立验收决定是否加入一个小网络。
