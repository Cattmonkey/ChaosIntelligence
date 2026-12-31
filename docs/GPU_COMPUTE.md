# GPU 与 Mac M 系列计算

先根据计算目标选择入口。返回 Task 的操作需要 `await` 取得结果，实际设备以完成记录中的 `device` 为准。

| 目标 | 入口 | 依赖 |
| --- | --- | --- |
| 对一批数执行同一个纯函数、矩阵相乘 | `gpu_map`、`gpu_matmul` | CPU 可离线运行。GPU 路径需要 PyTorch |
| 单样本全连接学习 | [`std/neural`](FEEDBACK.md#在反馈循环中训练神经网络) | 普通同步 Chaos 函数，不需要 PyTorch |
| 批量预测、训练、特征提取或自定义反向梯度 | [`std/torch`](#用-pytorch-训练同一个模型) | CPU、MPS、CUDA 都需要 PyTorch |
| 组合卷积、注意力、层归一化和编码块 | [`std/layers`](#卷积与-transformer) | 只创建参数记录可离线完成，运行网络交给 `std/torch` |
| 决定是否采用一次训练结果 | [`std/feedback`](FEEDBACK.md#查看五轮验证结果) | 由用户编写验证函数，计算依赖随模型选择 |

`gpu_map` 的[融合 Metal 编译](GPU_METAL.md)支持[受限的局部状态与控制流](GPU_CONTROL_FLOW.md)。训练网络走 PyTorch 的自动微分路径。小批量计算可能受传输及调度开销影响，建议用实际数据对照 CPU 耗时。

## 批量函数与矩阵

```chaos example=gpu-map-cpu
fn score(x: Number) -> Number { x * x + 2 }
let task = gpu_map(score, [1, 2, 3], device="cpu");
let result = await task;
[result.values, result.device, result.dtype]
```

结果为 `[[3.0,6.0,11.0],"cpu","float32"]`。调用只创建冷 Task，`await` 或 `spawn` 后才进行后台数值计算。`values` 是普通 List，返回的记录不包含张量、设备指针或活闭包。

```chaos example=gpu-matmul-cpu
let result = await gpu_matmul(
    [[1, 2], [3, 4]], [[1, 2], [3, 4]], device="cpu"
);
result.values
```

结果为 `[[7.0,10.0],[15.0,22.0]]`。两个参数必须是矩形二维 List，左矩阵列数等于右矩阵行数；零维、非有限数、布尔值和不规则行会被拒绝。

| 内置函数 | 返回 |
|---|---|
| `gpu_map(fn, values, *, device="auto", compiler="tensor")` | 冷 Task，完成值为数值结果 Record |
| `gpu_matmul(left, right, *, device="auto")` | 冷 Task，完成值为矩阵结果 Record |
| `gpu_devices()` | 冷 Task，完成值为设备可用性 Record |

数值结果字段为 `values`、`device`、`backend`、`dtype`、`fallbackReason`。`device` 来自实际执行张量，例如 `mps:0`、`cuda:0` 或 `cpu`；`backend` 为 `torch` 或 `python`，`dtype` 固定为 `float32`。CPU 回退有明确原因，不能将请求目标当作执行证据。

设备记录包含 `backend`、`version`、`cpu`、`mps`、`cuda`、`devices`、`defaultDevice`。检测也在后台进行，编辑器补全与分析不加载 PyTorch、不探测硬件。

```chaos
let available = await gpu_devices();
let task = gpu_map(fn(x: Number) -> Number { x * 2 }, [1, 2, 3], device="mps");
let result = await task;
[available, result.device, result.values]
```

在可用 MPS 设备上，第二项应为 `"mps:0"`。设备不可用时显式 `mps` 请求报错。示例要求已安装 GPU 可选依赖。

## 设备选择与安装

`auto` 依次尝试 CUDA、MPS、CPU。没有可用 GPU 时，结果的 `fallbackReason` 说明回退原因。`gpu` 要求存在 GPU，`mps` 和 `cuda` 要求指定后端可用。显式请求失败时抛语言错误。当前 CUDA 目标固定为设备 0。运行中的后端错误不会自动重试另一设备。

`gpu_map` 与 `gpu_matmul` 的 `cpu` 路径无需 PyTorch。`std/torch` 在所有设备上都需要 PyTorch，未安装时会在任务执行时报错。只需单样本学习时可直接使用[纯 Chaos 的 std/neural](FEEDBACK.md#在反馈循环中训练神经网络)。

基础安装仍支持 Python 3.9。可选的 `gpu` 依赖需要 Python 3.10+。从源码目录运行时，请在同一个环境安装和启动。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[gpu]'
./bin/chaos -c 'await gpu_devices()'
./bin/chaos examples/gpu-compute.chaos
./bin/chaos examples/torch-neural.chaos
./bin/chaos examples/torch-layers.chaos
./bin/chaos examples/torch-controller.chaos
```

上面是 macOS／Linux 的源码流程。完整目录包、Windows 和 wheel 的安装方法见[安装与部署](INSTALLATION.md#gpu-与-mac-m-系列)。先看 `backend` 是否为 `torch`，再看 `mps` 或 `cuda` 是否可用。有 PyTorch 但没有 GPU 时仍能运行训练示例。

从 wheel 安装时在[本地包路径](INSTALLATION.md)后附加 `[gpu]`。如已指定 `CHAOS_PYTHON`，请为该解释器安装依赖。Mac 使用包含 MPS 支持的 PyTorch，CUDA 环境须安装与设备和驱动匹配的 PyTorch 发行包。见 [PyTorch 安装入口](https://pytorch.org/get-started/locally/)。

MPS 通过 Metal 执行设备运算。[MPS 后端说明](https://docs.pytorch.org/docs/2.14/notes/mps.html) CUDA 的设备工作异步入队；返回及清理需要同步。[CUDA 执行说明](https://docs.pytorch.org/docs/2.14/notes/cuda.html#asynchronous-execution)

本版已在 macOS arm64、Python 3.13、PyTorch 2.14 上验收真实 MPS 映射、矩阵乘法、全连接和卷积网络训练。Transformer 的输出、输入梯度和各组参数梯度在 CPU 与 MPS 上均与双精度 [TransformerEncoderLayer](https://docs.pytorch.org/docs/2.14/generated/torch.nn.TransformerEncoderLayer.html) 参考计算做过容差对照。CUDA 选择与清理适配路径经过测试。本机没有 CUDA 硬件，尚未完成 CUDA 硬件验收。

## 用 PyTorch 训练同一个模型

先试一次不依赖 PyTorch 的任务创建。取消前，运行时还没有加载后端或分配设备张量。

```chaos example=torch-cold
import "std/neural" as N;
import "std/torch" as T;
let model = [N.dense([[2]], [1])];
let task = T.predict(model, [3]);
let before = task_info(task).state;
cancel(task);
[before, task_info(task).state, N.predict(model, [3])]
```

结果为 `["created", "cancelled", 7]`。执行 `await` 或 `spawn` 启动新任务时才需要 PyTorch。

用 `std/neural` 描述网络，用 `std/torch` 在一批样本上更新权重。下面的两个输入分别对应目标 −1 和 1。初始参数为零，一次更新后权重为 1，偏置仍为 0。

```chaos
import "std/neural" as N;
import "std/torch" as T;
let model = [N.dense([[0]], [0])];
let step = await T.batch(model, [[-1], [1]], targets = [-1, 1], rate = 1);
[step.device, step.loss, N.predict(model, [2]), N.predict(step.model, [2])]
```

显式加上 `device = "cpu"` 时输出 `["cpu", 0.5, 0, 2.0]`。每个函数在调用时复制输入，返回冷 Task，`await` 后得到普通记录。记录都含实际 `device`、`backend = "torch"`、`dtype = "float32"` 和 `fallbackReason`。原模型保持不变。

| 调用（均可传 `device`） | 完成值中的计算结果 |
| --- | --- |
| `T.predict(model, x)` | 单样本预测 `prediction` |
| `T.gradients(model, x, target)` | `prediction`、`loss`、各层参数梯度 `layers`、输入梯度 `input` |
| `T.train(model, x, target, rate)` | 更新前的 `prediction`、`loss` 和梯度下降一步后的 `model` |
| `T.batch(model, inputs)` | 每行一个样本，`prediction` 为一维列表。传 `targets` 列表时返回梯度模式的字段，`input` 与输入矩阵同形。再传正学习率 `rate` 则返回训练模式的字段 |
| `T.features(model, inputs)` | 每行一个样本，`values` 为二维特征矩阵。允许末层有多个输出 |
| `T.backward(model, inputs, upstream)` | 批量前向结果 `values`、输入梯度 `input`、各层参数梯度 `layers`。`upstream` 为调用方提供的输出梯度矩阵 |

全连接层用 [linear](https://docs.pytorch.org/docs/stable/generated/torch.nn.functional.linear.html) 计算 `X Wᵀ + b`，激活支持 `linear`、`relu`、`softsign`、`square`。全连接层的 `square` 计算 z²，导数为 2z。建议对输入归一化并关注梯度幅值。卷积层保持前三种激活，Transformer 内部投影保持线性。`softsign` 前向使用 PyTorch 算子，反向使用 `std/neural` 的导数公式，将传入的梯度连续两次除以 `1 + abs(x)`。这样可以避免激活趋于饱和时两个近似值相减丢失精度。

`predict`、`gradients`、`train` 和 `batch` 要求每个样本输出一个数。`T.batch` 的批损失是 `mean((prediction - target)² / 2)`。[autograd.grad](https://docs.pytorch.org/docs/stable/generated/torch.autograd.grad.html) 对整个平均损失求导，因此每行的输入梯度也已除以样本数。

[双传感器示例](../examples/torch-neural.chaos)先用两个 ReLU 单元分别提取正向和反向偏差，再只训练最后一层。训练损失从 0.5 降到 0。对留出的 `[0.75, 0.25]`，`T.predict` 与 `N.predict` 都得到 0.5。这里的学习率专为这组对称样本选择。

### 多输出网络与自定义损失

假设每个样本输出 `[a, b]`，希望第二项误差的权重加倍。用 Chaos 计算每行的损失 `(a² + 2b²) / 2` 和输出梯度 `[a, 2b]`，再让 `T.backward` 把梯度传回所有层。整个过程可离线运行。

```chaos
import "std/neural" as N;
import "std/torch" as T;
let model = [N.dense([[1], [-1]], [0, 0])];
let xs = [[1], [2]];
let y = await T.features(model, xs);
let loss = sum(map(fn(v) { (v[0] ** 2 + 2 * v[1] ** 2) / 2 }, y.values));
let upstream = map(fn(v) { [v[0], 2 * v[1]] }, y.values);
let g = await T.backward(model, xs, upstream);
[loss, g.input, g.layers[0].weights]
```

结果为 `[7.5, [[3], [6]], [[5], [-10]]]`。`inputs` 和 `upstream` 都是二维列表，`upstream` 必须与 `values` 同形。反向计算把 `upstream` 视为常量，求所有对应元素乘积之和 `sum(values * upstream)` 对输入和参数的梯度。若损失取批平均，请先将 `upstream` 各项除以批大小，函数不会自动执行这一步。

每个任务接受 1 至 32 层，批大小和各层展平后的输入、输出宽度均为 1 至 256。所有模型参数、输入、目标和 `upstream` 合计最多 10000 个有限 Float32 数，特征输出最多 10000 个数。任务完成后只返回数值和记录，不保留设备张量或计算图。

## 精度、纯度与规模

这是显式 Float32 批量数值合同。输入转换、中间运算及输出使用 Float32，不改变语言普通 Int 的任意精度能力，也不等价于逐项调用原函数的普通数值语义。`gpu_map` 和 `gpu_matmul` 的便携 CPU 路径每个算术步骤按 Float32 舍入。PyTorch 在不同设备上的矩阵累加、融合及次正规数处理可能不同。验收采用适合样本量级的数值容差，例如常规样本使用 `rtol=1e-5, atol=1e-6`。需要精确整数时使用普通函数或[整数 JIT](NATIVE_FUNCTIONS.md)。

映射函数必须由当前 Evaluator 拥有，是一个简单位置参数、参数与返回为 Number／Any 的同步普通 Function，函数体可为既有纯表达式 IR1，或局部状态和控制流 IR2。支持参数、有限数常量、一元正负及 `+`、`-`、`*`；0.63 增加严格 Bool 比较／短路、let／var／赋值、if、while、字面量 for、break／continue／提前 return。分析实际 AST 及卫生绑定，不识别函数名称或提示词。Int 契约、自由变量、用户协议、调用、工具、模型、生成器和异步函数作为映射内核都会被拒绝；它们可以在外层语言函数中组合。类型与设备预算见[控制流指南](GPU_CONTROL_FLOW.md)。

函数最多 128 个节点、深度 64；单次输入和输出各最多 10000 个有限数；矩阵各维最多 256 且结果最多 10000 个数。每个求值周期最多创建 64 个计算 Task。创建时校验和复制数据，并捕获不可变数值 IR；修改原 List 或函数 AST 不会改变已创建的任务。

## 卷积与 Transformer

运行 `./bin/chaos examples/torch-layers.chaos`，让网络从三次传感器读数中学习上升和下降趋势。[完整示例](../examples/torch-layers.chaos)把一维卷积和全连接层一起训练。卷积核从 `[-0.5, 0.5]` 更新为 `[-0.625, 0.625]`，批损失从 `0.125` 降至约 `0.02393`。对未参与训练的 `[0, 0, 2]`，预测为 `0.78125`。

`import "std/layers" as L;` 提供以下构造函数。返回的层是普通记录，可与 `N.dense` 组成同一个列表，交给 `std/torch` 预测、求导或训练。含扩展层的模型需要 PyTorch，纯 Chaos 的 `N.predict` 仅适用于全连接网络。

| 构造函数 | 每个样本的布局与参数 |
| --- | --- |
| `L.conv1d(channels, kernel, weights, bias, activation="linear", *, stride=1, padding=0)` | 按通道依次放入每条序列，布局为 `[通道, 长度]`。每行权重对应一个输出通道，长度为 `channels × kernel`。 |
| `L.conv2d(channels, height, width, kernel, weights, bias, activation="linear", *, stride=1, padding=0)` | 布局为 `[通道, 高, 宽]`。卷积核为正方形，每行权重长度为 `channels × kernel²`。 |
| `L.transpose(rows, columns)` | 把每行的 `rows × columns` 矩阵转为 `columns × rows`，再按行展平。此层无可学习参数，反向传播执行逆转置。 |
| `L.norm(width, scale, bias, *, epsilon=0.00001)` | 每组连续 `width` 个值独立进行层归一化，`scale` 和 `bias` 各含 `width` 个可学习参数。 |
| `L.attention(width, *, heads=1, causal=false)` | 直接用输入作为查询、键和值，按头执行缩放点积自注意力。输出与输入同形，无可学习参数。 |
| `L.encoder(width, *, heads=1, hidden=0, causal=false, seed=1)` | 用种子初始化一个可训练的 Transformer 编码块。`hidden=0` 时前馈隐藏宽度为 `2 × width`。 |
| `L.transformer(width, qkv, project, expand, reduce, *, heads=1, causal=false)` | 手动指定编码块的四个线性 `N.dense` 层。设特征宽度为 W，前馈隐藏宽度为 H，依次为 W→3W、W→W、W→H、H→W。 |

**每行是一个展平样本。** 卷积按通道输出，`bias` 每个输出通道一个值。[二维卷积](https://docs.pytorch.org/docs/2.14/generated/torch.nn.functional.conv2d.html)的每行权重按输入通道、核行、核列排列。步长 `stride` 为 1 至 256 的整数，填充满足 `0 ≤ padding < kernel`。长度、高或宽为 D 的轴经过卷积后尺寸为 `floor((D + 2 × padding − kernel) / stride) + 1`。

注意力与编码块按 `[位置, width]` 解释每行，`width` 必须能被 `heads` 整除。例如卷积输出两个通道、每个通道三个位置，接上 `L.transpose(2, 3)` 和 `L.encoder(2)` 就能在同一计算图里把通道作为特征，按位置计算注意力并反向传播。

下面同一行中的三个位置各有两个特征。`causal=true` 让每个位置只能看到自己和之前的位置。改变最后一对数值时，输出的前四个值保持不变。

```chaos
import "std/layers" as L;
import "std/torch" as T;
let model = [L.encoder(2, causal = true, seed = 7)];
let result = await T.features(model, [[1, 0, 0, 1, 1, 1], [1, 0, 0, 1, 3, 4]]);
map(fn(row) { take(4, row) }, result.values)
```

编码块在[缩放点积注意力](https://docs.pytorch.org/docs/2.14/generated/torch.nn.functional.scaled_dot_product_attention.html)和 GELU 前馈网络之前分别做归一化，每段都有残差连接。`norm1`、`norm2` 的缩放初始为 1，偏置初始为 0。没有 dropout 或自动位置编码。每个任务累加所有注意力层的 `批大小 × heads × 位置数²`，以及所有编码块的 `批大小 × 位置数 × hidden`，两项分别最多为 1048576。初始化权重也消耗语言执行步数，先用较小的 `width` 和 `hidden` 试运行。

`T.backward` 的 `layers` 与模型逐层对应。卷积层返回 `weights` 和 `bias`，归一化层返回 `scale` 和 `bias`，无参数的 `L.attention` 和 `L.transpose` 返回 `{}`。编码块的参数按名称分组，例如 `g.layers[0].qkv.weights`。训练返回的 `model` 保留层的配置，可作为下一轮[反馈状态](FEEDBACK.md#在反馈循环中训练神经网络)。

### 让反馈程序决定是否采用新参数

运行 `./bin/chaos examples/torch-controller.chaos`。[这个程序](../examples/torch-controller.chaos)把卷积、转置、因果编码块和全连接读出放在同一个模型中。每轮先用两条模拟读数训练，再用另两条验证读数比较均方误差。误差下降时才保留候选模型，否则保留原模型、将学习率减半。最后用一条未参与更新或选择的读数做预测。

在一次 Mac M 系列运行中，第 1、4 轮被采用，验证均方误差从 1 降至约 0.04186。第 5 轮退步，保留第 4 轮权重。见[复现实验和逐轮误差表](FEEDBACK.md#查看五轮验证结果)，可用 `F.frames` 记录自己的试验。

### 只检查参数和任务创建

初始化和任务创建可离线检查。相同结构和种子生成相同的初始参数。运行以下代码只创建任务，随后取消，无需安装 PyTorch。

```chaos example=layers-cold
import "std/layers" as L;
import "std/torch" as T;
let layer = L.encoder(2, causal = true, seed = 7);
let task = T.features([layer], [[1, 0, 0, 1]]);
cancel(task);
[layer.kind, length(layer.qkv.weights), task_info(task).state]
```

## 智能体函数与取消

```chaos example=gpu-async-wrapper
async fn calculate(values: List) -> Record {
    await gpu_map(fn(x: Number) -> Number { x * 2 + 1 }, values, device="cpu")
}
let result = await calculate([1, 2, 3]);
result.values
```

结果为 `[3.0,5.0,7.0]`。`calculate` 是普通语言函数，可直接绑定为函数工具：

```chaos
let tool = agent_tool("calculate", calculate, input_type="List", output_type="Record");
let bound = agent_bind(worker, [tool]);
await bound([1, 2, 3])
```

这里 `worker` 必须是已定义且配置提供方的 Agent；模型连接继续由系统设置管理。数值后端不接收 Agent、Env、Function、能力句柄或模型凭据。

GPU Task 使用已有有界效果线程池，等待数值计算时其他逻辑任务继续调度。直接 await 新建冷计算 Task 时等待者拥有该操作，取消等待者会取消操作；已经 spawn 的借用任务保持原有所有权。TaskGroup、录制范围和系统取消共同沿原运行时处理。

取消在加载后端、取得设备锁、传输、数值步骤及交付结果边界检查。已经提交到设备的内核不能被强制抢占；运行时等待设备同步清理后丢弃取消结果，再终结该工作。PyTorch 导入和同步期间也不能保证即时中断。不会为每个任务清空全局设备缓存或更改全局 GC／Torch 设置。[MPS 同步说明](https://docs.pytorch.org/docs/2.14/generated/torch.mps.synchronize.html)

更广的编译与异构目标见[演进设计](COMPILER_RUNTIME_DESIGN.md)；接口和自编程边界见[智能体语言设计](AGENT_LANGUAGE.md)。
