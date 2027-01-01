# cheese-ocr · v1.2.0

> **找安装包？** 请到[最新正式版](https://github.com/Chunliang-Li/cheese-ocr/releases/latest)下载。`main` 是 v1.2.0 源码，源码可能先于安装包更新。以下安装说明对应 v1.2.0，请以发布页实际提供的版本和附件为准。

面向汉字、英文、方言词表和国际音标的离线识读与校订工具。本版引擎和版面为 1.2.0，识别模型为 **cheeseocrV1.1**。

## 下载与安装

请在[发行页](https://github.com/Chunliang-Li/cheese-ocr/releases)选择相应版本和系统，不要将 GitHub 的 Code ZIP 当作安装程序。

- **自动安装**：v1.2.0 发布后，v1.1.0 用户可从「检测更新 → 查看 GitHub 发布」取得 `cheese-ocr-Windows-Setup.exe`。选择 CPU 或 GPU 并确认，完整包会自动下载、校验、解压到独立目录，可创建桌面快捷方式。无需替换文件。旧版设置、结果及校订稿仍在原处，不会自动搬移。
- **后续更新**：本版在「检测更新」中发现支持安装的更高稳定版时，会显示「安装新版…」。启动检测本身不会下载安装。需要 .NET Framework 4.8，GPU 还需要系统 tar 能解码 7z；不支持时改用下方手动下载。

| 平台 | 要取的文件 |
|---|---|
| [Windows CPU](docs/CPU.md) | `cheese-ocr-v1.2.0-Windows-x64-CPU.zip`，完整解压后运行 CPU 目录中的程序。 |
| [Windows NVIDIA GPU](docs/GPU.md) | 下载 `cheese-ocr-v1.2.0-Windows-x64-GPU.7z.001` 与 `.002`，放在同一目录，用 7-Zip 打开 `.001` 完整解压。含 CPU 回退。 |
| [Apple 芯片 Mac](macOS/README.md) | macOS 15+，下载 `cheese-ocr-v1.2.0-macOS-arm64.zip`，在 Mac 上解压，把整个应用拖到“应用程序”。`-source.zip` 用于重新编译。 |

完整运行包都内置模型，无需另下载权重。Windows 旧版请按[升级说明](docs/Windows-v1.1.0-to-v1.2.0.md)安装完整包，不要只替换 EXE。

## Mac 首次使用

本版为原生 arm64 构建 8，已复核 ad hoc 临时签名，未使用 Developer ID 签名或 Apple 公证，macOS 可能拦截。请先核实来源，不要关闭系统安全检查。启动后可试读两页示例或图表样页。[使用说明](macOS/Source/Resources/使用说明.txt)及发行附件 `cheese-ocr-v1.2.0-macOS-arm64-build.md` 列出操作和验证范围。

## Windows 先试一页

1. 双击 `cheese-ocr.exe`，将文件拖到队列，选择一页试读。扫描版、照片或乱码文字层选「整页识别 · 快速文字」。
2. 需要保留文档已有的正文，同时读出插图里的字，选「文档原文与图片识别」。程序直接提取正文，只对内嵌图片做 OCR，不会重新识别正文。
3. 表格和词表可在校对页调整边界、增删行列；看不清的调值和组合附标请对照原图。按 F1 看图文教程。

## 模型与开发

- [Windows 源码、底座加载入口与离线装配](GPU源码与权重/README.md) · [Mac 构建工程](macOS/README.md)。
- [独立模型入口](cheeseocrV1.1/README.md) · [训练权重](cheeseocrV1.1/training/README.md) · [推理权重](cheeseocrV1.1/inference/README.md) · [逐项对照](cheeseocrV1.1/training/MODEL_MAP.md)。
- 原始训练包保留 6 项可核实的 Paddle 检查点和检索索引，10 个较早子网仅保有生产推理图和原始摘要。推理包包含 23 张图及 8 项 NPZ 辅助参数。不是完整续训工程。
- [五万行训练回放](docs/training-replay-50000.md)两端输入相同。样本不属于独立盲测，绝大多数为既有合成或回放图，不宜用作新书准确率承诺。

## 开源项目与资料致谢

感谢飞桨、ONNX Runtime、Tauri、PyMuPDF、PDFium、XingheOCR 的记音参考、国际语音协会、字体作者及社区移植等项目和贡献者。[逐项查看贡献、用途与署名](CONTRIBUTORS.md)。

## 授权与来源

[《cheese-ocr 软件免费分发许可 1.0》](LICENSE)适用于可独立授权的自研 Windows 前端、工具和 cheeseocrV1.1 新增模型、权重等。允许商用及收费识别，不允许依该许可收费分发副本本身；它不是开源许可证。该限制不适用于 Mac 组合程序、其他受 AGPL 约束的部分、V1 原底座或第三方内容。

[许可与变更](许可与变更说明.md) · [Mac 许可对照](macOS/许可对照.md) · [第三方声明](THIRD_PARTY.md) · [上游来源](UPSTREAM.md) · [贡献者](CONTRIBUTORS.md)。Windows 桌面前端、AGPL 组件、模型、字体和其他材料分别依各项许可。V1 底座许可不自动适用于全部新增组件。
