# 快速开始

Chaos 可以把普通函数、智能体和有状态的反馈循环写在同一个程序里。先运行一个离线表达式，再把它保存成文件。网页、模型服务、显卡和 Codex App 都可以稍后再考虑。当前运行时需要 Python 3.9+，语言命令会自动查找解释器。

初次使用可以直接下载 [Chaos-Project.zip](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip) 并解压到新目录。根据手里的文件选择下表中的一条命令，结果应为 `42`。

| 手里的内容 | macOS／Linux | Windows PowerShell |
| --- | --- | --- |
| 完整 project ZIP，根目录有 `main.chaos` | `./chaos -c '40 + 2'` | `.\chaos.cmd -c '40 + 2'` |
| GitHub 源码，根目录有 `bin/`、`examples/` | `./bin/chaos -c '40 + 2'` | `.\bin\chaos.cmd -c '40 + 2'` |
| 已安装 CLI | `chaos -c '40 + 2'` | `chaos -c '40 + 2'` |

后续各节用 **project ZIP** 示范，Windows 将 `./chaos` 换为 `.\chaos.cmd`。源码与已安装 CLI 都能运行下面的单文件程序，设置和启动 IDE 的命令有所不同，见[安装说明](INSTALLATION.md)。旧目录没有平台启动命令时，可用 `python3 chaos.py` 或 `py -3 chaos.py`。

## 同一个输入，为什么会有两个答案？

从 0.159.0 起，解压后运行一条命令，就能看到本地智能体提供观测、程序学习参数并验证新函数的结果。

```sh
./chaos quickstart --open
```

打开 `chaos-lab/index.html`，在「测试结果」里找到输入 `14` 的一行。原函数返回 `14`，候选返回 `43`。切换到「改写记录」，查看两轮候选的失败数。

实验完全离线。省略 `--open` 也会生成文件。可以编辑 `chaos-lab/main.chaos` 和 `chaos-lab/policy.chaos`，已有目录不会被覆盖。想试着改一行代码、重新导出报告，见[把观测变成函数](FEEDBACK.md#把观测变成函数)。

## 1. 解压或安装到自己的工程

将可信发布者提供的完整 **project ZIP** 解压到新目录。确认根目录有 `chaos.py` 和 `main.chaos`，然后执行默认入口，模板结果为 `42`：

```sh
cd "/absolute/path/my-project"
./chaos run
```

如果已经有自己的工程，在刚解压的分发目录执行：

```sh
./chaos install "/absolute/path/existing-project"
cd "/absolute/path/existing-project"
./chaos run
```

已有其他工程文件不影响安装；若 `chaos`、`chaos.cmd`、`chaos.py`、`chaos.project.json`、`main.chaos` 或要创建的环境位置发生冲突，安装会拒绝，不覆盖内容。install 安装干净运行时和五个初始文件（含 `chaos`、`chaos.cmd` 命令入口），不复制分发目录里的用户设置、密钥、源码或运行历史。已有 Chaos 工程可按照下文第 7 节升级。

自己的 `.chaos` 模块放在工程根目录或子目录，避免放进管理环境的隐藏 `.chaos` 目录。初始运行时位于 `.chaos/runtime`；更新后的活动环境由启动器选择。配置和状态仍保存在本工程内。源码开发或 wheel 安装方式见[安装说明](INSTALLATION.md)。

### 先试一个能看到结果的示例

从 0.158.0 起，目录包、源码版和已安装 CLI 都可以直接运行自带示例。按上表选好启动命令，后面的参数相同。

```sh
./chaos examples
./chaos examples show report
./chaos run --example report --html report.html
```

第一行列出示例，第二行只显示入口源码，第三行执行并导出。打开新生成的 `report.html`，点击表头为工作组排序。四组演示数据合计已完成 102 项、进行中 15 项。再次导出时请换用新文件名。实时网络需要在 IDE 中运行查看。更多方法见[生成式界面](GENERATIVE_UI.md)。

想看一次参数更新？运行 `./chaos run --example neural`。程序用六次模拟观测学习两个数之差的绝对值。对于没见过的 `[0.75, 0.25]`，目标为 `0.5`，预测会从 `0.1` 变为约 `0.55`。可直接阅读[示例代码](../examples/learning-neural.chaos)和[训练过程](FEEDBACK.md#在反馈循环中训练神经网络)，无需安装 PyTorch。

## 2. 执行第一个程序

创建 UTF-8 文件 `hello.chaos`：

```chaos example=getting-started-hello
fn square(x: Int) -> Int { x * x }
{message: "Hello, Chaos", answer: square(7)}
```

```sh
./chaos check hello.chaos
./chaos run hello.chaos
```

`check` 返回程序检查摘要；`run` 返回 JSON：

```json
{"message": "Hello, Chaos", "answer": 49}
```

Chaos 的最后一个表达式就是结果。`let` 声明不可变绑定，`fn` 定义函数，记录用 `{key: value}` 表达。类型注解是运行时契约。完整语法见 [语言参考](LANGUAGE.md)。

创建 `double.chaos` 接收 JSON 输入：

```chaos example=getting-started-input
fn double(x: Int) -> Int { x * 2 }
double(input)
```

```sh
./chaos run double.chaos --input-json 21
```

结果为 `42`。上述命令仅本次运行 `double.chaos`，不修改默认入口。通常保留 `main.chaos` 并导入更多模块即可；已有 IDE 状态时换入口需同时协调项目标记与已保存项目，按[用户指南](USER_GUIDE.md)操作。只在文件列表中选中它不会切换入口。

`input` 默认是 `null`；字符串输入要写为 JSON 字符串，例如 `--input-json '"hello"'`。省略引号的 `hello` 不是合法 JSON。

## 3. 区分运行、检查、格式化与 IR

```sh
./chaos fmt hello.chaos
./chaos check hello.chaos
./chaos run hello.chaos --trace
./chaos repl --empty
```

| 命令 | 行为 |
|---|---|
| `check` | 解析语法，检查模块依赖和导出；不执行程序 |
| `run` | 解释执行，最终结果写到 stdout；出错返回非零状态 |
| `fmt` | 将入口文件格式化后写到 stdout，不覆盖文件；在 IDE 中格式化后保存可写回 |
| `ir` | 用源码 CLI 执行 `./bin/chaos ir hello.chaos`，或用已安装的 `chaos ir hello.chaos` 导出 JSON 程序结构。目录入口不提供此命令 |
| `repl --empty` | 不预加载入口的交互求值；`.env` 查看绑定，`.reset` 重置，`.quit` 退出 |

目录入口的 `repl` 若省略 `--empty`，会先求值项目入口；模型或设备程序应使用 `run`。在 REPL 中输入 `.help` 可看离线提示，配置模型后输入 `.ask 问题` 获得帮助；它不自动发送当前变量或源码，也不执行模型回复。

无需启动网页也可查文档：`./chaos docs list` 列出主题，`./chaos docs show getting-started` 输出本页 Markdown；两者不调用模型。

想看编译器怎样分析程序？源码 CLI 用 `./bin/chaos compile hello.chaos` 查看分析报告。要了解哪些函数能生成机器码，见[编译指南](COMPILER.md)。构建 wheel 用于分发运行环境，详见[开发者指南](DEVELOPER.md)。

## 4. 打开网页

首次准备完整 IDE／文档依赖后，无参数启动当前项目：

```sh
./chaos setup --yes
./chaos
```

setup 显式从配置的包来源安装依赖，先写入项目内临时目录，成功后为当前运行环境启用；依赖不会安装到全局 Python；解释器缺少 pip 时，会在临时目录引导安装工具。普通编程不会自动联网安装，以后通常只需运行 `./chaos`。IDE 默认选择本机空闲端口、打印实际地址并打开浏览器，进入当前目录的源码工作台；不固定使用 8765。在左侧选择文件，中间编辑源码，保存后运行入口程序，在底部输出中查看结果、事件和历史。首次打开时编程助手关闭；需要时从活动栏打开。默认项目计算无需模型密钥。

部署会显示系统检测、依赖安装、语言自检、分层模型设置和持久化五个阶段。需要问答式配置模型时执行 `./chaos setup --models`；仅离线语言可选择 `--profile core`。之后用 `./chaos doctor` 复查环境。详见[环境检测与配置](DEPLOYMENT.md)。

按 `Ctrl/Cmd-Shift-P` 搜索所有功能，按 `Ctrl/Cmd-P` 快速打开项目文件。运行输入、JSON解析和运行选项从运行设置打开；关系画布、程序结构、Team和Program等高级功能仍可从命令面板进入。网页只是同一个语言项目的编辑视图，不需要同时展开所有面板。快捷键、草稿保护和小屏操作见[IDE指南](IDE.md)。

项目启动器将设置与 IDE 的持久数据库 `.chaos/project.sqlite3` 放在项目内。无界面 run 默认使用独立内存数据库；需要保留CLI记录时显式加 `--persistent`，使用 `.chaos/cli.sqlite3`，仍不与 IDE 共享运行历史；两者仍读取同目录源码和设置。使用 `Ctrl+C` 结束前台服务，再从同一目录启动可继续工作。在线文档位于服务地址的 `/docs`，模型配置与后台任务位于 `/control`。

网页和磁盘文件通过原 Workspace 协议双向周期同步，存在短暂延迟；外部编辑器必须先保存文件。双端冲突时保留双方并报告，停止自动同步，避免旧版本覆盖新代码。根据冲突报告合并后再继续。运行和保存仍使用原项目版本，详细边界见[实时同步](REALTIME.md)。

移动工程时保留隐藏的 `.chaos/` 和工作区元数据，从新目录运行 `./chaos`。换系统或 Python 后先用 `./chaos doctor` 复查依赖。独立执行 `chaos run file.chaos` 时，命令行直接读取文件，不会连接 IDE。

完整的目录命令速查、入口文件与数据位置见[用户指南](USER_GUIDE.md)。

## 5. 看见运行过程，并追加一次指导

先完成上一节的保存与运行，再按[从运行到追加指导](REALTIME.md#从运行到追加指导)将 `live-progress.chaos` 和 `interactive-progress.chaos` 下载到自己的工程。这两个示例无需模型密钥；教程会说明如何保留原程序、在哪个入口运行以及核对哪些结果。

- **看进度**：运行进度示例，在底部“执行事件”观察持续追加的公开记录，在“运行结果”观察阶段数据，最终结果为 `{results: [1, 4, 9], total: 3}`。向上阅读时暂停跟随，点击“跟随最新”回到底部。
- **发指导**：互动示例会在明确的接收点等待。打开命令面板，选择“运行：追加当前运行指导”，输入文本并发送；核对已入队、已接收与最终输出。示例最多等待30秒，超时路径见教程。随意向不接收指导的程序发送文本不会改变它的逻辑。
- **用终端看同样的公开记录**：在工程中执行下面命令，连续输出 NDJSON 事件；成功时最后追加 `run.result`。默认不加 stream 的 run 仍只输出最终 JSON。

```sh
./chaos run live-progress.chaos --stream
```

macOS／Linux 的真实终端还可以运行 `./chaos run interactive-progress.chaos --interactive`，在 `guide>` 输入文本。interactive 需要 POSIX 的 stdin/stdout 都是真实终端；Windows 或重定向使用 stream，并通过网页／SDK／HTTP给相应服务运行发送指导。本地命令启动的 Run 与网页服务中的 Run 不是同一个实例，不能交叉使用它们的 ID。

关闭网页只断开观察，服务端运行继续；本地 interactive 的 `/cancel`、Ctrl-C 或 Ctrl-D 会请求取消并等待清理。查看进度、接收指导和程序完成是不同状态，详细协议见[实时交互](REALTIME.md)。

## 6. 配置模型并使用编程助手

打开实际服务地址的 `/control`，按[模型配置](MODEL_CONFIGURATION.md)保存自己的 Base URL、密钥和准确模型 ID。打开 IDE 编程助手，发送一个具体需求，例如“为当前函数增加边界检查，并解释代码变更”。打开面板本身不会发送模型请求。

对话里的“执行过程”显示公开阶段；完成后检查代码差异与校验结果，再点击“应用并保存”。若期间继续编辑源码或出现版本冲突，先保留草稿，按[IDE 的提案流程](IDE.md)重新核对，不强制覆盖。断线时原任务与取消入口保留，等待恢复即可；无需重复发送同一请求。

不需要打开网页时，也可先用终端保存模型配置，再带着本版本文档提问：

```sh
./chaos configure --models
./chaos ask '给出一个函数组合的短例子，并解释它' --role assistant --topic getting-started --stream
```

`ask` 只返回回答，不修改源码。需要在终端操作同一个项目编程助手时使用 `assist`，明确指定实际服务地址与项目 ID，见[命令行教程](COMMAND_LINE.md)。

要在自己的程序中调用智能帮助，可导入 `std/intelligence` 并组合其 `planner`、`executor`、`reviewer`、`assistant`；继续学习[五个模型智能体示例](MODEL_EXAMPLES.md)。模型调用可能产生供应商费用，配置成功与某个任务回答正确是两项不同验证。

## 7. 直接替换新版本

在 **0.159.0 及以后的目录包**内，运行 `./chaos update --check` 查看当前版本和 GitHub 稳定版。若 `available` 为 `true`，先退出本项目的 IDE 和后台程序，再运行 `./chaos update`。成功后用 `./chaos status` 查看实际版本。

0.158.0 及更早的目录包需先[下载完整目录包](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip)。在原工程目录用 `./chaos replace "/absolute/path/Chaos-Project.zip"` 安装，将路径换为实际下载位置。升级后若旧启动器提示需要独占锁，以后在线更新改用 `./chaos replace --latest`。更早的项目没有 `replace` 时，参见[更新说明](UPDATES.md)。

版本替换会保留源码、模型设置和数据库。如果依赖需要重装，执行 `./chaos setup --yes`。

需要恢复上一环境时，关闭本项目的 IDE／后台程序后执行 `./chaos rollback`，再照常启动。回退包括该环境的依赖，不撤销源码编辑、配置修改或程序产生的数据。不要将新 project ZIP 覆盖解压到原工程，也不要把用户文件放进版本环境中。验证、保留与回退范围见[更新说明](UPDATES.md)。

## 8. 继续学习

- 要编写更多程序，阅读[语言参考](LANGUAGE.md)、[标准库](STDLIB.md)和[高级编程](ADVANCED.md)。
- 要让程序比较多轮结果，学习[反馈循环](FEEDBACK.md)和[卷积与 Transformer 示例](GPU_COMPUTE.md#让反馈程序决定是否采用新参数)。
- 要保存、运行、导入和同步项目，阅读 [用户指南](USER_GUIDE.md)。
- 要组合真实模型与函数工具，阅读[模型智能体示例](MODEL_EXAMPLES.md)，再按[控制平面](HARNESS.md)理解工具与后台任务边界。
- 要把 Chaos 嵌入其他应用，阅读 [开发者指南](DEVELOPER.md) 和 [SDK](SDK.md)。
- 要让服务长期运行、保留数据和接收更新，阅读 [安装与部署](INSTALLATION.md)。
