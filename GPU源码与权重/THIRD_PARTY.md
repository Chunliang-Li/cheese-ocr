# v1.2.0 · 组件变动

本版完整源码附件：`cheese-ocr-v1.2.0-Windows-x64-source.zip`。以下新增说明优先于历史版本路径。

- CPU 推理使用 ONNX Runtime 1.32.0，GPU 使用独立进程和 ONNX Runtime GPU 1.26.0。程序、引擎、字体、推理库、模型分别遵守各自许可。GPU 包在 `gpu-runtime/onnxruntime/` 和 `gpu-runtime/licenses/` 保留运行库、cuBLAS、CUDA Runtime、cuDNN、cuFFT、cuRAND 的声明；显卡驱动不随包提供。
- 轻量版面和表格流程不再需要旧的整套大版面模型。随包保留授权及源码来源；授权边界见[许可与变更说明](许可与变更说明.md)。字体原始来源与许可随前端、完整包及源码提供。
- 源码内 `desktop/Cargo.lock` 固定前端依赖；`app/ppsv3-tables/static_cpu/assets.json`、`gpu-runtime/bundle.json`、`gpu-runtime/nvidia-files.json` 记录校验值。另见源码包内的装配说明。

---

本版自研软件及新增模型的独立授权部分见[统一免费分发许可](LICENSE)；不替代任何上游、第三方或适用的 AGPL 条款。下文旧版前端许可仅作历史对照。

## 以下为 v1.1.0 历史第三方记录

# cheese-ocr · 许可与第三方组件

Windows v1.1.0 自有桌面前端采用[软件免费分发许可 1.0](LICENSE-v1.1.0-Windows.txt)。可以商用、收费处理文件和免费分享，不能依此许可收费分发软件本身。原有引擎、文档组件和第三方代码保留各自许可；独立识别模型中作者有权授权的部分沿用 Apache-2.0。

- 本版 Windows 应用对应源码和编译步骤：同一发布位置的 `cheese-ocr-v1.1.0-Windows-x64-source.zip`。原版引擎来源：[v1.0.0 提交](https://github.com/Chunliang-Li/cheese-ocr/tree/7a47ec621d632616e1328b18432846aa7fdf53cb)。前端许可见 [LICENSE](LICENSE-v1.1.0-Windows.txt)，引擎与文档组件适用的 AGPL 全文见 [LICENSE-engine-AGPL-3.0.txt](LICENSE-engine-AGPL-3.0.txt)，本次修改见 [许可与变更说明](许可与变更说明.md)。
- 独立的 `cheese-ocr-V1` 模型目录、模型识别权重及其调用示例（含 `load_weights.py`）中作者有权授权的部分：[Apache-2.0 全文](https://github.com/Chunliang-Li/cheese-ocr/blob/v1.0.0/cheese-ocr-V1/LICENSE)。相同识别权重及其导出图不因在桌面包中另存一份而改变许可。模型许可不覆盖页面检测、方向、版面和表格等上游模型，也不把整个桌面程序改为 Apache 许可。
- 模型及软件按现状提供，不承诺特定文献、字形、硬件上的正确率或可用性。作者对自身作品的授权不延及训练图、书籍、标注和其他受第三方权利约束的材料。本仓库和 Release 不含项目训练数据集。

## 文档扩展：PyMuPDF 与 MuPDF

文档读取和可搜索 PDF 导出使用 Artifex 的 PyMuPDF 1.28.2 及其所带 MuPDF 1.28.2。该发行采用 [GNU AGPL-3.0](https://www.gnu.org/licenses/agpl-3.0.html) 路线，不含商业许可。普通 PDF 页面渲染所用 PDFium 的许可另计。完整应用源码和下列对应版本源文件均可免费获取。

- [PyMuPDF 1.28.2 官方发行页](https://pypi.org/project/PyMuPDF/1.28.2/) · [PyPI 元数据与校验值](https://pypi.org/pypi/PyMuPDF/1.28.2/json) · [对应源码包（含构建文件）](https://files.pythonhosted.org/packages/a3/fb/b6761fa2d5266f2cdb24c3b91f4023070ab7848381417678e7a289a1d52a/pymupdf-1.28.2.tar.gz)。
- 源码压缩包 SHA-256：`5e0be7908a715aa20333caddd73f1d6f01e4cd0c26e869fa2dd0b7f344da2249`。
- 原始 Windows 轮包：`pymupdf-1.28.2-cp310-abi3-win_amd64.whl`，SHA-256：`ebd244918798502d7b4504c90410d1711a4d7675a32584ca30f1bab419ecbffe`。
- [PyMuPDF 源码](https://github.com/pymupdf/PyMuPDF/tree/1.28.2) · [MuPDF 源码](https://github.com/ArtifexSoftware/mupdf/tree/1.28.2) · [上游许可说明](https://artifex.com/licensing)。构建以该版源包中的说明为准。应用对接和导出逻辑在 `app/ppsv3-tables/book_tools.py` 等源文件中。

## 识别引擎与其他依赖

百度飞桨上游代码与模型的逐项对应、官方模型卡和八套未重新训练的辅助模型文件摘要见[上游来源清单](./UPSTREAM.md)。基础识别器与项目微调模型不能混用名称或校验值。

- 上游 PP-OCR 系列、PaddleOCR、PaddlePaddle 与 PaddleX：保留原项目版权、模型配置和许可。此项目在基础识别器上扩展语言学字符、调整训练材料，加入时序头，并提供单视图读字、静态导出与桌面集成。相关声明位于 `app/engine/LICENSE-upstream.txt`、`LICENSE-PaddleOCR.txt` 和 `LICENSE-UNICODE.txt`；独立模型包也保留 `licenses/`。
- Python、NumPy、OpenCV、ONNX Runtime、PDFium 等软件的许可各自适用。应用中 Python 库的元数据和许可还保存在 `app/ppsv3-env/Lib/site-packages/runtime.zip` 内，ONNX Runtime 声明见 `app/ppsv3-tables/static_cpu/runtime/onnxruntime/`。程序运行时直接读取 ZIP，请不要自行解开或删减。
- GPU 包额外包含 NVIDIA CUDA Runtime、cuBLAS、cuDNN 的运行组件，许可文件在上述运行库 ZIP 内对应的 `nvidia_*.dist-info/licenses/` 目录。NVIDIA 软件不按本项目前端许可重新授权。显卡驱动由用户按其系统单独安装。
- 桌面端使用 Rust、Tauri 与其他依赖。版本以 `desktop/Cargo.lock` 为准；系统 WebView2 和 Windows 组件不作为本项目源码发布。

再分发请保留版权、许可及修改声明。对 AGPL 覆盖的部分，请履行对应源码提供义务；修改后通过网络提供交互服务时，请同时留意 AGPL 第 13 条。
