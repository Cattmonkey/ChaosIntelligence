# 开放式认知架构进化

一台仪表只测横向，另一台只测纵向。如果两台都需要平方，智能体能学会一次，再换个输入使用吗？如果平方和负数归零经常一起工作，能否把这套协作方式变成一个可以再次调用的新算子？

`std/architecture` 用一份状态保存已验证的函数图和学习策略。最初只有通用计算。观察、验收和后续使用提供三种不同的证据，分别决定学什么、能否接纳、以后怎样分工。任务名称只用于查找，程序不从名称推断公式。

## 从一个算子开始

在源码根目录运行[离线示例](../examples/feedback/architecture.chaos)。项目包用 `./chaos` 或 Windows 下的 `.\chaos.cmd`，安装后用 `chaos`。无需模型密钥。

```sh
./bin/chaos run --example architecture
./bin/chaos run --example architecture --input-json '"reject"'
```

第一次运行依次学习 X² 和 Y²，返回同一算子编号 `op1`。策略从 `fresh` 变成 `inherit`，第二次学习只需换输入。把 −3 直接交给新算子得到 9。第二条命令将验收读数改动 1，结果是 `holdout`，没有算子入库。

下面用读数学习一个带权算子。输入端口按表达式中首次出现的顺序编号，系数和符号属于算子自身。调换实参可以直接用于另一项计算。

```chaos example=architecture-operator
import "std/architecture" as A;
let train = [{x:[1,0],y:2},{x:[0,1],y:-3},{x:[2,1],y:1},{x:[-1,2],y:-8}];
fn check(name) { [{x:[3,-1],y:9}] }
let lesson = await A.step(A.create(2),{name:"mix",train:train},check);
let f = A.operator(lesson.state,lesson.operator);
[lesson.reason,lesson.operator,f([1,3]),f([2,-3])]
```

输出 `["accepted","op1",-7,13]`。由样本得到的算子是 `2u − 3v`。换到新任务时，它还会作为候选参与搜索，仍须通过新任务的独立验收。算子可以含平方、正部、带符号的中间表达式和一到两项加权读出。

## 分化要看不同输入上的证据

```chaos example=architecture-transfer
import "std/architecture" as A;
let points = [[0,0],[1,0],[0,1],[-2,-2]];
fn job(k) {
  {name:str(k),train:[{x:x,y:x[k]*x[k]} for x in points]}
}
fn exam(k) { [{x:[3,-2],y:if k == "0" { 9 } else { 4 }}] }
let a = await A.step(A.create(2),job(0),exam);
let b = await A.step(a.state,job(1),exam);
[a.plan.mode,b.plan.mode,b.operation,A.describe(b.state).specialists]
```

返回 `["fresh","inherit","rebind",["op1"]]`。同一表达式至少在两组不同的输入绑定上被接纳，才产生一个专业角色。给同一函数换名字、把同一批输入重放两次都不能凭空增加绑定类型。节点的任务名、算子编号、输入端口和角色分开保存或从已验证的图推导。

## 怎样形成新的协作结构

假设两个专业角色分别计算平方和正部。程序从同时观测到的结果中拟合协作权重。不能从数据中区别两个贡献时，不会给这次协作分配任意权重。

```chaos example=architecture-join
import "std/structure" as S;
let mix = S.join([1,0,4],[0,1,2],[2,-3,2]);
let ambiguous = S.join([1,2,3],[2,4,6],[3,6,9]);
[mix,ambiguous]
```

输出 `[[2,-3],null]`。第一个结果对应 `2 × 平方 − 3 × 正部`。第二组输入始终成比例，无法分辨各自贡献。实际学习中还要回放训练窗口，再由独立验收器裁决一次。

一个任务直接依赖至少两个不同的专业角色，且最近 4 次直接测评中至少命中 3 次时，系统把它的依赖闭包合成一个团队算子。每个原始轴只占一个端口，共享子计算只出现一次。之后可以：

- 通过 `A.run` 把原先多次分层调用替换为一次团队调用。原角色仍然可以单独处理其他请求。
- 从 `A.describe(state).teams` 查看端口顺序及阶段，传给 `A.operator(state,id)` 得到普通可调用函数。传入的是端口参数列表。按原始轴顺序输入请用 `A.compile(state,name)`。
- 在新任务中优先尝试把团队整体当作特征，学习新的权重或激活。成功时 `operation` 为 `extend`。连续失误使窗口内命中不足 3 次时，新请求恢复分层计算。已经编译的函数保留自己的快照。

这里合并的是协作调用。内部仍按已验收的运算顺序计算，分开调用不一定能纠正数据偏移。发现偏移后应先复查独立读数和任务定义。

## 观察一次完整的合并与拆分

用新的数据库文件执行。每个进程只处理一个事件，输入数字也是期望修订号。重复发送 7 用来观察过期写入。项目包可把 `--db ./architecture.sqlite3` 换成 `--persistent`。

```sh
for n in 0 1 2 3 4 5 6 7 7 8 9 10 11; do
  ./bin/chaos run --example architecture --db ./architecture.sqlite3 --input-json "$n"
done
./bin/chaos run --example architecture --db ./architecture.sqlite3 --input-json '"status"'
```

| 输入 | 观察结果 |
| --- | --- |
| 0 到 3 | 学习 X²、Y²、X 的正部、Y 的正部。每次查看 `plan.mode`、`candidates` 和 `operator` |
| 4 | 组合第一个和第四个函数，得到 `e = X² + max(0,Y)` |
| 5 到 7 | 先并行调用 a 和 d，再由通用角色计算 e。三次独立测量都命中，团队获得下一次调用资格 |
| 再发 7 | `conflict`，修订号仍为 8，不重复测量 |
| 8 到 10 | `route.actors` 只有 `team5`。后两次模拟仪表刻意把读数加 1，触发拆分 |
| 11 | `route.waves` 恢复为 `[["a","d"],["e"]]`，最终修订号 12 |

## 在项目里接入 Agent

`A.run(state,name,x)` 默认使用离线函数。`workers` 可以是按角色编号绑定的函数表，也可以是程序显式提供的 Agent 原型。原型派生出的新 Agent 沿用提供方和路由，级别设为 worker，工具列表清空。程序只把数字表达式与当前端口参数送给各角色，不给它们验收标签或工作区。使用外部提供方时可能计费。

在已经得到 `state` 的程序中，可以这样绑定自己的算术服务。这里的 `lab.math` 需要由项目注册，`meter` 由调用方提供独立测量值。

```text
agent base { provider:"lab.math", tools:[], prompt:"按表达式计算，返回一个 JSON 数字。" }
let q = {name:"e",born:5,x:[4,4]};
let result = await A.cooperate(state,q,meter,workers=base);
let next = result.state;
```

`A.agents(state,base)` 可以单独构造角色表。编号在当前快照中有效，图发生变化后应按新状态重新绑定。没有提供 workers 时照常离线计算。若显式绑定的某个角色缺失，程序在调用前报错。返回值允许数值或最多 64 个字符的单个 JSON 数字文本。程序逐步核对结果，错误会阻止下游调用。测量函数只接收 `{name,born,x}`，在工作者全部成功后调用，返回数值。传入 `born` 时使用学习结果记录的诞生轮次。

## 编程接口与边界

| 接口 | 作用 |
| --- | --- |
| `A.create(width,limit=12)`、`A.adopt(bank,limit=12)` | 新建或接入已有 [growth 能力库](GROWTH.md)。导入时保留节点、反馈与版本，从空的策略历史开始 |
| `await A.step(state,{name,train},examine)` | 学习一项任务。提供 3 到 6 组 `{x,y}` 和独立验收函数。返回 `accepted`、`reason`、`state` 和搜索记录 |
| `await A.learn(state,rows,examine)` | 用 `{x,signals}` 行自动选目标。稳定窗口中先尝试较小的未学差距，跳过最近失败的通道 |
| `await A.explore(state,probes,examine)` | 只给坐标，自主提出组合目标。这里的验收器接收目标记录，可返回空列表暂缓。未用搜索策略的提案单独计轮次 |
| `A.describe(state)` | 返回算子、角色、团队、依赖、后续表现及下次计划。调用本身不发起外部请求 |
| `A.assess(state,{name,born,x,y})` | 为已得到的独立结果记分。预测失败只扣直接任务，成功时共享依赖只计一次 |
| `await A.cooperate(state,q,meter,workers=base)` | 先检查版本和输入，再按依赖分批调用、独立测量并记录。使用返回的 `state` 推进 |
| `A.controller(examine,workers=base,measure=meter)` | 获取持久 Process 的转换函数。传入 `null` 等待，事件为 `{task:job}`、`{learn:rows}`、`{explore:probes}`、`{assess:sample}` 或 `{cooperate:q}` |
| `await A.revise(key,expected,event,examine,initial=state)` | 使用同一事件格式按版本写入，后续省略 initial。可传 workers 和 measure。写入冲突不会自动重试，已经发出的外部调用无法撤回 |

`A.step` 和 `A.learn` 使用 [策略模块](STRATEGY.md) 最近 6 次搜索结果，在常规搜索和优先换输入之间选择。两者都可尝试专业角色的协作。训练决定唯一候选，验收只决定是否接纳，失败会影响下一轮。编号、回调和测量值的作用范围分开，持久状态只包含数据。只从可信存储恢复快照。

每轮预算为 1 到 12 组，每组至多 3 个候选。节点数为 0、1 到 2、3 到 4、5 到 6 时，默认上限依次为 12、10、6、4 组。`std/strategy.allocate` 把当轮上限绑定到反馈闭包，实际记入策略的 `tried` 使用组数，`candidates` 是候选数。宿主运行步数另计，较复杂的图和外部回调请分轮执行。

`std/growth.repertoire` 负责提取已学算子和绑定，`std/growth.study` 按给定策略复用原有验证流程，`std/structure.join` 拟合双输入协作权重。无需复制计算图或在运行时执行生成的源码。

当前覆盖 1 到 4 维数值输入、至多 6 个已验证节点。自动换输入枚举一元和二元算子，使用确定性数值与精确验收。训练点和验收点须在本轮互斥，后续测评按节点保留原窗口和最近 8 个直接测评坐标用于去重。库满默认保留，显式传 `replace=true` 时沿用原有叶节点保护规则。有限样本上的成功无法证明任意新环境下的效果。

## 复现对照实验

在源码根目录运行[实验脚本](../examples/feedback/architecture_study.py)，输出[交互报告](../examples/feedback/architecture-report.chaos)和原始记录。请使用新的文件名。

```sh
python3 -m examples.feedback.architecture_study --html architecture.html > architecture.json
```

固定六个合成读数任务。连续学习组检查 19 个表达式，通过 6 项。逐次重置组检查 66 个，通过 4 项。每个接纳的任务都在额外 4 个点复测。用同一份已学状态再分三组，每组 32 个请求。只预测组始终保持分层调用，持续提供正确结果时两条协作路径都合并。第 8 次后只改变 e 的读数时，e 拆分，f 仍合并。这些结果验证了该实验内搜索顺序、分工及路径的变化。没有测量生产环境的速度、成本或通用智能水平。
