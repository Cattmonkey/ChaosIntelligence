# Chaos Intelligence · 差一

[![《差一》在 Chaos IDE 里检验程序改写的函数](poster.jpg)](https://chaosl.starsatai.com/#film)

[▶ 看 60 秒实录](https://chaosl.starsatai.com/#film) · [复现片中程序](../examples/showcase/one-off/README.md) · [下载 1080p](film.mp4) · [中文字幕](film.zh.vtt) · [仓库首页](../README.md)

输入 14，第一版候选为什么得到 42，测试却要求 43？打开 [main.chaos](../examples/showcase/one-off/main.chaos)，跟着短片在 IDE 中运行。

| 时间 | 在屏幕上看什么 |
| --- | --- |
| 00:00 | 从相差 1 的结果开始，找到本地智能体接收的三组观测和另外三组测试。 |
| 00:25 | 保存、运行，查看报告。对照两轮候选与失败数，再打开运行网络检查调用。 |
| 00:46 | 把 `report(20)` 改成 `report(30)`，保存并重新运行。候选返回 91，原函数仍返回 30。 |

程序用神经网络拟合参数，按预设顺序尝试两种写法。候选在内存中通过验收并被调用，没有替换磁盘上的 [policy.chaos](../examples/showcase/one-off/policy.chaos)。这次实验没有调用大模型。

**制作说明**　编辑器、运行结果、报告与网络录自 Chaos v0.159.0 网页 IDE。为方便阅读，剪辑时选取画面、放大关键区域并调整停留时间，片中时长不用于衡量运行速度。新普通话旁白由方舟生成，虚构人物与光学镜头沿用上集的方舟素材。Sound 为本片生成了新的原创配乐。

[转动官网的玻璃环，切换混沌轨迹](https://chaosl.starsatai.com/) · [下载四行示例](https://chaosl.starsatai.com/#compose)

## [《第十一次》](https://github.com/Cattmonkey/ChaosIntelligence/blob/6beda87b7a3bff9489c5ceeb03dccd0a98eadea9/showcase/film.mp4) · 哪一组该恢复分工？

三位虚构研究者演绎三个计算角色。第 9 次和第 11 次请求中，任务 E 的读数比预测多 1。只有 E 恢复了分工，原来的误差仍然存在。

打开[协作实验](https://chaosl.starsatai.com/#architecture)。两个任务都由三个角色执行。一个算平方，一个把负数归零，最后一个把两项相加。任务 F 交换了前两个角色的输入。

| 选择 | 观察 |
| --- | --- |
| 持续反馈 | 第 5 次请求后 E 合并，第 6 次后 F 合并。它们分别由一个角色执行。 |
| 读数改变 | 第 8 次后只将 E 的读数加 1。第 9 次预测 14.75，读数 15.75。第 11 次 E 再次出错，恢复分工。 |
| 只预测 | 32 次都正确。因为没有把读数交给程序，两项任务都保留三个角色。 |

拖动滑块或按方向键逐步查看。点「导出记录」得到当前组的 32 次请求和 33 个分工状态，第 0 个是初始状态。页面回放的是主分支的合成数据实验。它检验程序如何改变协作，未测量生产性能或模型调用成本。[实验说明](../docs/ARCHITECTURE.md) · [源码](../examples/feedback/architecture_study.py)

## [《谁能接手？》](https://github.com/Cattmonkey/ChaosIntelligence/blob/afedcfb35ad4679b53a327db445c5489d37181ad/showcase/film.mp4) · 三个角色能合成一个吗？

在[协作实验](https://chaosl.starsatai.com/#architecture)中选择「持续反馈」，查看程序从三个角色切换到一个算子的过程。

## [《谁来验证？》](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.159.0/Chaos-Intelligence-Verify.mp4) · 智能体怎样成为函数？

片中三位虚构角色分别代表[规划、创作、复核](../examples/learning-models/pipeline.chaos)。调用时传入任务和上一步的结果，拿到的值可以继续传给普通函数。真实模型调用需要配置，可能产生费用。

## 如何查看 quickstart 基础实验？

[打开实验报告](https://chaosl.starsatai.com/#experiment)，在「测试结果」中比较输入、原函数、候选和预期。切到「改写记录」核对两轮失败数，再看看哪三组观测让程序学到了常数项。这里使用的是本地智能体和确定性样本。

在[目录包](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip)中运行 `./chaos quickstart --open` 即可复现。Windows 用 `.\chaos.cmd quickstart --open`。需要 Python 3.9+。程序保留原有源码，也会拒绝写入已存在的实验目录。[查看程序](../examples/learning-core/main.chaos) · [实验说明](../docs/FEEDBACK.md)

## 另一个程序 · 15 秒交付报告实录

[![输入代码、运行、排序、打开关系网络并选择节点](ide.gif)](https://chaosl.starsatai.com/#report)

15 秒实录来自 v0.158.0 网页 IDE。[项目进展程序](../examples/showcase/live-report.chaos)将四组演示输入汇总成报告。这次录制查看的是程序结构和实际执行记录，图中 65 个节点不等同于 65 个智能体。[按步骤复现](../examples/showcase/README.md)

## 还可以研究什么？

- [量子模拟](https://chaosl.starsatai.com/#quantum)让模型根据模拟测量计数估计未知角度。
- [生物智能探索](https://chaosl.starsatai.com/#bio)观察改变第一次输入后，合成信号的状态差异如何消退。
- [神经网络训练](https://chaosl.starsatai.com/#lab)用五轮 Apple GPU 实测结果比较不同候选。前两项为软件模拟。[实验源码](../examples/feedback/README.md)

这些程序独立运行。官网回放已记录的结果。将 `index.html`、`film.web.mp4`、`film.zh.vtt`、`poster.jpg` 保存在同一目录即可离线观看和体验报告，如需离线下载 1080p 原片，请一并保存 `film.mp4`。文档与仓库链接需要网络。

[早期影片《第五次更新》](https://raw.githubusercontent.com/Cattmonkey/ChaosIntelligence/v0.158.0/showcase/film.mp4)
