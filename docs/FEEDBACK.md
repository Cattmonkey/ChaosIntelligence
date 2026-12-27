# 用反馈改进程序与语言扩展

假设你希望 `amplify!(read())` 把读数乘三，又要求传感器只读一次。把 `read()` 写三遍，计算出的数可能正确，读取次数却已改变。Chaos 可以把这两条要求写进测试，生成不同的宏定义，在同一个程序包里试验，最后保留有证据的候选。

## 五个离线入口

在包含源码的仓库根目录运行。Windows 可将 `./bin/chaos` 换为 `.\bin\chaos.cmd`（如已安装命令，也可直接使用 `chaos`）。五个例子都无需密钥或外部设备。

```sh
./bin/chaos run examples/learning-language/main.chaos
./bin/chaos run examples/feedback-machine.chaos
./bin/chaos run examples/feedback/bell.chaos
./bin/chaos run examples/feedback/reservoir.chaos
./bin/chaos run examples/feedback/online-readout.chaos
```

| 要验证的问题 | 打开源码 | 应见结果 |
| --- | --- | --- |
| 宏能否改进自己的求值方式 | [主程序](../examples/learning-language/main.chaos) 和 [初始宏](../examples/learning-language/dialect.chaos) | `before.total=14`，`after.total=42`，两者各读取一次，当前运行仍为 14 |
| 暂停和续跑是否改变结果 | [两计数器机](../examples/feedback-machine.chaos) 和 [指令解释器](../examples/counter-machine.chaos) | 直接执行与续跑都在第 5 步停机并得到 42，另一张表用完预算仍未停机 |
| 测量能否驱动下一条指令 | [Bell 电路](../examples/feedback/bell.chaos) | 两个分支各约 0.5，按首位纠正后第二位为零的概率约为 1，同时输出 OpenQASM 3 |
| 旧输入多久会消退 | [非线性储备池](../examples/feedback/reservoir.chaos) | 八步内两条状态轨迹的最大分量差从 0.5 降到约 0.00251 |
| 可以只训练读出层吗 | [训练与留出](../examples/feedback/online-readout.chaos) 和 [流式读出库](../examples/feedback/readout.chaos) | 训练 10 步，冻结权重后在不同初值上预测 6 步，留出均方误差约为 0.00000552 |

## 反馈是一个函数

把下一步写成 `step({state,turn})`。它返回 `process_step(state,output,done)`，分别表示下轮状态、本轮可见结果和是否结束。只需这一种形状，即可切换单步、异步流和长期任务。

```chaos example=feedback-controller
import "std/feedback" as F;

fn sense(c) { process_step(c.state, 42 - c.state) }
fn policy(gap) { min([2, gap]) }
fn advance(c) {
  let next = c.state + c.action;
  process_step(next, c.turn, next == 42)
}
let step = F.controller(sense, policy, advance);
let prefix = await F.run(step, 37, 2);
let end = await F.run(step, prefix.state, 4, offset = prefix.output);
[prefix.state, prefix.done, end.state, end.output, end.done]
```

结果为 `[41,false,42,3,true]`。第二次只消耗一轮。示例特意把轮号写入 `output`，其他程序可自己保存已完成轮数，传给 `offset`。有随机数、外部读数或闭包可变状态时，单靠轮号与状态无法保证重放相同。

| 导出 | 语义 |
| --- | --- |
| `F.controller(sense, policy, advance)` | 创建异步转移函数。`sense` 收到完整上下文副本，返回观测后的状态与观测值。若已完成，略过后两步。`policy` 只收到观测值的副本。`advance` 接收 `{state,turn,observation,action}`，返回下一帧。 |
| `F.frames(step, initial, limit, *, offset=0)` | 冷异步生成器。每次拉取最多执行一次转移，轮号从 `offset+1` 开始。没有初始帧，终帧只发一次。 |
| `await F.run(step, initial, limit, *, offset=0)` | 消费同一生成器并返回最后一帧。零轮时返回初态、`null`、`false`。用尽轮数不会伪造完成标志。 |
| `await F.refine(base, module, propose, cases, limit=4)` | 在固定测试下改进项目内一个源码模块，返回候选、基准、最佳报告与尝试记录。 |

轮数与偏移取非负整数。函数、可调用实例、Agent 或异步函数都可以实现回调。回调返回的冷 Task 由任务组接管一层，借来的运行中 Task 会被拒绝，嵌套 Task、生成器和活对象不能充当数据。每次交付前已关闭该步所属的任务组。取消不能撤销外部已经完成的动作。

状态、输出和动作使用 [Process](PROCESSES.md) 的有限 JSON 数据约束，单项最多 40,000 个紧凑 JSON 字符。复数可用 `numeric_encode` 与 `numeric_decode` 跨越边界。控制器的上下文副本与改进循环的测试副本还受 `json_copy` 的深度 32 限制。保存状态时只保存数据，须由调用程序重新提供同一转移函数。将控制器绑定导出为 Process 步进函数，可以让 `sense` 继续接收消息和轮次。普通 `F.run` 不创建持久任务。

对 Agent 指定 `policy` 时，控制器只传观测值。直接让 Agent 担任 `step` 则会交出完整状态。闭包捕获的值、Agent 自己的上下文和已授予的工具仍由调用方管理。控制信息的传递范围与能力授权是两个问题。

## 在编程时改进宏

[宏](MACROS.md) 改变表达式怎样展开。`F.refine` 可以改写已存在的普通模块或宏模块。程序入口和测试入口不能成为目标。每次只替换指定文件的完整源码，保持入口、其余文件和方言版本。编译使用原解析器和宏展开器。

1. 从 `current_program()` 取得当前源码版本，复制 1 到 16 条测试并先测基准。基准全过或预算为零时不调用提议者。
2. `propose` 收到 `{module,turn,source,failed,previous}`，返回完整源码字符串。`source` 是当前最佳版本，`failed` 是从 0 开始的失败索引，`previous` 是上一轮的判定，首轮为 `null`。协议不自动发送测试值、其他文件或真实回执。外部模型仍会收到选中模块的源码，敏感项目应使用本地函数。
3. 对可编译候选执行相同的 `program_probe`。每个用例有新解释器，显式 [fixtures](AGENT_TESTING.md) 可代替真实效果。同一次探测复用已编译入口，候选之间互相隔离。普通编译错误用错误码反馈，取消与资源耗尽中止本次改进。
4. 只有失败集合严格缩小，候选才成为下一轮的基础。已经通过的用例必须保持通过。`history[i].accepted` 表示内部择优，`failed=null` 表示未通过编译。默认最多 4 轮，可设 0 到 16，仍受运行时总预算限制。
5. `passed` 为真才会返回可用的 `candidate`。未全过时它是 `null`，`report` 保留最佳结果。基准已全过则返回原 Program。`baseline`、`report` 都带源码与用例哈希，可核对证据。

示例从一项开始生成加法表达式。首轮把参数直接展开两遍，零输入的结果仍为零，但读取次数变成两次。失败索引 2 触发下一轮引入局部绑定，只求值一次，再生成三个加数。你可以把生成器换成普通异步函数或返回完整源码的 Agent。让模型掌握任务要求时，可在包装函数里主动加入已筛选的规格或诊断。

默认只预览。持久采用使用 [Program](SELF_PROGRAMMING.md) 的 `program_adopt`，需要当前快照、`program.adopt` 和再次验证。旧运行保持原语义，后续运行读取新项目版本，可在[程序历史](PROGRAM_HISTORY.md)中复查。CLI 默认的内存项目随命令退出而消失，采用不会改写磁盘上的 `.chaos` 文件。无源码执行镜像不能反射丢失的原始模块。

这套机制通过 `program_edit` 的 `replace_source` 操作迭代项目的宏和函数。它没有修改解释器、替换标准库或给 Agent 新权限。省略 fixtures 时，程序可以捕获工具不可用的异常并返回后备结果。若需要检查是否有未声明的工具调用，可在用例中写 `fixtures:{}`。有限测试不能证明任意输入的正确性。采用前应审查源代码差异、依赖和真实运行时的效果。

## 让编程助手比较草稿

在 IDE 或 `chaos assist` 中，可以明确要求助手用 `draft.refine` 比较同一模块的多种写法，并给出固定输入、期望和边界条件。例如，在当前项目的 `main.chaos` 调用 `work.chaos` 的 `answer(input)` 时，可以这样提问。

> 请用 draft.refine 改进 work.chaos 中的 answer。输入 0、21、-3 应分别返回 0、42、-6。比较候选，保留调用接口，给我看修改和验证结果。

助手工具最多接收 4 份候选，运行同一个 `F.refine`。通过全部测试后，工具才会把选中的内容放入草稿。原本就通过或候选未全过时，草稿保持原状。助手仍可通过其他显式编辑工具继续工作，后续源码变化会让旧验证记录失效。最终的程序校验只检查结构，用户仍要审阅和应用提案。助手请求按已有模型配置计费。

## 面向不同计算后端

[OpenQASM 3](https://openqasm.com/intro.html) 和 [IBM 动态电路](https://eu-de.quantum.cloud.ibm.com/docs/en/qiskit/classical-feedforward-and-control-flow) 描述了如何将测量值送回经典控制。Bell 示例从同一组门产生数值动作和电路文本。加上 `--input-json 0` 反转触发条件，第二位归零的概率应从约 1 变到约 0。导出只覆盖示例的五个指令位置。具体设备仍需检查门集、动态控制能力与时序。

[Cai 等人的储备池计算研究](https://www.nature.com/articles/s41928-023-01069-w)提供了非线性和衰减记忆的计算视角。[量子储备池反馈研究](https://www.nature.com/articles/s41534-025-01144-4)也讨论了读出与内部记忆的关系。这里采用纯数学模型和合成信号，将状态转移、读出、控制决策分开，便于替换计算函数。两组储备池数据均来自本机数值计算，没有接入生物设备。

候选生成与自动评价分离的思路也可参看 [AlphaEvolve](https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/)。Chaos 中的判定完全由调用方固定的测试及已有程序版本协议完成。群体并行和策略配置的演进分别见[群体计算](SWARM.md)与[行为配置改进](HARNESS_EVOLUTION.md)。
