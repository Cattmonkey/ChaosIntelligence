# 差一 · 在 IDE 里验证程序生成的函数

[观看 60 秒实录](https://chaosl.starsatai.com/#film) · [短片与幕后](../../../showcase/README.md) · [反馈学习手册](../../../docs/FEEDBACK.md)

为什么输入 `14` 时，第一版候选返回 `42`，第二版却返回 `43`？这份程序用同样的三项测试检查两个候选，通过后再调用新函数。实验在本地运行，无需大模型密钥。

## 从源码仓库运行

在仓库根目录执行，命令行以 JSON 输出报告。加上 `--stream` 可以查看事件流，包括本地智能体 `sensor` 的调用记录。

```sh
./bin/chaos run examples/showcase/one-off/main.chaos
./bin/chaos run examples/showcase/one-off/main.chaos --stream
```

Windows PowerShell 用 `.\bin\chaos.cmd` 替换 `./bin/chaos`。要查看绑定当前运行的网络，请在 IDE 中操作。

## 复现片中的 IDE 操作

1. 把 [v0.159.0 目录包](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.159.0/Chaos-Project.zip)解压到**新的空目录**，保留隐藏的 `.chaos/`。需要 Python 3.9+。
2. 从本例目录复制 [main.chaos](main.chaos)、[fit.chaos](fit.chaos)、[policy.chaos](policy.chaos) 和 [report.chaos](report.chaos) 到解压目录，与 `chaos` 命令放在同一层。只替换新包自带的初始 `main.chaos`。已有个人代码时请另用一个新目录。
3. 在该目录打开终端。先用 `./chaos run main.chaos` 核对输出。首次准备 IDE 可用 `./chaos setup --yes` 安装项目依赖，这一步可能需要联网。执行 `./chaos` 打开 IDE。Windows PowerShell 把 `./chaos` 换成 `.\chaos.cmd`。
4. 确认入口是 `main.chaos`，末行为 `await report(20)`。点击「保存」「运行」，打开「页面 / 报告」。顶部显示新输入 `20`、原函数 `20`、候选函数 `61`。
5. 在「验收结果」对照下表。在「改写记录」比较两版代码，在「原始观测」查看拟合参数。打开「运行网络」，选择 `run · completed` 或已完成的程序调用节点查看详情。图中还包括源码结构，节点总数不代表智能体数量。
6. 把最后一行改为 `await report(30)`，保存后重新运行。顶部三项变为 `30`、`30`、`91`。每次运行都重新训练、生成候选并执行测试。新输入只在最后调用候选时使用，没有参与训练和验收。

## 读懂两轮验收

[main.chaos](main.chaos) 中的本地智能体 `sensor` 传递三组观测，分别是 `0 → 1`、`1 → 4`、`−1 → −2`。[fit.chaos](fit.chaos) 用一个全连接层依次学习这三组数据，得到取整后的权重 `3` 和偏置 `1`。

程序预先规定两轮候选的生成方式。第一轮只使用权重，生成 `3 × x`。三项测试全部失败后，第二轮再使用偏置，得到 `3 × x + 1`。两轮共享同一次训练的参数，也使用相同的测试输入。

| 输入 | 第一轮 | 第二轮 | 预期 |
| ---: | ---: | ---: | ---: |
| 14 | 42 | 43 | 43 |
| -3 | -9 | -8 | -8 |
| 2 | 6 | 7 | 7 |

[report.chaos](report.chaos) 展示两轮结果。第一轮的逐项数值来自对同一候选的复测，程序会核对定义哈希。第二轮通过三项测试后，`await trial.candidate(x)` 在内存中调用它。[policy.chaos](policy.chaos) 中的原函数始终返回 `x`，没有被改写。三项测试只说明这些用例通过。

## Run it in English

From the repository root, run `./bin/chaos run examples/showcase/one-off/main.chaos` for a JSON report. To follow the film, extract the [v0.159.0 ZIP](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.159.0/Chaos-Project.zip) into a new folder and copy the four `.chaos` files alongside the launcher. Replace only the fresh sample entry. Keep your own project untouched. With Python 3.9+, run `./chaos setup --yes` to install IDE dependencies, then `./chaos`. On Windows, use `.\chaos.cmd`.

Run `main.chaos` and open **页面 / 报告**. A local agent passes three samples to a neural network. The program tries the weight alone, then the weight and bias together. Only the second version passes all three checks. Change `await report(20)` to `await report(30)`, save and rerun. The full experiment runs again. The candidate returns `91` instead of `61`, and the original function on disk still returns its input.
