# Chaos Intelligence

<p align="right"><strong>简体中文</strong> · <a href="README.en.md">English</a></p>

<p align="center">
  <a href="#start"><strong>快速开始</strong></a> ·
  <a href="#film"><strong>看 60 秒短片</strong></a> ·
  <a href="https://chaosl.starsatai.com/">交互演示</a> ·
  <a href="docs/README.md">文档中心</a> ·
  <a href="https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip">下载目录包</a> ·
  <a href="#支持项目">支持项目</a>
</p>

**Chaos 是一门智能体原生的函数式编程语言。** 在同一份 `.chaos` 程序里，你可以把智能体传给函数，也能把函数交给智能体当工具。

例如，让模型解释一份订单为什么超支。**金额由代码算到分，解释交给模型。** 如果模型跳过了计算，程序能从调用记录中发现并拒收答案。[看预算程序](examples/learning-models/function-tools.chaos) · [智能体函数](docs/AGENT_VALUES.md) · [工具绑定](docs/FUNCTION_TOOLS.md)

<a id="film"></a>

## 《差一》 · 程序改了自己的函数，谁来验收？

[![《差一》实录，编辑 Chaos 代码，运行测试，检查调用记录，改动参数后重新运行](showcase/preview.gif)](https://chaosl.starsatai.com/#film)

[▶ 看 60 秒实录](https://chaosl.starsatai.com/#film) · [跟着运行片中程序](examples/showcase/one-off/README.md) · [下载 1080p](https://chaosl.starsatai.com/film.mp4) · [中文字幕](showcase/film.zh.vtt) · [幕后与往期](showcase/README.md)

输入 `14`，第一版候选算出 `42`，测试要求 `43`。本地智能体把三组观测交给神经网络。程序先用学到的权重，再加上学到的偏置。**同样三项测试，从全错到全对。** 打开 IDE 的运行网络，可以追踪这次调用。

把 [main.chaos](examples/showcase/one-off/main.chaos) 最后一行的 `await report(20)` 改成 `await report(30)`，保存并重新运行。候选的输出从 `61` 变为 `91`，磁盘上的原函数仍返回输入本身。实验可离线运行，无需大模型密钥。

## 四行代码，把智能体和函数接起来

批改一道题，6 × 7 等于几？本地智能体 `review` 检查有没有提交答案，普通函数 `accept` 核对数值。`compose` 把两步合成一个可以反复调用的 `check`。

```chaos
agent review { provider: "local", mode: "review", tools: [] }
fn accept(r) { r.review.nonEmpty && r.result == 6 * 7 }
let check = compose(accept, review);
map(check, ["", 41, 42])
```

返回 **`[false, false, true]`**。空白、错答、正确答案分别得到一次判定。[下载示例](https://chaosl.starsatai.com/#compose)，在解压后的[目录包](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip)里执行 `./chaos run check.chaos`。Windows 用 `.\chaos.cmd run check.chaos`。需要 Python 3.9+，这个例子无需联网或模型密钥。

## 能用它做什么？

| 想做的事 | 可以从这里开始 |
| --- | --- |
| 同时评审一个方案 | 用 `async` 和 `gather` 从用户体验、工程实现和维护成本三个角度[并发分析](examples/learning-models/parallel.chaos)，再把结果交给[复核角色](examples/learning-models/pipeline.chaos)。 |
| 让 Bot 持续跟进目标 | [计划、执行、验收](examples/learning-models/goal-bot.chaos)组成有轮次上限的循环。[保存工作状态](examples/durable-bot/main.chaos)，在接收点[追加指导并查看执行事件](docs/REALTIME.md)。 |
| 把判断变成可复用的代码 | 从观测[生成候选函数并运行测试](docs/FEEDBACK.md)，决定是否采用[新版本](docs/SELF_PROGRAMMING.md)。Bot 还能[提出学习目标](docs/GROWTH.md)，追踪新函数以后用上了几次。 |
| 检查多台设备 | 为[电脑](docs/COMPUTERS.md)、[手机](docs/MOBILE_COMPUTERS.md)或[机器人](docs/ROBOT_DEVICES.md)配置权限，用程序核对每次操作的结果。 |
| 让团队看见结果 | 同一份源码可在[命令行](docs/COMMAND_LINE.md)、[网页 IDE](docs/IDE.md)或[项目 SDK](docs/SDK.md) 中运行，返回[交互报告](docs/GENERATIVE_UI.md)，从节点追到实际调用。 |
| 做可复现实验 | 用[量子仿真](https://chaosl.starsatai.com/#quantum)估计角度，用[仿生记忆](https://chaosl.starsatai.com/#bio)观察信号衰减。两项均为软件模拟。还可用 [PyTorch 与 GPU](docs/GPU_COMPUTE.md) 训练神经网络，查看 [Apple GPU 实测](https://chaosl.starsatai.com/#lab)。 |

[语言设计与支持范围](docs/LANGUAGE_CONTRACT.md) · [配置自己的模型](docs/MODEL_CONFIGURATION.md) · [函数组合](docs/FUNCTION_COMPOSITION.md)

**[想先在浏览器里看测试记录？](https://chaosl.starsatai.com/#experiment)** 这是 [quickstart 基础版](examples/learning-core/main.chaos)的离线报告。短片中的[扩展示例](examples/showcase/one-off/README.md)还可以复测第一轮、调用通过验收的候选，并在 IDE 中追踪运行网络。

**另一个例子 · 15 秒 IDE 实录。** 运行[项目进展程序](examples/showcase/live-report.chaos)，查看四个小组的演示数据，点击表头排序，再打开真实运行网络检查节点。

[![真实 IDE 录屏，从编写函数到报告、图表与运行关系](showcase/ide.gif)](https://chaosl.starsatai.com/#report)

[打开可交互报告](https://chaosl.starsatai.com/#report) · [跟着录屏操作](examples/showcase/README.md) · [量子仿真、仿生记忆与神经网络实验](https://chaosl.starsatai.com/#compute)

<a id="start"></a>

## 怎么开始第一次实验？

下载 [Chaos-Project.zip](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip)，解压后在 `main.chaos` 所在目录打开终端。需要 Python 3.9+。实验可以离线运行，无需配置模型。

```sh
./chaos quickstart --open
```

Windows PowerShell 用 `.\chaos.cmd quickstart --open`。在源码仓库运行 `./bin/chaos quickstart --open`。打开的报告包含**测试结果、改写记录、原始观测**。源码在 `chaos-lab/main.chaos`，可修改后执行 `./chaos run chaos-lab/main.chaos`。已有同名目录时指定一个新名称，如 `./chaos quickstart lab-2 --open`。

### 只想运行一行？

| 入口 | macOS / Linux | Windows PowerShell |
| --- | --- | --- |
| [目录包](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip) | `./chaos -c '40 + 2'` | `.\chaos.cmd -c '40 + 2'` |
| [源码](https://github.com/Cattmonkey/ChaosIntelligence/archive/refs/heads/main.zip) | `./bin/chaos -c '40 + 2'` | `.\bin\chaos.cmd -c '40 + 2'` |
| 已安装命令行 | `chaos -c '40 + 2'` | `chaos -c '40 + 2'` |

### 把一段程序变成一份报告

在解压后的目录包里执行这三条命令。源码目录将 `./chaos` 换成 `./bin/chaos`，已安装 CLI 则用 `chaos`。

```sh
./chaos examples
./chaos examples show report
./chaos run --example report --html report.html
```

双击新生成的 `report.html`，就能查看四个小组的进度图，点击表头排序。[程序](examples/showcase/live-report.chaos)从演示数据算出已完成 **102** 项、进行中 **15** 项。离线文件保留图表和表格交互，实时网络需在 IDE 中运行查看。

想看程序学习？试试 `./chaos run --example neural`。六次观测后，[两层网络](examples/learning-neural.chaos)对一组新输入的预测从 `0.10` 变为约 `0.55`，目标是 `0.50`。这个实验只用 Chaos 标准库。

## 能让一个程序同时检查两台机器吗？

用 [`std/fleet`](docs/STDLIB.md#多台电脑并发与验收) 把任务分给已注册的电脑。一台打开测试网页，另一台运行预设的终端检查。两台分别交回证据，由函数核对页面标题、地址、退出码和输出。

```sh
./bin/chaos run examples/noca-fleet.chaos
```

源码版 0.158.0 起，不传输入只返回 `"Task"`，可以离线试用。按[配置步骤](docs/COMPUTERS.md#从一个终端调度多台虚拟机)连接独立的 NVIDIA NOCA Lite 测试机后，再执行[双机检查](examples/noca-fleet.chaos)，或让[视觉智能体翻页查找样本号](examples/noca-reader.chaos)。默认只读，动作需宿主开放及项目授权。

<details>
<summary>更多操作演示、录屏来源和适用范围</summary>

[40 秒详细演示](https://raw.githubusercontent.com/Cattmonkey/ChaosIntelligence/main/docs/assets/showcase/overview.mp4) · [代码格式化](docs/assets/showcase/ide-workflow.gif) · [运行面板](docs/assets/showcase/live-dashboard.gif) · [IDE 使用指南](docs/IDE.md)

《谁来验证？》中的人物是角色示意。[函数改写](examples/learning-core/main.chaos)与[报告生成](examples/showcase/live-report.chaos)是两个独立程序。15 秒实录录自 v0.158.0，使用演示数据和真实运行事件。早期 40 秒演示来自 v0.154.3。量子与仿生实验采用软件模拟，神经网络回放使用 Apple GPU 实测结果。

</details>

## 三个小例子，看懂这门语言

### 1. 普通计算，先从 42 开始

```chaos
fn twice(f: Function, x) { f(f(x)) }
fn add_one(x: Int) -> Int { x + 1 }

twice(add_one, 40)
```

结果是 `42`。函数可以作为参数，最后一个表达式就是程序结果。保存为 `hello.chaos`，在源码目录执行 `./bin/chaos run hello.chaos`，项目包中执行 `./chaos run hello.chaos`。**纯计算无需网络与模型密钥。** [函数组合 →](docs/FUNCTION_COMPOSITION.md)

### 2. 调用智能体，就像调用函数

```chaos
agent teacher {
  provider: "model",
  role: "planner",
  prompt: "用一个短例子解释输入中的编程概念。",
  tools: [],
  maxSteps: 3
}

teacher("闭包是什么？")
```

在项目包的 `/control` 页面或 `./chaos configure --models` 中保存自己的模型配置，角色继承相应设置，密钥留在源码之外。声明不会请求模型，最后一行调用才执行；本例不授予工具权限，真实调用可能产生供应商费用。[配置模型 →](docs/MODEL_CONFIGURATION.md)

从这里继续组合：[规划 → 写作 → 复核](examples/learning-models/pipeline.chaos) · [并发分析](examples/learning-models/parallel.chaos) · [函数计算，模型解释](examples/learning-models/function-tools.chaos) · [目标 Bot](examples/learning-models/goal-bot.chaos)。完整步骤见[五个大模型示例教程](docs/MODEL_EXAMPLES.md)。

### 3. 程序可以返回一个实时页面

```chaos
ui_artifact("page", "系统实时网络",
  ui_node("RuntimeGraph", [
    "真实运行状态", "radial", "project", "auto"
  ])
)
```

在 IDE 保存为入口并运行，在“页面 / 报告”中查看项目网络。它可以从函数返回、由智能体生成，也可以嵌入更大的报告；实时数据由在线宿主提供，离线导出明确显示未连接。

[完整网络源码](examples/live-network.chaos) · [表格报告](examples/ui-report.chaos) · [自动翻页演示](examples/ui-slides.chaos)

## 三步开始，在自己的目录里用

需要 **Python 3.9+**；日常编程使用语言自己的命令。macOS／Linux 使用 `./chaos`，Windows PowerShell 使用 `.\chaos.cmd`。

1. 下载 [**Chaos-Project.zip**](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip)，解压到新目录并打开终端。
2. 执行 `./chaos run`，运行自带程序，确认得到 `42`。
3. 执行以下命令，配置环境并打开当前目录的 IDE：

   ```sh
   ./chaos setup --yes
   ./chaos
   ```

`setup` 检测环境、安装项目内依赖并运行自检；按终端打印的实际地址进入网页。包不包含 Python，首次完整配置需要可访问的 Python 包来源。[快速开始 →](docs/GETTING_STARTED.md)

### 喜欢终端？可以全程不用网页

```sh
./chaos -c '40 + 2'
./chaos run main.chaos
./chaos repl --empty
./chaos ask '给我一个函数组合的短例子' --topic getting-started --stream
```

`ask` 需要配置模型，流式回答且不修改文件；IDE 助手或 `assist` 可生成代码修改提案。[命令行教程 →](docs/COMMAND_LINE.md)

<details>
<summary>已有工程、源码开发与兼容入口</summary>

从使用包运行 `./chaos install "/absolute/path/my-project"` 可安装到已有工程，冲突时保留原内容。只需语言核心可用 `setup --yes --profile core`。GitHub 自动生成的 “Source code” 归档用于源码开发，不是上述使用包。

已安装 CLI 使用 `chaos`；源码仓库使用 `./bin/chaos`，执行 `export PATH="$PWD/bin:$PATH"` 后，当前终端也可使用 `chaos`。需要显式选解释器时，目录包支持 `python3 chaos.py`，源码支持 `python3 -m chaos`。[安装与兼容入口](docs/INSTALLATION.md) · [源码开发与测试](docs/DEVELOPER.md)

</details>

## 从小程序到更复杂的系统

**程序能改进自己的语法吗？** 运行 `./bin/chaos run examples/learning-language/main.chaos`。第一次尝试重复读取输入，测试把它淘汰。第二次生成的宏只读一次，把 14 变成 42。原程序仍返回 14，方便对照和审阅。[打开示例](examples/learning-language/main.chaos) · [了解验证与采用](docs/FEEDBACK.md)

| 能力 | 组合方向 | 参考 |
| --- | --- | --- |
| 语言核心 | 函数、闭包、模块、模式、宏、生成器与异步任务 | [语言参考](docs/LANGUAGE.md) · [标准库](docs/STDLIB.md) |
| 自举编译 | `./bin/chaos bootstrap` 用 Chaos 重建一阶核心编译器和解释器，检查三次生成的源码是否逐字节一致 | [自举指南](docs/SELF_PROGRAMMING.md) · [编译器源码](chaos/stdlib/bootstrap.chaos) |
| 从学习到代码 | `./bin/chaos examples/learning-core/main.chaos` 将观测转成函数，两轮候选经固定测试筛选，原函数保持可用 | [完整程序](examples/learning-core/main.chaos) · [逐步解释](docs/FEEDBACK.md#把观测变成函数) |
| 计算核心 | `./bin/chaos examples/bootstrap.chaos` 在纸带上完成二进制进位，核对停机状态与输出 | [Lean 机械化证明](proofs/README.md) · [两计数器机](examples/feedback-machine.chaos) |
| 神经网络 | 用纯 Chaos 逐样本训练全连接网络。安装 PyTorch 后，可将卷积、注意力与 Transformer 编码块组合成模型，批量训练并保存新权重 | [反馈学习](examples/learning-neural.chaos) · [批量训练](examples/torch-neural.chaos) · [学习传感器趋势](examples/torch-layers.chaos) · [按验证结果更新模型](examples/torch-controller.chaos) · [算子与安装](docs/GPU_COMPUTE.md) |
| 仿生控制与学习 | 运行 `./bin/chaos run --example circuit`，看局部控制怎样限制动作、网络怎样按实际动作学习、下一轮怎样使用校准结果 | [控制器源码](examples/circuit.chaos) · [设计与复现实验](docs/CIRCUITS.md) · [研究依据](docs/MOTOR_CONTROL_RESEARCH.md) |
| 持续学习 | 用 `./bin/chaos run --example retention` 比较复习与学新任务的代价。用 `--example consolidate` 检验新模型是否值得采用 | [研究与复现](docs/CONTINUAL_LEARNING.md) · [策略复核](examples/feedback/consolidate.chaos) · [按目标选择策略](examples/feedback/specialize.chaos) |
| 动作推演 | 小车转向失准后，还该继续走吗？运行 `./bin/chaos run --example world`，从动作回执学习、预测并决定是否继续 | [世界模型手册](docs/WORLD_MODELS.md) · [交互实验](examples/feedback/README.md#预测失准后要不要继续执行) |
| 适应与迁移 | 运行 `./bin/chaos run --example adapt` 判断小车是变慢还是倒退。用 `--example transfer` 看一个智能体如何拒绝会让自己退步的共享权重 | [实验手册](docs/ADAPTATION.md) · [迁移源码](examples/feedback/transfer.chaos) |
| 能把经验变成下次可调用的函数吗？ | 用 `./bin/chaos run --example library --db ./sensors.sqlite3` 学习两个函数。第二次运行加 `--input-json -3`，查看生成的源码和结果 8 | [函数归纳](docs/INDUCTION.md) · [示例](examples/feedback/library.chaos) |
| 如果多个程序都能解释已知数据，该测哪里？ | `./bin/chaos run --example discover` 自动选择下一次输入。用 `--example abstract` 提取三个设备共享的校准函数，回放验证全部 15 条样例 | [主动观测与复用](docs/DISCOVERY.md) · [实验源码](examples/feedback/abstract.chaos) |
| 能只给读数，让程序自己写函数吗？ | `./bin/chaos run --example synthesize` 从三组样例合成函数，组合已有程序，用未见读数验收 | [程序合成手册](docs/SYNTHESIS.md) · [示例](examples/feedback/synthesize.chaos) |
| 旧经验失效了，下一次还用吗？ | `./bin/chaos run --example strategy` 看一次误判如何改变下一轮搜索，再用独立样例检查结果 | [逐轮操作与对照实验](docs/STRATEGY.md) · [示例](examples/feedback/strategy.chaos) |
| 智能体能自己学会何时需要补测吗？ | `./bin/chaos run --example cognition` 让 Bot 从不同设备的经验学出分支，试试换一批设备后会怎样 | [元学习与认知结构进化](docs/COGNITION.md) · [示例](examples/feedback/cognition.chaos) |
| 学会新任务，旧能力还在吗？ | `./bin/chaos run --example plasticity` 让 Bot 从两路传感器中学出第三种读数。加 `--input-json '"compose"'` 试试零训练预算 | [神经模块生长与重组](docs/PLASTICITY.md) · [示例](examples/feedback/plasticity.chaos) |
| 三个模块满了，第四项任务放哪儿？ | `./bin/chaos run --example compact` 让 Bot 用两路信号重新算出三项读数。加 `--input-json '"reject"'` 看它如何否决一次误合并 | [模块重构与独立复验](docs/CONSOLIDATION.md) · [示例](examples/feedback/consolidate_modules.chaos) |
| 下一课，Bot 能自己选吗？ | `./bin/chaos run --example curriculum` 读取传感器并选择学习目标。加 `--input-json '"all"'` 看一次看似简单的任务为什么没有通过 | [自主课程与能力评估](docs/CURRICULUM.md) · [示例](examples/feedback/curriculum.chaos) |
| 加减法能帮 Bot 学会乘法吗？ | `./bin/chaos run --example structure` 让 Bot 用旧读数选择新网络。加 `--input-json '"reject"'` 看错误验收如何阻止接入 | [结构搜索与迁移](docs/STRUCTURE.md) · [示例](examples/feedback/structure.chaos) |
| 没有学过的函数，Bot 先测什么？ | `./bin/chaos run --example invent` 让它在三只开关里找出互相影响的两只，训练并复测新函数 | [自主探测](docs/INVENTION.md) · [示例](examples/feedback/invent.chaos) |
| 智能体能自己提出新目标吗？ | `./bin/chaos run --example growth` 先学两个传感器函数，再用无标签输入提出第三个函数。独立验收后可直接调用，后续任务记下每个函数的贡献 | [开放式能力进化](docs/GROWTH.md) · [示例](examples/feedback/growth.chaos) |
| 为什么三个智能体后来只调用一个？ | `./bin/chaos run --example architecture` 让学过的算子换一组输入继续工作。连续成功的协作可以变成新算子，后续任务还能复用它 | [认知架构实验](docs/ARCHITECTURE.md) · [示例](examples/feedback/architecture.chaos) |
| 混合计算 | 从 Aer 的测量计数学习未知角度，或用合成数字信号研究储备池记忆 | [量子与神经网络](examples/feedback/hybrid.chaos) · [后端与运行方法](examples/feedback/README.md) |
| 长期目标 | Bot 组合计划、执行与验收；Session／Process 持久化工作状态 | [原生 Bot](docs/NATIVE_BOTS.md) · [持久示例](examples/durable-bot/main.chaos) |
| 交互与引导 | 订阅公开事件、在接收点追加指导、显式停止 | [实时交互](docs/REALTIME.md) |
| 工具与设备 | 函数工具、电脑、手机与机器人能力 | [函数工具](docs/FUNCTION_TOOLS.md) · [电脑](docs/COMPUTERS.md) · [手机](docs/MOBILE_COMPUTERS.md) · [HID](docs/ROBOT_DEVICES.md) |
| GPU 计算 | 支持范围内的函数使用 CPU／CUDA／Apple M 系列 MPS，MPS 可选融合 Metal 内核 | [GPU](docs/GPU_COMPUTE.md) · [Metal](docs/GPU_METAL.md) · [控制流范围](docs/GPU_CONTROL_FLOW.md) |
| 工程嵌入 | SDK 与 HTTP 接口共享语言及服务事件 | [Python SDK](docs/SDK.md) · [HTTP API](docs/HTTP_API.md) |

工具、设备与 GPU 需要相应依赖、硬件和授权。当前实机验收以 macOS、Python 3.9／3.13 为基础；Windows／Linux 的入口适配不代表所有功能均已完成实机验收。抽象计算核心的图灵完备论证与工程范围见[语言契约](docs/LANGUAGE_CONTRACT.md)。

## 如何只更新运行环境？

从 v0.159.0 起，目录包用户可在停止本项目的程序与 IDE 后执行下列命令。只有第二条会安装新版。

```sh
./chaos update --check
./chaos update
```

更新从 GitHub 稳定发行版获取完整包，校验摘要与版本并运行自检。`./chaos rollback` 可切回上一环境。旧版首次升级请按下方步骤替换，保留旧启动器的项目按提示使用 `./chaos replace --latest`。[查看更新说明](docs/UPDATES.md)

<details>
<summary>完整包替换、校验与回退</summary>

取得新版完整 project ZIP 或 portable ZIP，停止本项目的 IDE 与程序，在原工程执行：

```sh
./chaos replace "/absolute/path/Chaos-Project-New.zip"
./chaos status
```

更新先校验与试运行，再切换环境，保留项目源码、配置与数据；`./chaos rollback` 可恢复上一环境及配套依赖。若 `dependenciesReady` 为 `false`，按提示运行 `./chaos setup --yes`。不要把新版 ZIP 直接覆盖解压到旧工程。[更新与回退 →](docs/UPDATES.md)

</details>

## 更多影片

[《第十一次》](https://github.com/Cattmonkey/ChaosIntelligence/blob/6beda87b7a3bff9489c5ceeb03dccd0a98eadea9/showcase/film.mp4) · [回放协作实验](https://chaosl.starsatai.com/#architecture) · [《谁能接手？》](https://github.com/Cattmonkey/ChaosIntelligence/blob/afedcfb35ad4679b53a327db445c5489d37181ad/showcase/film.mp4) · [《谁来验证？》](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.159.0/Chaos-Intelligence-Verify.mp4) · [《第五次更新》](https://raw.githubusercontent.com/Cattmonkey/ChaosIntelligence/v0.158.0/showcase/film.mp4) · [复现实验](docs/FEEDBACK.md#查看五轮验证结果)

<a id="research-film"></a>

### 3 分 34 秒，《曲线之外》

<img src="docs/assets/research-film/poster.jpg" alt="曲线之外：五位科学家与三位工程师，都是虚构智能体" width="100%">

**一个研究团队，就是一段可调用的程序。**

5 位科学家、3 位工程师，都是智能体。一张漂亮的拟合图，引出独立验证、初值敏感性与一次新的神经兴奋实验：提出假设，调用函数，用证据修正下一步。

https://github.com/user-attachments/assets/b3def22d-53de-4867-9644-0367949d7a06

[下载 1080p 影片](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.154.4/Chaos-Intelligence-Beyond-the-Curves-1080p.mp4) · [复现片中的研究](examples/research-lab/README.md) · [角色、数据与制作说明](docs/assets/research-film/README.md)

人物为虚构智能体的剧情演绎；科学图来自实际数值实验。Chaos 执行积分与误差，NumPy／SciPy 完成回归与独立参考。[实验与调用验收](docs/assets/research-film/README.md)。

<details>
<summary>观看已有的 2 分 35 秒产品介绍</summary>

**让智能，成为语言。** 从能调用的智能体，到围绕目标工作的 Bot，再到可交互的报告与运行网络。

https://github.com/user-attachments/assets/2aa53c85-8d36-4e21-8322-2bdc9188f17a

[下载 1080p 原片](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.154.4/Chaos-Intelligence-Brand-Film-1080p.mp4) · [中文字幕](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.154.4/captions.zh-CN.srt) · [宣传封面与素材说明](docs/assets/brand-film/README.md)

中文配音、原创配乐与真实界面。角色协作和设备连接使用标注的能力示意；报告数字为演示输入，设备与 GPU 按配置、授权和支持范围启用。

</details>

## 按你的目标继续学习

| 我想…… | 从这里开始 |
| --- | --- |
| 运行第一个程序 | [快速开始](docs/GETTING_STARTED.md) · [用户指南](docs/USER_GUIDE.md) · [IDE](docs/IDE.md) |
| 使用真实模型 | [模型配置](docs/MODEL_CONFIGURATION.md) · [五个大模型示例](docs/MODEL_EXAMPLES.md) |
| 学习语言与智能体 | [语言参考](docs/LANGUAGE.md) · [智能体函数](docs/AGENT_LANGUAGE.md) · [语言契约](docs/LANGUAGE_CONTRACT.md) |
| 生成报告与可视化 | [生成式 UI](docs/GENERATIVE_UI.md) · [实时网络](docs/LIVE_NETWORK_UI.md) |
| 让系统基于经验改进 | [Harness 持续改进](docs/HARNESS_EVOLUTION.md) · [源码与状态演进](docs/PROCESS_EVOLUTION.md) |
| 扩展、嵌入与发布 | [开发者指南](docs/DEVELOPER.md) · [SDK](docs/SDK.md) · [发布指南](docs/RELEASING.md) |
| 排查问题 | [环境配置](docs/DEPLOYMENT.md) · [故障排查](docs/TROUBLESHOOTING.md) |

更多专题见[文档中心](docs/README.md)。欢迎通过 [Issues](https://github.com/Cattmonkey/ChaosIntelligence/issues)反馈问题、提出用例与参与改进；给项目一个 Star，帮助更多开发者发现它。

## 许可：源码可见，禁止用于 AI／大模型训练

原创源码、文档与示例采用 **Chaos No-AI-Training License 1.0**，允许学习、运行、修改、分发和商业使用；未经另行书面许可，不得用于模型训练或训练数据集。正常推理、AI 编程辅助及处理用户自己的数据不因此被禁止。

完整约束以 [LICENSE](LICENSE) 为准；第三方组件保留各自许可，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。本项目是带用途限制的源码可见许可，不是 OSI 定义的开源许可；许可不是技术防抓取措施，也不能撤销另行授予托管平台的权利。[许可指南](docs/LICENSING.md)

## 支持项目

如果 Chaos Intelligence 对你有帮助，欢迎自愿赞赏，支持持续开发、文档完善与维护。赞赏不影响使用权限，也不改变[项目许可](LICENSE)。

| 微信 | 支付宝 |
| --- | --- |
| <a href="docs/assets/support/wechat.jpg"><img src="docs/assets/support/wechat.jpg" alt="微信赞赏收款码" width="280"></a> | <a href="docs/assets/support/alipay.jpg"><img src="docs/assets/support/alipay.jpg" alt="支付宝赞赏收款码" width="280"></a> |

点击图片可查看原图，用对应应用扫码即可自愿赞赏。感谢每一位使用、反馈问题、贡献代码或支持项目的朋友。
