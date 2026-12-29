# Cheese-OCR for macOS (experimental)

社区贡献提案：原生 AppKit / PDFKit 界面，Apple Vision 提供文字行位置，复用原项目的 ONNX CPU 识别器。Windows 代码和模型原样保留，未改动训练权重。

## Build

macOS 14+，Apple Silicon，Xcode Command Line Tools、Python 3.11+（推荐 3.12）。从项目根目录运行：

```bash
bash macos/build.sh
open "macos/dist/Cheese-OCR Mac.app"
```

若 Git LFS 权重是指针，需取得官方 v1.0.0 model ZIP，解压后用 `CHEESE_MODEL_DIR=/path/to/cheese-ocr-V1 bash macos/build.sh`。脚本校验 ONNX 和词表 SHA256。可选 `CHEESE_PYTHON=/path/to/existing/venv/bin/python` 使用已有独立运行环境。默认把依赖放在 macos/.runtime；不会修改系统 Python。构建所用路径以本机 runtime.json 保存在 app 资源中；不能直接将这个 app 拖到别的电脑使用，需在新电脑重新构建。代码签名仅本地 ad hoc，无公证。

## Use

- 打开 PDF / 图片，左右原文、结果并排。PDF 支持 1,3-5 或 all；自动模式优先利用可用文本层，扫描页调用 OCR。支持选择仅文本层或强制 OCR。
- 每次识别保留本地 Markdown-like 纯文本、JSON 双路结果、整页和裁图（在 Application Support/Cheese-OCR Mac/Results 中）。
- 双路对照中不同的行标为待核；它不是错误率或 Cheese 模型置信度。旧书、音标、组合附标及调号请核原图。双栏、表格、竖写阅读顺序未优化。
- 输出全文可人工校订，导出 TXT；切换双路对照前自动保存校订文本。所有推理本地运行，不向云传文献。

## Scope & licensing

This is an independently testable macOS prototype, not an official release. Recognition uses the existing model and `recognize.py` unchanged. Apple Vision is used as a local box detector and second candidate; the OCR result does not assert layout/column accuracy. CPU path only. CoreML acceleration, PDF text overlays, dependency bundling, notarization, accessibility and automatic cross-machine updates are future work. New integration code follows repository AGPL-3.0; model's original separate licenses remain unchanged. Do not distribute user documents, generated crops, or private logs.
