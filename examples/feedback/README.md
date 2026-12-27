# 三个可复算的反馈程序

从源码仓库根目录运行，只需本地 Chaos 环境。三个程序都使用经典 CPU 上的软件计算，运行时无需模型密钥、网络或外部设备。

```sh
./bin/chaos run examples/feedback/bell.chaos
./bin/chaos run examples/feedback/reservoir.chaos
./bin/chaos run examples/feedback/online-readout.chaos
```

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
