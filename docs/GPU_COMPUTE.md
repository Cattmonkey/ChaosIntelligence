# GPU 与 Mac M 系列计算

0.61 将批量数值计算接入语言内置函数和原有 Task 调度器。可选 PyTorch 后端使用 Apple Silicon 的 MPS／Metal GPU，或可用的 CUDA 设备；结果报告真实设备。普通函数可作为批量计算输入，普通异步函数可进一步成为 AgentTool 或 Team 角色。源码、Program、SDK、HTTP、CLI 与 IDE 使用相同接口。

`gpu_map` 可选择[融合 Metal 编译](GPU_METAL.md)，支持[受限的局部状态与控制流](GPU_CONTROL_FLOW.md)。`std/torch` 使用 PyTorch 算子执行全连接网络的前向计算和自动微分。求导范围限于这些网络。小批量计算可能受传输及调度开销影响，建议用实际数据对照 CPU 耗时。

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
python3 -m pip install -e '.[gpu]'
./bin/chaos examples/gpu-compute.chaos
./bin/chaos examples/torch-neural.chaos
```

从 wheel 安装时在[本地包路径](INSTALLATION.md)后附加 `[gpu]`。如已指定 `CHAOS_PYTHON`，请为该解释器安装依赖。Mac 使用包含 MPS 支持的 PyTorch，CUDA 环境须安装与设备和驱动匹配的 PyTorch 发行包。见 [PyTorch 安装入口](https://pytorch.org/get-started/locally/)。

MPS 通过 Metal 执行设备运算。[MPS 后端说明](https://docs.pytorch.org/docs/2.14/notes/mps.html) CUDA 的设备工作异步入队；返回及清理需要同步。[CUDA 执行说明](https://docs.pytorch.org/docs/2.14/notes/cuda.html#asynchronous-execution)

本版已在 macOS arm64、Python 3.13、PyTorch 2.14 上验收真实 MPS 映射、矩阵乘法、全连接网络前向计算、梯度与训练，并确认返回 `mps:0`。CUDA 选择与清理适配路径经过测试。本机没有 CUDA 硬件，尚未完成 CUDA 硬件验收。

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
| `T.gradients(model, x, target)` | `prediction`、`loss`、每层权重与偏置的梯度 `layers`、输入梯度 `input` |
| `T.train(model, x, target, rate)` | 更新前的 `prediction`、`loss` 和梯度下降一步后的 `model` |
| `T.batch(model, inputs)` | 每行一个样本，`prediction` 为一维列表。传 `targets` 列表时返回梯度模式的字段，`input` 与输入矩阵同形。再传正学习率 `rate` 则返回训练模式的字段 |
| `T.features(model, inputs)` | 每行一个样本，`values` 为二维特征矩阵。允许末层有多个输出 |
| `T.backward(model, inputs, upstream)` | 批量前向结果 `values`、输入梯度 `input`、各层参数梯度 `layers`。`upstream` 为调用方提供的输出梯度矩阵 |

每层用 [linear](https://docs.pytorch.org/docs/stable/generated/torch.nn.functional.linear.html) 计算 `X Wᵀ + b`，激活支持 `linear`、`relu`、`softsign`。`softsign` 前向使用 PyTorch 算子，反向使用 `std/neural` 的导数公式，将传入的梯度连续两次除以 `1 + abs(x)`。这样可以避免激活趋于饱和时两个近似值相减丢失精度。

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

每个任务接受 1 至 32 层，批大小和各层输入、输出宽度均为 1 至 256。权重、偏置、输入、目标和 `upstream` 合计最多 10000 个有限 Float32 数，特征输出最多 10000 个数。任务完成后只返回数值和记录，不保留设备张量或计算图。

## 精度、纯度与规模

这是显式 Float32 批量数值合同。输入转换、中间运算及输出使用 Float32，不改变语言普通 Int 的任意精度能力，也不等价于逐项调用原函数的普通数值语义。`gpu_map` 和 `gpu_matmul` 的便携 CPU 路径每个算术步骤按 Float32 舍入。PyTorch 在不同设备上的矩阵累加、融合及次正规数处理可能不同。验收采用适合样本量级的数值容差，例如常规样本使用 `rtol=1e-5, atol=1e-6`。需要精确整数时使用普通函数或[整数 JIT](NATIVE_FUNCTIONS.md)。

映射函数必须由当前 Evaluator 拥有，是一个简单位置参数、参数与返回为 Number／Any 的同步普通 Function，函数体可为既有纯表达式 IR1，或局部状态和控制流 IR2。支持参数、有限数常量、一元正负及 `+`、`-`、`*`；0.63 增加严格 Bool 比较／短路、let／var／赋值、if、while、字面量 for、break／continue／提前 return。分析实际 AST 及卫生绑定，不识别函数名称或提示词。Int 契约、自由变量、用户协议、调用、工具、模型、生成器和异步函数作为映射内核都会被拒绝；它们可以在外层语言函数中组合。类型与设备预算见[控制流指南](GPU_CONTROL_FLOW.md)。

函数最多 128 个节点、深度 64；单次输入和输出各最多 10000 个有限数；矩阵各维最多 256 且结果最多 10000 个数。每个求值周期最多创建 64 个计算 Task。创建时校验和复制数据，并捕获不可变数值 IR；修改原 List 或函数 AST 不会改变已创建的任务。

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
