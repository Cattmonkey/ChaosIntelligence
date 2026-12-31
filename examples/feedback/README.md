# 反馈计算与可替换后端

从源码仓库根目录运行下面三个程序，只需本地 Chaos 环境。它们使用经典 CPU 上的软件计算，运行时无需模型密钥、网络或外部设备。要用同一段读出程序接收外部数字记录，或将动态电路交给本机 Aer 模拟器，见[注册计算后端](#注册计算后端)。

```sh
./bin/chaos run examples/feedback/bell.chaos
./bin/chaos run examples/feedback/reservoir.chaos
./bin/chaos run examples/feedback/online-readout.chaos
```

## 智能体如何从实际动作学习？

从仓库根目录运行 `./bin/chaos run --example circuit`。再用 [credit.chaos](credit.chaos) 比较两种动作归因，用 [agent-heredity.chaos](agent-heredity.chaos) 在四项模拟任务中筛选策略权重。三个程序默认都离线运行。详见[设计、结果与可选模型配置](../../docs/CIRCUITS.md)。

## 新能力值得保留吗？

在仓库根目录运行 `./bin/chaos run --example retention` 对比训练次序。运行 `./bin/chaos run --example consolidate --input-json 1` 查看平均分上升但旧任务退步的拒绝记录。[专门策略](specialize.chaos)演示任务冲突。用 `python3 -m examples.feedback.retention_study --html retention.html` 生成八组初值的交互报告，输出文件须尚不存在。详见[持续学习手册](../../docs/CONTINUAL_LEARNING.md)。

## 预测失准后要不要继续执行？

运行 `./bin/chaos run --example world`，对比加上 `--input-json 1` 后的下一步动作。[控制器](world.chaos)只采纳首步意图。[对照实验](world-study.chaos)让三个策略面对相同扰动。用 `python3 -m examples.feedback.world_study --html world.html` 在仓库根目录生成可离线查看的交互报告，文件名须尚未使用。用[并发提案示例](agent-world.chaos)比较普通函数与智能体提供的路线，默认离线。详见[世界模型手册](../../docs/WORLD_MODELS.md)。

## 如何分辨变慢与倒退？

在仓库根目录运行 `./bin/chaos run --example adapt`，再加 `--input-json -0.25`。用 `python3 -m examples.feedback.adapt_study --html adapt.html` 将 33 组带噪记录和一次突然换向的反例导出到新文件。运行 `./bin/chaos run --example transfer --input-json 0.25`，观察共享权重在平均表现改善时仍被拒绝。参见[实验手册](../../docs/ADAPTATION.md)。

## 记得住上次生成的函数吗？

在仓库根目录用 `./bin/chaos run --example library --db ./sensors.sqlite3` 学习，第二次运行加上 `--input-json -3`。在[函数归纳实验](library.chaos)中查看函数的引用关系。用 `python3 -m examples.feedback.library_study --html library.html` 生成新的离线报告，比较补充一次测量前后的结果。实验设计见[手册](../../docs/INDUCTION.md)。

## 怎样自主选点并发现共享函数？

运行 `./bin/chaos run --example discover`，观察候选怎样从四个缩小到一个。用 `./bin/chaos run --example abstract` 查看三个设备的[共享函数](abstract.chaos)。在仓库根目录运行 `python3 -m examples.feedback.discovery_study --html discovery.html` 生成离线报告。详见[主动观测手册](../../docs/DISCOVERY.md)。

## 可以只给读数，让程序自己写函数吗？

运行 `./bin/chaos run --example synthesize`，查看[三个任务](synthesize.chaos)怎样在没有手写提议者时共享函数。使用 `python3 -m examples.feedback.synthesis_study --html synthesis.html` 生成新的[交互报告](synthesis-report.chaos)，比较匹配、缺失和误用旧函数时的表现。详见[程序合成手册](../../docs/SYNTHESIS.md)。

## 上一轮验收失败后怎么办？

按[四轮示例](../../docs/STRATEGY.md)运行 `./bin/chaos run --example strategy --db ./strategy.sqlite3`，查看[程序](strategy.chaos)如何保留最近六次反馈。研究复现可在源码根目录运行 `python3 -m examples.feedback.strategy_study --html strategy.html > strategy.json`，用[报告模板](strategy-report.chaos)查看固定对照、独立复核和顺序变化。请为每次实验选择新文件名。

## Bot 能学会何时补测吗？

运行 `./bin/chaos run --example cognition` 查看[原生 Bot](cognition.chaos)的决策路径。按[元学习实验](../../docs/COGNITION.md)从源码运行 `python3 -m examples.feedback.cognition_study --html cognition.html > cognition.json`，用[报告模板](cognition-report.chaos)对照两组新设备，检查最后一次剪枝为何被否决。每次导出请用新文件名。

## 只有三个模块的位置，能学会几项任务？

用 `./bin/chaos run --example plasticity` 让[原生 Bot](plasticity.chaos)分配训练步数。参照[实验手册](../../docs/PLASTICITY.md)运行 `python3 -m examples.feedback.plasticity_study --html plasticity.html > plasticity.json` 生成四种方法的对照数据与[离线报告](plasticity-report.chaos)。每次使用新的文件名。

## 容量已满，能腾出一个位置吗？

运行 `./bin/chaos run --example compact` 查看[重构 Bot](consolidate_modules.chaos)保留了哪些模块。按[手册](../../docs/CONSOLIDATION.md)用 `python3 -m examples.feedback.consolidation_study --html compact.html > compact.json` 比较四组实验，打开[交互报告](consolidation-report.chaos)查看复验盲区。每次使用新的文件名。

## 下一课由谁选择？

运行 `./bin/chaos run --example curriculum`，用[自主课程示例](curriculum.chaos)尝试从观测中选择任务。按[手册](../../docs/CURRICULUM.md)运行 `python3 -m examples.feedback.curriculum_study --html course.html > course.json`，在[交互报告](curriculum-report.chaos)中比较自主选择与 24 种固定顺序。每次使用新的文件名。

## 学过的加减法能帮 Bot 学乘法吗？

运行 `./bin/chaos run --example structure` 查看[新网络](structure.chaos)选择了哪些特征。按[手册](../../docs/STRUCTURE.md)执行 `python3 -m examples.feedback.structure_study --html structure.html > structure.json`，查看[五组对照和独立复测](structure-report.chaos)。请使用新文件名。

## 没有旧函数，怎样找到互相影响的输入？

运行 `./bin/chaos run --example invent`，查看[空库探测](invent.chaos)和独立验收结果。按[手册](../../docs/INVENTION.md)运行 `python3 -m examples.feedback.invention_study --html invention.html > invention.json`，在[实验报告](invention-report.chaos)中逐轮比较四种策略。

## 智能体能自己提出一个新目标吗？

运行 `./bin/chaos run --example growth`，看[离线 Bot](growth.chaos)如何组合两个函数。按[手册](../../docs/GROWTH.md)运行 `python3 -m examples.feedback.growth_study --html growth.html > growth.json`，在[交互报告](growth-report.chaos)中比较复用路径和后续反馈。

## 三个智能体能否学会合成一个新算子？

运行 `./bin/chaos run --example architecture` 体验[算子迁移](architecture.chaos)。按[手册](../../docs/ARCHITECTURE.md)运行 `python3 -m examples.feedback.architecture_study --html architecture.html > architecture.json`，用[交互报告](architecture-report.chaos)比较连续学习、清空历史和局部偏移。

## 看见一个比特，能决定下一步吗？

[bell.chaos](bell.chaos) 用四个复振幅表示两个量子比特。先对第一位做 Hadamard 变换，再做受控翻转，得到 Bell 态 `(|00⟩ + |11⟩) / √2`。程序分别计算两个测量结果，用振幅模方求概率，投影后除以概率的平方根恢复归一化。

`F.controller(measure, relay, correct)` 把数据分成两路。测量后的振幅经 `numeric_encode` 进入状态，确定性的本地 Agent `relay` 只接收并原样返回经典比特。`correct` 检查回执，若为 1 就翻转第二位。这是[测量结果驱动经典控制](https://openqasm.com/intro.html)的一个软件示例。

| 第一位结果 | 分支概率 | 纠正前第二位为 1 的概率 | 纠正后第二位为 0 的概率 |
| --- | ---: | ---: | ---: |
| 0 | 0.5 | 0 | 1 |
| 1 | 0.5 | 1 | 1 |

`correctedZero` 是两支加权后的总概率，约为 1。另一个独立对照从测量前的 Bell 态出发，将 `|11⟩` 的振幅分别乘以 `1, i, -1`。逆转制备电路后，测得 `00` 的概率为 `|1 + phase|² / 4`，依次约为 `[1, 0.5, 0]`。这是[相对相位通过干涉影响测量概率](https://quantum.cloud.ibm.com/learning/en/modules/quantum-mechanics/superposition-with-qiskit)的例子。浮点运算会产生很小的舍入误差。

### 把同一条反馈规则导出为 OpenQASM 3

运行结果中的 `openqasm` 是完整电路源码。安装了 `jq` 的环境可以直接保存为文件。

```sh
./bin/chaos run examples/feedback/bell.chaos --config :memory: | jq -er '.openqasm' > bell.qasm
./bin/chaos run examples/feedback/bell.chaos --config :memory: --input-json 0 | jq -er '.openqasm' > reversed.qasm
```

`compile_bell` 用模式匹配限定五条指令和顺序。每条指令同时生成数值函数与一行电路源码。`conditional_x` 对 0 和 1 各求值一次，把结果固定成一张真值表。两种输出共享这张表。

| 触发比特 | 对 0、1 执行翻转 | 导出条件 | 第二位为 0 的理想概率 |
| --- | --- | --- | ---: |
| 1（默认） | 否、是 | `if (c[0])` | 1 |
| 0（反向对照） | 是、否 | `if (!c[0])` | 0 |

只接受整数 0、1 或表示默认值的 `null`。改动策略后，若两个输入都触发或都不触发，编译会报错。电路使用[标准量子门](https://openqasm.com/language/standard_library.html)、[测量](https://openqasm.com/language/insts.html)和[经典条件分支](https://openqasm.com/language/classical.html)。中继 Agent 在本地验证，导出时由经典位直接传递测量结果。独立的相位诊断保留在本地。该示例不编译任意 Agent，也不连接量子设备。

可用 [OpenQASM 参考解析器](https://pypi.org/project/openqasm3/)检查语法，或用 Qiskit 导入后交给 Aer 在本地采样。Qiskit 计数字符串按 `c[1]c[0]` 排列，默认只出现 `00` 和 `01`，反向对照只出现 `10` 和 `11`。两种情况下右边的首测位都应约有一半为 1。

## 输入消失后，影响能持续几步？

[reservoir.chaos](reservoir.chaos) 借鉴了[储备池计算研究中的非线性动力学与衰减记忆](https://www.nature.com/articles/s41928-023-01069-w)。这里用二维数值递归和八个合成输入观察这两种性质。线性读出系数固定，无训练过程。

`F.frames` 逐步推进两条轨迹。实验组首个输入是 1，对照组首个输入是 0，其余时刻收到相同输入。`memory` 取两个状态分量差的绝对值中的最大值。递归矩阵每行绝对值之和为 0.75，激活函数 `x / (1 + |x|)` 的斜率不超过 1，因此从第二步起，距离至多为上一步的 0.75 倍。示例中距离从 0.5 降至约 0.00251。

可以把传给 `experiment` 的读出函数改成 `fn(v) { v[1] }` 后重跑。输出的 `readout` 会改变，但 `memory` 曲线保持不变，因为读出值没有写回递归状态。

## 能只更新读出层来预测下一步吗？

[online-readout.chaos](online-readout.chaos) 对合成振子 `x[t+1] = 1.2 x[t] - x[t-1]` 做单步预测。用当期与延迟输入组成两个特征，先用旧权重预测，再读下一个样本。在训练段用归一化最小均方算法更新权重。可替换的计算函数只接收上一帧的特征副本和当前样本，不能从这些参数直接读取未来观测。

[readout.chaos](readout.chaos) 提供按需拉取的 `frames` 和统计误差的 `score`。训练初值为 (1, 0)，共 10 步。另起初值 (0.25, -0.5) 并重置状态，保留冻结的权重，留出段共 6 步。均方误差约为 0.00000552。用当前读数直接预测下一步的误差约为 0.25499。这些数值只描述该组合成数据。调用方仍需确保自定义后端不会从闭包读取未来信息。

## 注册计算后端

[宿主示例](run_backends.py)使用 [Chaos 的计算工具](../../chaos/compute_backends.py)注册两个可替换接口。第一次运行只需要本地 SDK。在仓库根目录执行以下命令。

```sh
python3 -m examples.feedback.run_backends
```

运行结果的 `synthetic.holdout.mse` 应约为 `5.52e-6`，与上面的纯语言程序一致。要一起验证动态电路，在同一个 Python 环境中安装可选依赖并加上 `--aer`。这里列出本地验收用的版本，安装后演示可离线运行。

```sh
python3 -m pip install qiskit==2.6.3 qiskit-qasm3-import==0.6.0 qiskit-aer==0.18.4
python3 -m examples.feedback.run_backends --aer
```

### 让同一个读出层消费数字记录

[recorded-readout.chaos](recorded-readout.chaos) 逐行调用 `tool("signal.read", index)`。每行是一个样本和当时的两个特征。训练段用第 0 至 11 行，留出段用第 12 至 19 行，两段各有两个初始样本。每段只读每行一次。计算本次预测后才读取下一行，不把下一个样本提前交给特征函数。数据提供者仍需保证各行仅使用当时可见的信息。

要换数据源，在宿主里提供 `read(index, context)`，返回长度为 `width` 的列表或元组。这个回调只接收非负索引和执行上下文。工具会检查索引小于 `count` 且坐标为有限实数，再把副本作为 Chaos 列表返回。以下示例绑定已有的数字记录，每个项目只授予需要的工具。

```python
from chaos import Framework, Registry, Settings
from chaos.compute_backends import signal_tool
from examples.feedback.run_backends import recording, source

rows = (*recording(1, 0, 12), *recording(0.25, -0.5, 8))
registry = Registry()
registry.register_tool(signal_tool(lambda i, ctx: rows[i], count=len(rows), width=3))
with Framework(':memory:', registry=registry, settings=Settings(':memory:')) as app:
    app.create_project('forecast', source=source('recorded-readout.chaos'),
                       files={'readout.chaos': source('readout.chaos')},
                       capabilities=['signal.read'])
    print(app.start('forecast', 1, None, mode='source').result())
```

此处只演示合成信号和数学模型。接口不提供设备写入或控制指令。宿主负责确保回调只读，阻塞期间设置限时并调用 `context.checkpoint()` 检查取消。

### 对比理想概率与采样频率

[采样程序](sample-bell.chaos) 只传电路名和次数。宿主先运行两次 `bell.chaos`，将生成的 OpenQASM 3 交给 Qiskit 编译，并在本机 Aer 上对每条电路采样 1024 次。语言程序按回执中的 `00` 和 `01` 次数计算第二位为零的频率。下表是一次本地结果，具体计数可随模拟器版本变化。

| 电路名 | 计数 | 理想概率 | 实际采样频率 |
| --- | --- | ---: | ---: |
| `bell-1` | `00` 517 次，`01` 507 次 | 约 1 | 1 |
| `bell-0` | `10` 517 次，`11` 507 次 | 0 | 0 |

若要换成兼容后端，宿主用 `qiskit_tool(backend, circuits=approved, max_shots=2048)` 创建工具，注册到 `Registry`，并明确给项目授予 `quantum.sample`。其中 `approved` 是宿主审核过的电路名到 OpenQASM 3 源码的映射。只有本地模拟演示直接信任示例源码。生产宿主应独立维护允许的电路清单，配置身份凭据、超时和费用上限，避免把这些信息交给程序。

- 后端需实现 [Qiskit BackendV2](https://quantum.cloud.ibm.com/docs/en/api/qiskit/qiskit.providers.BackendV2) 的 `run`，支持目标电路的门和动态分支，并提供 [JobV1](https://quantum.cloud.ibm.com/docs/en/api/qiskit/qiskit.providers.JobV1) 风格作业与 [Result](https://quantum.cloud.ibm.com/docs/en/api/qiskit/qiskit.result.Result) 计数回执。适配器接受参数已绑定且只含一个经典寄存器的电路。
- `quantum.sample` 是写入型工具。每个工具实例的全部调用共享一个累计采样上限。计数器在内存中，重建实例后重新计算，不能代替供应商的账户限额。提交前扣减，提交失败、取消及异常回执都不自动重试或退回额度。
- 等待作业时响应 Chaos 取消与预算耗尽，尝试取消尚未结束的作业。供应商可能拒绝取消，已提交的工作可能继续计费。同步驱动调用需要宿主另设超时。
- 只有成功作业、后端名和作业号相符、单个实验成功、位串和计数合法且总次数相符才返回 `{backend, jobId, circuit, shots, counts}`。这些检查验证回执结构，不能证明实际硬件身份。这里仅在本机 Aer 通过了采样验证。

## 混合计算：从测量次数估计未知角度

已安装上述可选依赖后，在仓库根目录执行以下命令。

```sh
python3 -m examples.feedback.run_backends --hybrid
```

[hybrid.chaos](hybrid.chaos) 把实际模拟器回执、[神经网络训练](../learning-neural.chaos)和反馈流组合起来。单比特从零态出发，经过 [RY 旋转](https://quantum.cloud.ibm.com/docs/en/api/qiskit/qiskit.circuit.library.RYGate)后测量。角度 θ 在 0 到 π 之间时，测得 0 与 1 的概率差是 cos(θ)。程序只把观测值 `(零的次数 − 一的次数) / 总次数` 作为网络特征，预测归一化角度 θ/π。

1. 训练项目只能采样 5 个角度，依次为 π 的 1/8、7/8、3/8、5/8、4/8。每条电路采样 4096 次。第一次读到计数后便保存结果，`F.run` 重用这 5 条记录训练两轮，共执行 10 次 `N.train`。网络有两个 softsign 隐藏单元和一个线性输出。
2. 验证项目有独立的工具注册表与采样额度，只收到冻结的模型、待测电路代号和采样次数。它用另一组模拟器种子重新采样两个未见角度，并调用 `N.predict`。宿主收到预测后才关联目标值。
3. 检查 `hybrid.holdout` 中的计数、特征及预测，再核对 `hybrid.holdoutMse`。一次本地运行中，目标 0.25、0.75 得到预测 0.24495、0.73317，均方误差由初始常数预测 0.5 的 0.0625 降到约 0.0001543。

七个电路固定，训练只改变经典网络的权重和偏置。两个留出样本用于验证数据流与学习行为，无法据此推断一般精度或量子加速。这个例子全部运行在本地 CPU 模拟器上。
