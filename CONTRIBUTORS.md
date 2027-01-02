# 贡献者

## 项目作者

- [Chunliang-Li](https://github.com/Chunliang-Li)：提出语言学 OCR 的训练目标与问题解决方案，整理训练材料、校对转写并负责版本发布。

## AI贡献与声明

感谢ChatGPT，我们借助GPT完成了此项目主要的代码编写工作。在开发过程中，GPT还引导帮助我们优化了识别速度。

在整个开发过程中，本人及使用者提供了测试反馈，并且由本人提供主要国际音标识别和版面问题的解决方案，代码皆由GPT编写。

开发过程中，提出训练数据集生成中应当给训练图片的一部分做“模糊”“二值化”“锐化”“灰度”“透图”“污点”等处理，以加强真实识别过程中面对多场景的识别率。该部分的生成代码由GPT完成。

开发过程中，教程说明及部分代码由deepseek编写，在此鸣谢。

以上为作者对 AI 工具的贡献说明，不表示由同名 GitHub 账号提交代码，也不表示服务提供方为本项目背书。

## 致谢

感谢《中国少数民族语言参考语法》系列作者，感谢林焘、王理嘉两位老师的《语音学教程》，以及《全国汉语方言用字总表》的编纂者。Google Gemini 参与了部分材料的初步转写，作者负责校对。书籍原文、图像和训练数据集未随仓库发布。

## 致谢：开源项目、工具与资料

谢谢下列作者和维护者。这里说明实际用途，不代表上游参与本版发布或为本项目背书。

- **训练与文字识别**：感谢百度飞桨团队和社区的 [PaddlePaddle](https://github.com/PaddlePaddle/Paddle)、[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) 与 [PaddleX](https://github.com/PaddlePaddle/PaddleX)。V1 从 PP-OCRv6_small_rec 起步；文字检测和行方向图分别转换自 PP-OCRv6_small_det、PP-LCNet_x1_0_textline_ori。前后处理参考并适配了 PaddleX。
- **本机推理**：感谢 ONNX 社区及 Microsoft 与社区维护的 [ONNX Runtime](https://github.com/microsoft/onnxruntime)，支持模型部署和推理。
- **图像、版面和文字**：感谢 Python 软件基金会和 CPython、NumPy、OpenCV、Pillow、pyclipper、RapidFuzz、PyYAML 作者与社区；感谢 Unicode, Inc. 的字符资料。Windows 条码、二维码工具使用 ZXing-C++。
- **PDF 与电子书**：感谢 PDFium、pypdfium2 贡献者提供页面渲染支持，以及 Artifex Software 的 [PyMuPDF](https://github.com/pymupdf/PyMuPDF) 与 [MuPDF](https://mupdf.com/) 对文档提取及可搜索 PDF 导出的支持。
- **界面和打包**：感谢 Rust、Cargo、Tauri、Serde、serde_json、rfd、chrono、windows-sys、base64、miniz_oxide 的贡献者，以及 7-Zip 和 libarchive 项目。Windows 安装助手使用系统组件；GPU 包由 7-Zip 打包，自动安装时使用系统 tar 解码，不另附 7-Zip。
- **macOS**：感谢最初的社区移植贡献者和表格几何、阅读顺序、插图区域、表格转 Markdown 代码的作者；感谢 Swift、PyInstaller 和 pyinstaller-hooks-contrib 等项目对原生程序及独立识别进程构建的支持。Mac 组合程序与对应源码保留 AGPL 条款。
- **校订字体**：感谢 [Fandol](https://ctan.org/pkg/fandol) 的 Clerk Ma、Jie Su 等作者，SIL Global 的 [Doulos SIL](https://github.com/silnrsi/font-doulos)，以及 Noto CJK、Adobe、Google Fonts 对 Noto Sans JP 字体及分发的贡献。
- **记音参考**：音标面板参考 XingheOCR 的记音指南，按校对需要重新分组和编注。音标表依据 [International Phonetic Alphabet in IPA Kiel](https://www.internationalphoneticassociation.org/IPAcharts/common_files/pdfs/pdfs_IPA_charts_E/IPA_Kiel.pdf) © 2026 International Phonetic Association，改编音标数据沿用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。

各项软件、字库、数据和模型按各自条款提供。以上鸣谢不替代[第三方说明](./THIRD_PARTY.md)及附带版权声明与许可。Windows、Apple 和 NVIDIA 平台组件另按其适用许可提供。
