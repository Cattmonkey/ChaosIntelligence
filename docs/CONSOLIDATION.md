# 模块重构与独立复验

三个网络已经占满三个位置。它们各自计算 **X − Y、X、Y**。用户要读差值、横向值和合计，接下来还需要 **X + 2Y**。能否让原来的三个位置同时服务四项任务？

`std/plasticity` 可以从旧任务的实际输出寻找更小的组合。在这个例子里，差值可以改由 X 和 Y 相减得到。释放第一个位置后，再用它学习新任务所需的剩余误差。调用方只提供输入和旧状态，不用手写哪些任务可以合并。

## 先运行一次 Bot

在源码目录执行下面的命令。已安装时用 `chaos`，解压项目包后用 `./chaos`，Windows 用 `.\chaos.cmd`。默认示例离线运行，使用内置快照，不读写项目记忆。

```sh
./bin/chaos run --example compact
./bin/chaos run --example compact --input-json '"reject"'
```

[Bot 程序](../examples/feedback/consolidate_modules.chaos)只运行一轮。默认输入得到 `compacted`，原编号 1、2 的模块保留，重排为 0、1。三个任务分别用两份新输入复验，共 6 次比较。再给它 `[5,2]`，差值、横向值和合计分别是 3、5、7。

第二条命令只在横轴上寻找结构。只要 Y 为零，三项读数就相同。Bot 选中了一个模块，但在复验时 `x` 和 `blend` 失配，返回 `review`，原库保留。它不会根据这次失败继续挑选其他方案。

## 从零训练，腾出位置，再学一项

选用一个新数据库。依次执行下列命令，每次都启动一个独立进程。字符串参数中的双引号是 JSON 的一部分。

```sh
for step in 0 1 2 '"full"' '"mislead"' 3 4 '"status"'
do
  ./bin/chaos run --example compact --db ./compact.sqlite3 --input-json "$step"
done
```

如果用项目包，先执行 `./chaos run --example compact --persistent --input-json 0`，再按表格顺序替换末尾的输入。示例使用单独的记忆键 `lab.compact.v1`。

| 输入 | 执行的操作 | 写入后的记忆版本 | 模块数 | 已学任务数 |
| --- | --- | ---: | ---: | ---: |
| `0` | 学习差值 X − Y | 1 | 1 | 1 |
| `1` | 学习横向值 X | 2 | 2 | 2 |
| `2` | 学习合计 X + Y，补学 Y | 3 | 3 | 3 |
| `"full"` | 尝试学习 X + 2Y，容量已满 | 3 | 3 | 3 |
| `"mislead"` | 尝试合并，复验失败 | 3 | 3 | 3 |
| `3` | 以 X 和 Y 重组全部旧任务 | 4 | 2 | 3 |
| `4` | 以 Y 为起点，学习剩余的 X + Y | 5 | 3 | 4 |
| `"status"` | 只读查询，在 `[5,2]` 上得到 3、5、7、9 | 5 | 3 | 4 |

数字表示写入前预期的项目记忆版本。重复使用过期数字会返回 `conflict`。遇到冲突先查 `"status"`。学习与重构分开提交，应用可以在两次提交之间审阅结果。

若想让程序在容量不足后自行安排下一轮重构，可运行[自主课程实验](CURRICULUM.md)。决策会检查需求是否仍然存在，以及最近是否已尝试过重构。

## 在自己的 Chaos 程序里重构

把旧库、发现用的输入向量和复验用的输入向量传给 `P.compact`。旧函数本身给出参考值，因此不需要提供标签。

```chaos example=compact-routes
import "std/plasticity" as P;
import "std/neural" as N;

fn sensor(a,b) { [N.dense([[a,b]],[0])] }
let old = {
  schema:1, generation:3, capacity:3, seed:sensor(0,0),
  modules:[sensor(1,-1),sensor(1,0),sensor(0,1)],
  routes:{
    diff:{left:0,right:null,sign:1},
    x:{left:1,right:null,sign:1},
    blend:{left:1,right:2,sign:1}
  }
};
let result = P.compact(old, [[3,0],[0,3],[-2,1]], [[4,-2],[-1,-2]]);
let read = P.readout(result.state, ["diff","x","blend"]);
let out = read([5,2]).outputs;
[result.reason,result.kept,result.released,result.reviewed,out.diff,out.x,out.blend]
```

结果为 `["compacted",[1,2],1,6,3,5,7]`。旧的 `P.compile` 和 `P.readout` 闭包继续使用创建时的快照。要切换到新结构，按任务名重新编译，再交给 [Bot](NATIVE_BOTS.md) 或 [C.bind](COGNITION.md)。不要跨版本缓存模块下标。

## 为什么互不重复的输入也可能不够

下面的两组输入都是二维向量，所有点却都在横轴上。即使输出完全相等，也没有检验第二个方向。

```chaos example=compact-coverage
import "std/plasticity" as P;
import "std/neural" as N;

let old = {
  schema:1, generation:2, capacity:2, seed:[N.dense([[0,0]],[0])],
  modules:[[N.dense([[1,0]],[0])],[N.dense([[1,1]],[0])]],
  routes:{x:{left:0,right:null,sign:1},sum:{left:1,right:null,sign:1}}
};
let r = P.compact(old, [[1,0],[-1,0]], [[2,0]]);
[r.reason,r.accepted,r.released,r.state == old]
```

结果是 `["coverage",false,0,true]`。换用不同方向、不同幅值和靠近实际工作边界的输入。建议另外保留一组从未用于选择或复验的样本，在交付前独立测试旧任务和新任务。

## 选择规则和边界

1. 检查[模块库](PLASTICITY.md)和输入。发现集需 2 到 8 个向量，复验集需 1 到 6 个向量，宽度与网络输入一致。两组内外均不允许重复，`[1,0]` 与 `[1.0,-0.0]` 算同一个输入。
2. 只用发现集批量计算每个网络的输出。枚举单个模块、两个不同模块的和及两个方向的差。每个任务保留输出数值和类型都与旧任务相等的连接。
3. 在所有能承载全部任务的更小集合中，优先选模块最少的，其次选总连接数最少的。仍相同时按子集掩码从小到大选择，编号 0 对应最低位。最多 4 个模块、8 项任务、22 种连接、14 个非空真子集。权重不参与训练。
4. 固定唯一方案，按原编号升序排列保留模块，重写连接。用复验集对照新旧路径。即使一个任务失败也会检查其余任务，不会换方案重试。
5. 输出全部匹配后，默认检查两组输入合起来是否覆盖整个仿射空间。先按各坐标最大绝对值缩放，再以首个输入为原点做差。每轮在所有剩余行和列中选绝对值最大的主元消元。遇到全零坐标或缩放后主元绝对值不超过 `1e-10` 时拒绝。宽度为 d 至少需要 d + 1 个点。这个数值检查能发现共线、共面等盲区，但有限样本无法证明任意非线性模型在全部输入上等价。

`P.compact(state,probes,review,requireSpan=true)` 是纯函数。仅在对照实验中用命名参数 `requireSpan=false` 关闭方向覆盖检查，独立输出复验仍然执行。输入无效时抛错。模型深度、任务数和数据量会共同消耗执行步数，即使只用单层网络，4 个模块、8 项任务配合 8 个发现点和 6 个复验点，也可能超过默认 30,000 步。请分开运行重构和学习，用有代表性的样本检查单轮开销。

| 字段 | 含义 |
| --- | --- |
| `reason` | `compacted` 已采用，`unchanged` 没有更小的组合，`review` 输出不符，`coverage` 输入方向不足 |
| `accepted`、`state` | 仅 `compacted` 为真。其他情况都返回原状态。任务数 `generation`、种子和容量不变 |
| `before`、`after`、`released` | 本次实际的原模块数、最终模块数与释放位置数。拒绝时释放数为零 |
| `kept` | 候选方案打算保留的原编号。没有候选时列出原库的全部编号。调用时以 `state.routes` 为准 |
| `reviewed`、`failed` | 逐项复验的输出数量和不一致的任务名。覆盖不足时也可能没有输出失配 |

`await P.consolidate(key,expected,probes,review)` 对已有记忆键执行相同操作，始终开启方向覆盖检查。需要 `memory.read` 和 `memory.compare_exchange`。通过才按版本原子写入并返回 `stored`，未通过返回 `retained`。读到旧版本或写入时版本已变只返回 `{status:"conflict",revision:当前版本}`。后续学习用 [P.revise](PLASTICITY.md)，传入记忆的 `revision`。

## 四组对照与独立测试

从源码运行[复现实验](../examples/feedback/consolidation_study.py)，用新的输出文件名。生成的[离线报告](../examples/feedback/consolidation-report.chaos)可切换连接图、四组对照和复验盲区。

```sh
python3 -m examples.feedback.consolidation_study --html compact.html > compact.json
```

各组使用同一份从零训练的快照，尝试加入同一个新任务。每项任务在另外 12 个输入上全部正确才算通过。

| 条件 | 重构结果 | 旧任务保持 | 最终通过 |
| --- | --- | ---: | ---: |
| 直接再学 | 容量已满 | 3/3 | 3/4 |
| 两个方向均有覆盖 | 释放 1 个位置，再训练 4 步 | 3/3 | 4/4 |
| 仅横轴发现，另取离轴输入复验 | 输出不符，拒绝 | 3/3 | 3/4 |
| 全部在横轴，实验性关闭覆盖检查 | 错误合并，释放 2 个位置 | 1/3 | 2/4 |

最后一组重新打开默认检查后得到 `coverage`，保留原库。这里衡量的是模拟任务的读数与模块占用。复验本身需要计算，旧闭包也可能继续持有旧网络，释放模块位置不代表进程内存或延迟按比例下降。
