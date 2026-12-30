# 主动观测与共享函数发现

多个函数在已知的输入上都算对了，下一次测哪里？三个设备各自学到了校准程序，能否从中提取一个对第四个设备也有用的函数？

这两个问题分别用 `std/induction.explore` 和 `std/induction.discover` 处理。前者请求新数据来区分候选，后者检查已经通过验证的程序，提取它们共同使用的连续计算步骤。两者都返回普通语言值。只有显式调用 [learn](INDUCTION.md) 才会把新任务写入函数库。

还没有候选函数时，可以先从[样例自动合成程序](SYNTHESIS.md)。若要将共享函数作为合成起点，在 `view.status == "found"` 时使用 `I.synthesize(train,{shared:view.steps})`。

## 快速试用

在仓库根目录运行。三次都是独立实验，预算分别为 0、1、2 次补测，无需密钥或设备。安装版使用 `chaos`，完整目录包用 `./chaos`。

```sh
./bin/chaos run --example discover --input-json 0
./bin/chaos run --example discover --input-json 1
./bin/chaos run --example discover
```

[示例源码](../examples/feedback/discover.chaos)中，四个候选在输入 1、2、3 时都返回输入本身。

| 输入 | 原值 | 绝对值 | 上限 5 | 上限 8 | 读数相同的最大组 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 0 | 0 | 0 | 0 | 4 |
| −1 | −1 | 1 | −1 | −1 | 3 |
| 6 | 6 | 6 | 5 | 6 | 3 |
| 9 | 9 | 9 | 5 | 8 | 2 |

预算为零时，程序只建议测 9。允许一次补测时，读到 9，剩下原值和绝对值两个候选。允许第二次补测时，程序选择 −1，读到 1，留下绝对值函数。若第一次返回 5 或 8，一次观测就够了。

```chaos example=discover-choose
import "std/induction" as I;

let choices = {line:[["add",0]],magnitude:[["abs"]],
               low:[["upper",5]],high:[["upper",8]]};
let known = [{input:1,expect:1},{input:2,expect:2}];
async fn sensor(x) { abs(x) }
let result = await I.explore(choices,known,[0,-1,6,9],sensor);
[result.status, map(fn(h) { h.input },result.history),
 map(I.compile(result.steps),[-6,4])]
```

返回 `["identified",[9,-1],[6,4]]`。实际应用中应先判断状态，再使用 `steps`。在没有可区分的输入时，程序不会请求读数。

```chaos example=discover-abstain
import "std/induction" as I;

let known = [{input:1,expect:1},{input:2,expect:2}];
let candidates = {line:[["add",0]],magnitude:[["abs"]]};
fn observer(x) { throw "Unnecessary measurement" }
let r = await I.explore(candidates,known,[0,3,4],observer);
[r.status,r.remaining,r.history,r.steps]
```

返回 `["ambiguous",["line","magnitude"],[],null]`。扩大到包含负数的观测范围，才有机会区分这两个函数。

## 观测协议

`await I.explore(candidates,known,pool,observe,budget=2)` 是一个冷任务。只在等待时运行。

- `candidates` 将 1 到 8 个名称映射到[整数操作列表](INDUCTION.md)。在请求第一条读数前，程序复制并检查候选。相同操作列表只计一次，按名称排序保留首个，其他名称记在 `aliases`。不同写法即使在可测范围内输出相同，也保留各自的身份。
- `known` 包含 2 到 8 个 `{input,expect}` 样例。`pool` 给出最多 12 个允许补测的输入。输入为绝对值不超过一百万的整数，两组内和两组间均不得重复。
- `observe` 可以是函数、异步函数或智能体。每次只收到选中的一个整数，返回绝对值不超过十亿的整数，或求得该值的一层冷任务。布尔值、浮点数、嵌套任务和越界值报错。回调拥有调用方授予的权限，外部读数的成本和影响由调用方控制。示例只使用仿真。
- `budget` 是 0 到 8 的整数，只限制额外观测次数。程序整体仍受原有计算步数和超时限制。大候选、长表达式和大观测池组合时可能用尽计算预算。

先排除与已知样例不一致的候选。对每个可选输入，按预测输出的整数值分组。选择最大组最小的输入，可使这一步最不利的有效读数留下尽量少的候选。并列时，先比较组大小的平方和，再选择数值更小的输入。在各候选等概率的假设下，平方和除以候选数等于期望剩余数。只更新被排除候选所在的组，不重复调用观测者计算预测。

| 状态 | 含义与建议 |
| --- | --- |
| `identified` | 只剩一个候选。`steps` 可交给 `I.compile` 或 `I.program`。另取未见样例验证后再保存 |
| `ambiguous` | 多个候选在剩余可选输入上没有分歧。扩大观测范围，或保留歧义 |
| `exhausted` | 仍有可用区分点，但本轮预算已用完。`next` 给出建议输入和分组指标 |
| `contradiction` | 没有候选符合已知或新观测。检查测量误差和遗漏的候选 |

`initial` 与 `remaining` 是首次补测前和最后的候选名称。`history` 逐次记录输入、读数 `actual`、补测前后数量 `before/after`、分组指标 `worst/squares`。只有唯一候选才有非空 `steps`。精确整数匹配适用于确定性任务，噪声可能排除正确函数。唯一幸存者也可能在范围外预测错误。

## 从三个任务中提取一个函数

使用新数据库。示例使用 `workspace` 项目的 `discovery.devices.v1` 键。目录包将下列命令中的 `./bin/chaos` 换成 `./chaos`，将 `--db ./discovery.sqlite3` 换成 `--persistent`。请在同一项目目录执行。

```sh
./bin/chaos run --example abstract --db ./discovery.sqlite3
./bin/chaos run --example abstract --db ./discovery.sqlite3 --input-json '"recall"'
./bin/chaos run --example abstract --db ./discovery.sqlite3 --input-json '"extend"'
./bin/chaos run --example abstract --db ./discovery.sqlite3 --input-json -8
```

1. [第一个程序](../examples/feedback/abstract.chaos)为三个模拟设备提供不同的零点。提议函数用已知的对称响应结构和观测值给出各自的校准配方，`learn` 验证三个任务并一次提交。随后 `discover` 自动找到它们共同的 `abs → mul 2 → add 1` 片段，生成 `shared(x) = 2*abs(x)+1`，重新检查 15 个原始样例。
2. 重新运行并传入 `"recall"`。程序从版本化记忆重建，产生相同的共享函数和三个调用方。此时修订号仍为 1。
3. `"extend"` 给出新设备的两条正数读数。直线与共享函数都能解释它们。程序自动选择输入 −1，读到 3，排除直线。两条独立测试通过后，程序将第四个任务 `center` 写入修订号 2。原有名称保持不变。
4. 重启后输入 −8，回放检查后返回 17。此时再用 `"recall"`，可检查四个任务的 20 条样例。

### 结构代价与复用

`await I.discover(key)` 需要 `memory.read`。它重建同一修订的完整函数库，重新验证已保存的程序和样例摘要。每个任务只扫描自己新增的操作，父函数体、别名不会被重复计算。搜索长度至少为 2、出现在至少两个任务中的相同连续片段，允许出现在开头、中间或结尾。对同一片段从左到右取互不重叠的出现位置。

每个原始操作或函数调用计 1，别名计 0。长度为 L 的片段出现 N 次，提取后的净节省为 `N × (L − 1) − L`，其中最后一项是共享定义本身的成本。每次取净节省最大的一个片段，只接受正收益，平局保留先达到该收益的方案。三个设备共 12 步，提取后为 9 个单位。该指标衡量操作结构，不代表耗时或字节数。

- 无收益时返回 `unchanged`，含 `revision`、`before`、`after`、`saved`。空库不会新建记录。
- 有收益时使用 `program_probe` 对改写后的全部函数重新回放原样例，成功才返回 `found`。`call` 是共享函数，`functions` 按原任务名提供改写后的函数，`steps` 是可再次参与提案的操作列表。用 `map(view.call,points)`、`view.functions.left(x)` 调用。生成的 `program` 接收 `[任务序号,整数输入]`，序号对应 `names` 中从 0 开始的位置。
- 共享程序是当前修订上的只读结果。改写不覆盖历史源码，不会自动晋升为全局原语。持久化新任务仍须显式调用 `learn`，使用新的任务名和独立用例。这里能发现重复的操作组合，不能从任意源码创造新的底层算子。

函数库最多保存 8 项任务，但这不保证每次发现都能在默认的 30,000 步内完成。长配方会产生更多候选片段，每条历史样例还要重新验证。建议从学习阶段就按任务关联性分库存放，使用不同的记忆键。发现过程即使超出预算，也不会写入部分结果。

## 对照研究

用源码仓库中的[实验驱动](../examples/feedback/discovery_study.py)生成新报告和 JSON 原始记录。HTML 文件名必须尚未使用。下列命令同时运行主动选点和跨进程复用实验。

```sh
python3 -m examples.feedback.discovery_study --html discovery.html > discovery.json
```

[实验程序](../examples/feedback/discovery-study.chaos)用 3 个斜率、2 个截距和 3 种响应构成 18 个任务。候选类别和饱和位置 5 预先给定。初始输入为 1、2、3。四个可补测输入是 4、6、7、−4，最多补测两次。对照组枚举 12 个有序固定方案。所有方案都在只剩一个候选时停止。独立测试输入为 −10、−3、−1、0、8、9、20，未得到唯一候选或任一点错误都不得分。

| 方法 | 独立测试全对的任务数 | 18 项任务共补测 |
| --- | ---: | ---: |
| 主动选择 | 18 | 30 次 |
| 最佳固定顺序之一，先测 6 再测 −4 | 18 | 30 次 |
| 12 个固定顺序的平均值 | 10 | 31.5 次 |

在这组设计中，主动选择与最佳固定方案持平。三个额外反例单独展示了可测范围不足、假设缺失，以及唯一候选误判。在最后一个反例中，真实输出从输入 7 后停止增长，候选只保留直线。输入 8 时，预测 25，真实读数 22。

### 研究依据

[Nowak 的广义二分搜索](https://arxiv.org/abs/0910.4397)研究了如何通过二值查询划分假设集合。[Jha 等的程序合成研究](https://people.eecs.berkeley.edu/~sseshia/pubdir/icse10-TR.pdf#page=5)使用区分输入向外部请求答案。这里用有限输入池和多值整数分组做逐步选择，没有全局最优或对数查询次数保证。[Stitch](https://arxiv.org/abs/2211.16605)启发了以程序压缩衡量共享函数价值的设计，当前实现限于连续操作片段。
