# Mac 1.2.0 开发与复验

入口：[安装与构建](../README.md) · [用户说明](Resources/使用说明.txt) · [变更与许可](Resources/Licenses/Mac-说明.md)

## 授权范围

Mac 组合程序及其对应源码按 [AGPL-3.0-only](LICENSE) 提供；独立自研模型等可单独授权的新增部分见[软件免费分发许可 1.0](Resources/Licenses/CheeseOCR-Free-Distribution-1.0.txt)。该分发限制不适用于 AGPL 覆盖的整体和原有上游内容。构建 8 调整了许可入口与说明，四个排版头文件未改。

## 识别与排版的数据流

- GUI 使用 SwiftUI、AppKit、Core Graphics 与 PDFKit。CLI 由 `Contents/Helpers/cheese-cli` 提供，`Contents/MacOS/CheeseOCR --cli` 直接转交该入口。读取已有 PDF 文字层不需要创建模型会话。
- `Sources/Engine.swift` 为每个原生识别工作器启动一个常驻 `Contents/Helpers/cheese-cpu`，使用标准输入输出，不监听端口，不把文档路径交给后端。请求由 4 字节大端 JSON 长度、UTF-8 请求头和 RGBA 像素组成；响应为 4 字节长度和 JSON。窗口和 CLI 复用同一引擎。
- `Support/cpu_worker.py` 先验证全部模型资源，再调用 `cpu_models(frontend=True)`。初始握手必须是 `cheeseocrV1.1` 和 22 个 CPU 会话。21 份 ONNX 中 `rec.onnx` 只参与原始清单校验，不另建会话；推理使用 20 个不同的图、R2 复核、裁切与整页视觉复核、送气/星号/末尾调值/拼音复核。底座字典含 19,650 类，扩展字母表含 20,901 类。
- 整页识别与完整排版均用静态检测、方向和行读器。完整排版再将段落、表线、无框表格与图片提示交给 `LayoutBridge.cpp` 复验；Swift 按格重读并保留待校原文。双栏和按行模式改由 Mac 几何切分，再送同一行读器。单行模式不做整页复核。
- 对应配置在 `Resources/component-versions.json`。内部模块名与 `static_cpu/assets.json` 是为原始校验与导入保留的兼容标识，不是另行分发的开发版本。原清单内的 Windows 运行时指纹仅作历史记录，包内不含相应库。实际运行时为 PyPI macOS arm64 wheel 的 ONNX Runtime 1.32.0。未附旧版独立识别器或大型版面模型。

## 构建约束

`check.sh` 必须在 Apple Silicon、macOS 15+、SDK 15+、原生 CPython 3.11 上运行。`build.sh` 在临时 venv 中按 `Support/requirements-macos-arm64.txt` 使用 `--no-index --no-deps --require-hashes` 安装 `Wheelhouse/`，随后执行 `pip check`。`setuptools` 使用 3.11 自带的 ensurepip 版本，避免把含 Windows 启动器的通用轮子放入源码包。依赖来源与校验值见 `Support/wheels.json`。

PyInstaller 仅冻结 Python 运行时与其依赖；后端模块和模型置于已签名应用的 `Resources/Models/`。冻结后的独立进程须通过合成图与跨进程测试，才会继续构建界面和 CLI。构建脚本会额外收集 Python、运行库和打包工具许可。Swift 的 macOS 26+ Vision 结构提示仅在 SDK 探测通过时启用。

`python3.11 -IB Support/verify.py` 可单独校验源文件和离线依赖，不编译。若维护者修改源代码，须同步更新 `Support/SHA256SUMS`；调整推理文件还需要更新 `Resources/Models/SHA256SUMS` 和 `Support/cpu_worker.py` 内嵌的清单指纹。请勿自动接受用户导入的未知模型或跳过上游权重校验。

## CLI 验证示例

```bash
exe=".build/cheese-ocr-v1.2.0-macOS-arm64.app/Contents/MacOS/CheeseOCR"
"$exe" --cli --help
"$exe" --cli --mode layout -o "$PWD/版面检查.json" Resources/LayoutSample.png
"$exe" --cli --mode layout -o "$PWD/图文校对.docx" Resources/LayoutSample.png
```

请为输出指定新的文件名。JSON 的页面行框以左上角为原点，坐标格式是 `[x, y, 宽, 高]`。`layout.sourceText` 保留版面分析前的行文字，`layout.modelsUsed` 标记识别器与轻量版面；有局部提示时，页面的 `warnings` 会列出提示。

## 验证范围

- Windows：MSVC 编译运行 Grid、Reading、Figures、TableMarkdown 四套可移植 C++ 测试及 13 项 C ABI 测试。
- Windows：用原 CPU 的 Python 3.11 和 ORT 1.32.0 执行同一 worker 源码的合成单行、整页、轻量版面自测；协议测试覆盖 22 会话握手、方向开关、8 行批次和 4×3 表格的 12 个单元格。另对比正式 CPU 入口与本移植后端的 8 张合成行和 3 张合成页，输出文字与行框的联合摘要一致。
- 已按 PyPI 公布的 SHA-256 校验 13 个 wheel，并检查 75 个原生 Mach-O 文件均有 arm64 切片。此项不等于已在 Mac 加载运行。
- Mac：`bash build.sh` 负责原生 Swift 编译、识别进程冻结、临时签名和命令行冒烟测试。`bash test.sh` 复验 CLI、文档与排版导出，`bash package-release.sh` 解压后再验签和自测。是否通过请核对随应用提供的构建记录。上述步骤不包含图形界面人工验收、Developer ID 签名或 Apple 公证；合成测试不能代替真实资料验证。
