# Chaos Intelligence · 谁能接手？

[![三个智能体的工作，一个能接下来吗？](poster.jpg)](https://chaosl.starsatai.com/#film)

[看 60 秒短片](https://chaosl.starsatai.com/#film) · [下载影片](film.mp4) · [简体中文字幕](film.zh.vtt) · [回到仓库首页](../README.md)

## 从哪一步开始看？

打开[协作实验](https://chaosl.starsatai.com/#architecture)。两个任务都由三个角色执行。一个算平方，一个把负数归零，最后一个把两项相加。任务 F 交换了前两个角色的输入。

| 选择 | 观察 |
| --- | --- |
| 持续反馈 | 第 5 次请求后 E 合并，第 6 次后 F 合并。它们分别由一个角色执行。 |
| 读数改变 | 第 8 次后只将 E 的读数加 1。第 9 次预测 14.75，读数 15.75。第 11 次 E 再次出错，恢复分工。 |
| 只预测 | 32 次都正确。因为没有把读数交给程序，两项任务都保留三个角色。 |

拖动滑块或按方向键逐步查看。点「导出记录」得到当前组的 32 次请求和 33 个分工状态，第 0 个是初始状态。页面回放的是主分支的合成数据实验。它检验程序如何改变协作，未测量生产性能或模型调用成本。[实验说明](../docs/ARCHITECTURE.md) · [源码](../examples/feedback/architecture_study.py)

## [上一集《谁来验证？》](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.159.0/Chaos-Intelligence-Verify.mp4) · 智能体怎样成为函数？

片中三位虚构角色分别代表[规划、创作、复核](../examples/learning-models/pipeline.chaos)。调用时传入任务和上一步的结果，拿到的值可以继续传给普通函数。真实模型调用需要配置，可能产生费用。

## 为什么 42 没有通过？

[打开实验报告](https://chaosl.starsatai.com/#experiment)，在「测试结果」中比较输入、原函数、候选和预期。切到「改写记录」核对两轮失败数，再看看哪三组观测让程序学到了常数项。这里使用的是本地智能体和确定性样本。

在[目录包](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip)中运行 `./chaos quickstart --open` 即可复现。Windows 用 `.\chaos.cmd quickstart --open`。需要 Python 3.9+。程序保留原有源码，也会拒绝写入已存在的实验目录。[查看程序](../examples/learning-core/main.chaos) · [实验说明](../docs/FEEDBACK.md)

## 怎样追踪一份报告？

[![输入代码、运行、排序、打开关系网络并选择节点](ide.gif)](https://chaosl.starsatai.com/#report)

15 秒实录来自 v0.158.0 网页 IDE。[项目进展程序](../examples/showcase/live-report.chaos)将四组演示输入汇总成报告。这次录制查看的是程序结构和实际执行记录，图中 65 个节点不等同于 65 个智能体。[按步骤复现](../examples/showcase/README.md)

## 还可以研究什么？

- [量子模拟](https://chaosl.starsatai.com/#quantum)让模型根据模拟测量计数估计未知角度。
- [生物智能探索](https://chaosl.starsatai.com/#bio)观察改变第一次输入后，合成信号的状态差异如何消退。
- [神经网络训练](https://chaosl.starsatai.com/#lab)用五轮 Apple GPU 实测结果比较不同候选。前两项为软件模拟。[实验源码](../examples/feedback/README.md)

这些程序独立运行。官网回放已记录的结果。将 `index.html`、`film.web.mp4`、`film.zh.vtt`、`poster.jpg` 保存在同一目录即可离线观看和体验报告，如需离线下载 1080p 原片，请一并保存 `film.mp4`。文档与仓库链接需要网络。

[早期影片《第五次更新》](https://raw.githubusercontent.com/Cattmonkey/ChaosIntelligence/v0.158.0/showcase/film.mp4)
