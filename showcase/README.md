# 第五次更新 · The Fifth Update

[![Chaos 交互宣传页，首页可以旋转洛伦兹轨迹](interface.jpg)](https://raw.githubusercontent.com/Cattmonkey/ChaosIntelligence/main/showcase/film.mp4)

[播放或下载 60 秒短片](https://raw.githubusercontent.com/Cattmonkey/ChaosIntelligence/main/showcase/film.mp4) · [简体中文字幕](film.zh.vtt) · [源码入口](index.html) · [返回项目](../README.md)

[打开线上交互首页](https://chaosl.starsatai.com/) · [虚拟机配置与验收](../docs/COMPUTERS.md#从一个终端调度多台虚拟机)

## 亲手试一试

1. [下载主分支 ZIP](https://github.com/Cattmonkey/ChaosIntelligence/archive/refs/heads/main.zip)，解压后双击 `showcase/index.html`。如果已经克隆仓库，可以直接打开它。GitHub 文件预览只显示 HTML 源码。
2. 拖动首页的洛伦兹轨迹，或暂停动画。切换五个源码页签，分别查看智能体协作、目标、程序改写、报告和多机协作。
3. 观看《第五次更新》，再点图中的第 4、5 轮。比较候选误差和保留误差，看看学习率何时减半。

页面、视频与字幕可以离线使用，无需 Python、模型服务或密钥。单独拷贝时请把 `index.html`、`film.mp4`、`poster.jpg`、`film.zh.vtt` 放在同一目录。文档和源码的 GitHub 链接需要联网。

## 复现实验

影片开头的多角色协作展示[程序调用关系](../examples/learning-models/pipeline.chaos)。后半段展示[另一个独立的本地程序](../examples/torch-controller.chaos)。页面回放已记录的值，浏览器不会在后台训练模型。

安装[可选 PyTorch 依赖](../docs/INSTALLATION.md#gpu-与-mac-m-系列)后，在仓库根目录执行以下命令。Windows PowerShell 请用 `.\bin\chaos.cmd`。

```sh
./bin/chaos run examples/torch-controller.chaos
```

本次在 Apple MPS 上实跑。第 1、4 轮通过验证，第 5 轮将验证均方误差从约 0.04186 提高到 0.05935，程序保留第 4 轮的权重。两条合成序列用于训练，另两条用于选择权重，结果仅适用于此示例。[逐轮输出和核对方法](../docs/FEEDBACK.md#查看五轮验证结果)

## English

Download and extract the [source ZIP](https://github.com/Cattmonkey/ChaosIntelligence/archive/refs/heads/main.zip). Open `showcase/index.html` in your browser. Rotate the attractor, switch between source examples, or compare rounds four and five in the recorded experiment. The page and film work offline. Only running the training example requires PyTorch.

[English quick start](../README.en.md) · [License](../LICENSE)
