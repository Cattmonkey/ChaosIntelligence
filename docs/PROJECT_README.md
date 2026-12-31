# Chaos 目录编程环境

在一个目录里写函数、组合智能体、运行反馈循环。把完整 project ZIP 解压到新目录，在这里打开终端。请保留隐藏的 `.chaos/` 文件夹，自己的程序放在工程根目录或自建子目录。

- macOS／Linux 使用 `./chaos`。Windows PowerShell 将下文的 `./chaos` 换成 `.\chaos.cmd`。
- 命令自动查找 Python 3.9+。旧项目缺少平台命令时可用 `python3 chaos.py` 或 `py -3 chaos.py`。
- 包含语言、标准库、网页和文档。解释器、可选依赖、模型密钥和 GPU 驱动需自行准备。

## 先看程序如何改进一个函数

在解压后的目录运行以下命令。无需联网、密钥、网页服务或额外安装依赖。

```sh
./chaos quickstart --open
```

浏览器会尝试打开 `chaos-lab/index.html`。输入同样的 `14`，原函数返回 `14`，通过三项测试的候选返回 `43`。点击「改写记录」查看第一轮有几项未通过，再看「原始观测」里的训练数据。

`chaos-lab/main.chaos` 是可编辑的实验，`chaos-lab/policy.chaos` 保存原函数。运行 `./chaos run chaos-lab/main.chaos` 可读到原结果、候选源码及验证记录。实验不会替换你的项目入口或磁盘上的原函数。若目录已存在，可直接查看报告，或用 `./chaos quickstart lab-2` 创建另一份。

## 先运行，再打开 IDE

```sh
./chaos run
```

默认执行 `main.chaos`，结果是 `42`。接下来用自带的程序生成一份交互报告。这几步都能离线完成，无需模型密钥。

```sh
./chaos examples
./chaos examples show report
./chaos run --example report --html report.html
```

第一条命令列出示例，第二条显示入口源码，第三条运行程序。打开工程目录里的 `report.html`，点击表头排序，核对四组演示数据合计已完成 102 项、进行中 15 项。离线文件保留图表和表格交互。要看真实运行网络，请在 IDE 中运行这份源码。

`--html` 也适用于你自己返回页面、报告或幻灯片的程序。每次指定一个新的 `.html` 文件名，例如 `./chaos run dashboard.chaos --html dashboard.html`。不加 `--html` 时，`run` 向终端输出 JSON。完整选项见 `./chaos docs show command-line`。

需要网页 IDE 时，先准备依赖，再启动服务。

```sh
./chaos setup --yes
./chaos
```

setup 显式安装当前项目环境的依赖，需要可访问的 Python 包来源；不向全局 Python 安装。IDE 打印实际地址并打开浏览器。文档在该地址的 `/docs`，模型设置在 `/control`；按 `Ctrl+C` 结束前台服务，关闭浏览器不会结束服务。

## 试用神经网络

先尝试最小的离线训练。下面这一行把零权重和零偏置各更新到 `0.5`，并用同一个输入比较新旧模型。

```sh
./chaos -c 'import "std/neural" as N; let m = [N.dense([[0]], [0])]; let step = N.train(m, [1], 1, 0.5); [N.predict(m, [1]), step.loss, N.predict(step.model, [1])]'
```

结果 `[0, 0.5, 1.0]` 依次表示原预测、更新前的半平方误差、新预测。这一步不需要 PyTorch。

## 再选一个实验

`run --example` 自动使用当前版本的示例及其模块，保留你的 `main.chaos`。用 `./chaos examples show neural` 可直接阅读神经网络示例。

| 命令 | 看什么 |
| --- | --- |
| `./chaos run --example evolve` | 测试新生成的函数。输入 14 时原函数返回 14，通过验证的候选返回 43 |
| `./chaos run --example quantum` | 模拟两比特测量与反馈。再加 `--input-json 0`，比较 `correctedZero` 的变化 |
| `./chaos run --example memory` | 比较两组仅首个输入不同的合成信号，观察差异如何随时间衰减 |
| `./chaos run --example neural` | 六次模拟观测后，对新输入的预测由约 0.10 变为 0.55，目标是 0.50 |
| `./chaos run --example adapt` | 从实际位移判断能否继续前进。加上 `--input-json -0.25` 模拟方向反转 |
| `./chaos run --example transfer` | 用独立任务验证初始权重。加上 `--input-json 0.25` 查看某一任务退步时的拒绝记录 |
| `./chaos run --example library --persistent` | 学习并保存两个函数。在同一目录再次运行时加 `--input-json -3`，查看复用源码和结果 8。用 `./chaos docs show function-induction` 查看手册 |
| `./chaos run --example discover` | 自主选点。以 `./chaos run --example abstract --persistent` 提取三个设备共享的函数。用 `./chaos docs show discovery` 查看第四个任务的迁移步骤 |
| `./chaos run --example synthesize --persistent` | 用新库自动学习三项任务。再加 `--input-json -8` 查看仪表读数 21。用 `./chaos docs show synthesis` 查看怎样添加上限和验收 |
| `./chaos run --example strategy --persistent` | 按验收调整下一次搜索。随后依次加 `--input-json 1`、`--input-json 2`、`--input-json 3`。用 `./chaos docs show strategy` 查看原理和案例 |
| `./chaos run --example cognition` | 让 Bot 学习何时复用、何时补测。加 `--input-json '"offline"'` 观察证据不足时的处理。用 `./chaos docs show cognition` 阅读实验 |
| `./chaos run --example plasticity` | 用两个已有模块和一个新增模块计算三种读数。加 `--input-json '"compose"'` 试试零训练预算。从空库开始请加 `--persistent --input-json 0`，随后把 0 换成 1 至 6。用 `./chaos docs show plasticity` 阅读手册 |
| `./chaos run --example compact` | 判断三个模块能否缩减到两个。加 `--persistent --input-json 0`，依次把 0 换成 1 至 4，体验重构后再学习。用 `./chaos docs show consolidation` 阅读手册 |
| `./chaos run --example curriculum` | 让 Bot 自主选课。加 `--persistent --input-json 0` 从零开始，依次把 0 改为 1 至 7。用 `./chaos docs show curriculum` 查看每轮结果 |
| `./chaos run --example structure` | 让 Bot 从加减法学会乘法。上一课的持久记忆达到版本 7 后，可加 `--persistent --input-json 7` 接着学，再传入 8 组合第六项读数。见 `./chaos docs show structure` |
| `./chaos run --example invent` | 让 Bot 自己选择联合测量的输入。加 `--input-json '"short"'` 查看只有一次机会时的结果。用 `./chaos docs show invention` 学习跨轮保存探测经验 |
| `./chaos run --example growth` | 从两个已学函数提出新目标，独立验收。用 `./chaos docs show growth` 学习保存能力图和追踪后续贡献 |
| `./chaos run --example architecture` | 从样本学习一个算子，再迁移到另一条输入轴。按 `./chaos docs show architecture` 运行跨进程协作实验 |
| `./chaos run --example torch` | 用独立读数验证卷积与 Transformer 的候选权重，观察五轮实验结果 |

最后一项需要可选的 PyTorch，即使使用 CPU 也需要。先执行 `./chaos -c 'await gpu_devices()'` 查看当前环境，`backend` 应为 `torch`。实际执行设备看示例返回的 `device`。安装方法见 `./chaos docs show gpu-compute`，逐轮验证见 `./chaos docs show feedback`。

## 在项目内重建核心编译器

```sh
./chaos bootstrap main.chaos --output rebuilt.chaos
./chaos rebuilt.chaos
```

初始程序的结果为 `42`。这个命令会重建三次并核对源码，耗时比普通执行长。输入、输出都以项目目录为起点。输出只能写到新的 `.chaos` 文件，不能写入 `.chaos/` 或 `.git/`。省略输入文件时检查编译器自身。支持范围为一阶纯函数子集，见 `./chaos docs show self-programming`。

## 配置一次，以后复用

`./chaos setup --models` 在真实终端询问共享地址、隐藏输入的密钥及各层模型；已有自定义设置保留。默认规划、执行、复核分别使用已配置提供方的 gpt-6-astra、gpt-6-sol、gpt-6.1-sol 模型 ID，实际供应商权限仍需验证。

- `./chaos setup --yes --profile core`：仅语言核心，无需安装第三方依赖。
- `./chaos doctor`：隔离自检当前环境，并检测可选 CUDA／MPS 后端，不修改模型配置。
- `./chaos setup --ai`：使用已配置规划模型提供一次部署建议，并记住启用偏好；`--no-ai` 关闭。
- `./chaos setup --yes --json`：stdout 输出单个 JSON，进度在 stderr；`--no-color` 或 `NO_COLOR` 关闭终端颜色。

标准部署检测系统、架构和 Python，临时安装依赖，完成递归／模块／异步自检后启用，并保存 `.chaos/deployment.json` 与私有 `.chaos/settings.json`。不会运行你的入口程序。换环境会重新验证；设备与机器人能力仍使用原授权规则。完整教程在在线文档“环境检测与配置”。0.153.0 起发行的启动器支持 `configure` 与 `setup` 共用流程；升级后仍保留更早官方启动器时，使用 `setup --yes` 或 `setup --models` 进入新流程。

## 放进已有工程

从这个新包目录执行，再进入目标工程：

```sh
./chaos install "/absolute/path/my-project"
cd "/absolute/path/my-project"
./chaos run
```

新工程只增加干净运行环境与五个文件：`chaos`、`chaos.cmd`、`chaos.py`、`chaos.project.json`、`main.chaos`，不复制分发目录里的私人源码、配置或数据库。文件冲突时保留原内容；已有 Chaos 项目的迁移见下方。目标已有的 `.gitignore` 不会被改写。

## 日常命令

| 命令 | 结果 |
| --- | --- |
| `./chaos check` | 检查默认入口的语法与模块结构 |
| `./chaos -c '40+2'` | 不读取入口文件，直接计算并返回 42 |
| `./chaos repl --empty` | 打开纯语言交互会话；`.help` 查看用法，`.quit` 退出 |
| `./chaos docs list` | 离线列出随包文档主题 ID |
| `./chaos docs show getting-started` | 输出本版本的快速开始 Markdown |
| `./chaos fmt` | 向终端输出排版结果，不覆盖源码 |
| `./chaos run --input-json 21` | 把数字 21 作为 input 运行默认入口 |
| `./chaos run --stream` | 持续输出 NDJSON 公开事件，成功时追加 `run.result` |
| `./chaos run --persistent` | 保存 CLI 历史到 `.chaos/cli.sqlite3` |
| `./chaos ide --no-browser` | 启动 IDE，只打印地址，不自动打开浏览器 |
| `./chaos status` | 查看实际版本、活动运行目录、依赖准备状态 |
| `./chaos --version` | 打印本项目使用的版本 |

`run`、`check`、`fmt` 和 `repl` 可在命令后指定项目内文件，例如 `./chaos run hello.chaos`。默认读取 `chaos.project.json` 的 entry；`repl --empty` 不预加载入口。IDE 的默认运行按钮也执行 entry，选中另一个文件不改变入口。启动器绑定它所在的工程；操作其他完整工程时使用那个工程自己的 `chaos.py`，不能用 `--directory` 切换。

## 从终端使用多台电脑

在 IDE 的 `/docs` 文档中找到“从一个终端调度多台虚拟机”，将“双机程序”下载到工程根目录。运行 `./chaos run noca-fleet.chaos` 离线检查，未传输入时返回 `"Task"`。用 `./chaos docs show computers` 查看外部 NOCA Lite、Pillow、宿主授权和测试机配置。配置后，运行程序或打开 IDE 时分别使用 `./chaos run main.chaos --computers "$HOME/chaos-lab.json" --capability computer.control --stream` 或 `./chaos ide --computers "$HOME/chaos-lab.json"`。IDE 中还需在项目权限里显式授权。仅加载可信配置。

## 在界面里体验实时交互

先保存当前程序。打开本项目服务地址的 `/docs`，找到“实时交互与界面／无界面开发”中的“从运行到追加指导”，将其中的 `live-progress.chaos` 或 `interactive-progress.chaos` 下载到自己的工程。示例无需模型密钥；按教程把代码用于入口并运行，在底部“运行结果”和“执行事件”观察公开进度。

向上阅读事件时不会强制跳到底部，点击“跟随最新”恢复跟随。互动示例等待指导时，从命令面板选择“运行：追加当前运行指导”，发送文本并核对接收回执和最终结果。普通程序必须主动调用指导接收函数才能使用新输入。

也可在终端运行下载的示例：

```sh
./chaos run live-progress.chaos --stream
```

普通 run 只打印最终 JSON；stream 输出每行一个 JSON 的公开事件。POSIX 真实终端还可用 `./chaos run interactive-progress.chaos --interactive`，在 `guide>` 提交文本；Windows 或重定向使用 stream，并通过网页、SDK或HTTP向相应服务运行追加指导。终端本地 run 与网页服务中的运行是不同实例。

需要模型编程助手时，先在 `/control` 配置服务，在 `/docs` 阅读“模型连接与智能体学习示例”与“大模型智能体：五个可运行示例”。打开 IDE 助手并发送需求后，查看“执行过程”、代码差异和校验结果，再显式“应用并保存”。读取失败时先等自动恢复，不重复提交原请求；关闭网页不会替代停止任务。

## 直接替换新版

从 0.159.0 起，在目录包中运行 `./chaos update --check` 可查看 GitHub 稳定版。确认需要升级时，先停止本工程的 IDE 和程序，再执行以下命令。

```sh
./chaos update
./chaos status
```

只在有新版时下载并校验完整目录包。平时运行程序不会自动检查更新。已下载完整 ZIP 或首次从 0.158.0 升级时，改用 `./chaos replace "/absolute/path/Chaos-Project.zip"`。若升级后保留的旧启动器提示需要独占锁，下次在线升级用 `./chaos replace --latest`。

环境切换保留源码、设置与数据库。若 `dependenciesReady` 为 `false`，需要完整功能时运行 `./chaos setup --yes`。用 `./chaos rollback` 恢复上一环境及配套依赖。查看 `./chaos docs show updates` 了解校验与回退范围。

旧版若没有 replace 命令，从解压后的新版包目录执行 `./chaos install "/absolute/path/old-project"`。迁移只替换可识别的官方旧启动器；已支持环境协议的启动器保持原样，不支持该协议的定制入口会拒绝覆盖。不要把新版 ZIP 覆盖解压进旧工程，也不要只覆盖其中部分 Python 文件。

## 哪些文件属于自己

自己的源码位于工程根目录或子目录。部署偏好在 `.chaos/deployment.json`，模型配置在 `.chaos/settings.json`，IDE 状态在 `.chaos/project.sqlite3`，CLI 持久历史在 `.chaos/cli.sqlite3`；CLI 默认使用内存历史。初始环境在 `.chaos/runtime` 与 `.chaos/deps`，换版后以 status 返回的 runtime 为准，不往运行环境里放业务文件。

网页与磁盘周期同步；双端冲突时保留双方并停止同步。移动工程要保留隐藏的 `.chaos` 及工作区同步文件。更换 Python／操作系统／架构后重新检查并准备依赖。给别人交付环境时使用干净发行包；备份自己的工程时先停止进程并保留源码、设置和状态。

## 命令行与内置智能帮助

先用 `./chaos docs list` 查主题，再用 `docs show TOPIC_ID` 离线读取对应教程。已配置模型后，可以直接提问：

```sh
./chaos ask '解释函数如何组合智能体' --role assistant --topic getting-started --stream
```

`ask` 和 REPL 的 `.ask 问题` 使用本项目设置，不自动发送源码或执行回答；相对 `--config` 从本项目根目录解析。自己的程序可导入 `std/intelligence`，用普通函数组合内置规划、执行、复核与助手，实际模型调用使用 `run`。

需要让助手修改项目时，保持 IDE 服务运行，在另一终端使用 `./chaos assist ask '需求' --server 实际服务地址 --project workspace --stream`。助手可以在私有草稿中进行受限验证；检查提案后用显式 apply 应用版本。它读取服务已保存的源码，不自动读取本地未同步的修改。完整命令、模型路由和提案恢复方法见 `./chaos docs show command-line`，也可在服务 `/docs` 选择“命令行编程与内置智能帮助”。

## 许可与 AI 训练限制

本项目原创材料采用 Chaos No-AI-Training License 1.0：允许运行、学习、修改、分发和商业使用，禁止未经另行书面许可将源码等受保护材料用于 AI／大模型训练、微调、蒸馏及训练数据集。正常模型调用和智能体工作仍可使用。第三方组件保留各自许可证，不受本项目新增限制替代。

在当前运行环境的 `*.dist-info/licenses/` 中查看完整 LICENSE 和 THIRD_PARTY_NOTICES.md；运行 `./chaos docs show licensing` 查看中文说明。此声明不能保证防止抓取，也不覆盖权利人向托管平台另行作出的授权。
