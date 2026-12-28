# Chaos Intelligence · 交互实验与《第五次更新》

[![Chaos 交互实验，量子计算、生物智能探索和神经网络训练](interface.jpg)](https://chaosl.starsatai.com/)

[播放或下载 60 秒短片](https://raw.githubusercontent.com/Cattmonkey/ChaosIntelligence/main/showcase/film.mp4) · [简体中文字幕](film.zh.vtt) · [源码入口](index.html) · [返回项目](../README.md)

[打开线上交互首页](https://chaosl.starsatai.com/) · [虚拟机配置与验收](../docs/COMPUTERS.md#从一个终端调度多台虚拟机)

## 三个可以回放的实验

- [量子计算仿真](https://chaosl.starsatai.com/#quantum)　切换两个未参与训练的角度。网络只看模拟测量结果，分别估计出 44.1° 和 132.0°。实际角度为 45° 和 135°。[实验程序](../examples/feedback/hybrid.chaos)
- [生物智能探索](https://chaosl.starsatai.com/#bio)　回放两组只在第一次输入上有差别的合成信号。八步后，状态差异由 0.5 降至约 0.00251。[实验程序](../examples/feedback/reservoir.chaos)
- [底层神经网络引擎](https://chaosl.starsatai.com/#lab)　比较每轮预测，查看程序为什么留下第 4 轮的模型。[实验程序](../examples/torch-controller.chaos)

前两项均为本地软件模拟，没有接入量子真机或生物设备。三个实验分别运行，结果仅用于展示这些样本。[复现实验所需的依赖与步骤](../examples/feedback/README.md)

## 亲手试一试

1. [下载主分支 ZIP](https://github.com/Cattmonkey/ChaosIntelligence/archive/refs/heads/main.zip)，解压后双击 `showcase/index.html`。如果已经克隆仓库，可以直接打开它。GitHub 文件预览只显示 HTML 源码。
2. 拖动玻璃环或切换洛伦兹轨迹。若浏览器不支持 WebGL 2，会直接显示轨迹。两种画面都支持暂停、双击复位，并尊重系统的减少动态效果设置。
3. 在「编程示例」里选「生成报告」，点[体验交互报告](https://chaosl.starsatai.com/#report)，再点表头排序。可下载独立 HTML 查看或打印。这份[实际导出的报告](../examples/showcase/live-report.chaos)使用演示数据。实时调用关系需要在运行程序的 IDE 中查看。
4. 观看《第五次更新》，再点图中的第 4、5 轮。比较候选误差和保留误差，看看学习率何时减半。

页面、视频与字幕可以离线使用，无需 Python、模型服务或密钥。单独拷贝时请把 `index.html`、`film.mp4`、`poster.jpg`、`film.zh.vtt` 放在同一目录。文档和源码的 GitHub 链接需要联网。

## 复现实验

影片开头的多角色协作展示[程序调用关系](../examples/learning-models/pipeline.chaos)。后半段展示[另一个独立的本地程序](../examples/torch-controller.chaos)。页面回放已记录的值，浏览器不会在后台训练模型。

安装[可选 PyTorch 依赖](../docs/INSTALLATION.md#gpu-与-mac-m-系列)后，在仓库根目录执行以下命令。Windows PowerShell 请用 `.\bin\chaos.cmd`。

```sh
./bin/chaos run examples/torch-controller.chaos
```

本次在 Apple MPS 上实跑。第 1、4 轮通过验证，第 5 轮将验证均方误差从约 0.04186 提高到 0.05935，程序保留第 4 轮的权重。两条合成序列用于训练，另两条用于选择权重，结果仅适用于此示例。[逐轮输出和核对方法](../docs/FEEDBACK.md#查看五轮验证结果)

## English

Download and extract the [source ZIP](https://github.com/Cattmonkey/ChaosIntelligence/archive/refs/heads/main.zip). Open `showcase/index.html` in your browser. Explore simulated quantum measurements, fading memory on synthetic data, and a recorded neural training run. Rotate the glass loop, switch to the Lorenz attractor, or sort a report exported by Chaos. The page and film work offline. Reproducing the neural film requires PyTorch. The quantum example uses a local Aer simulator.

[English quick start](../README.en.md) · [License](../LICENSE)
