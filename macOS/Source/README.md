# cheese-ocr-v1.1.0-macOS-arm64 · 完整排版

Apple Silicon 原生的非官方移植。基于 [Chunliang-Li/cheese-ocr](https://github.com/Chunliang-Li/cheese-ocr/tree/f0b567e7576d406dfcfec6472cfcb9839d011df3) 的文字识别流程。使用 Swift、SwiftUI、AppKit、Core Graphics 和 ONNX Runtime C++，无需 Rust、Python、CUDA 或网络。目标版本为 macOS 13.4 及以上。

## 版面识别

在左侧选「完整排版」，或从「帮助」菜单试读图表样页。逐行原文按版面框显示图片。选择「导出 → Word (.docx)」可将原页插图、可编辑正文与表格保存为单一文件。结构化 Markdown 则把插图保存在独立目录。默认的「整页识别」用于日常快速读字。详细操作见 [使用说明](Resources/使用说明.txt)。

本地版本以社区移植版 1.2.0 为基础，应用前端版本为 1.1.0，构建号 6。识别模型、词表和推理参数不变。顶部的「鸣谢」可查看作者、AI 协作与上游项目。底栏提供公众号图片和 GitHub 项目入口。版面与表格模型来源见 LAYOUT.md。

## 构建

从 Git 仓库构建时，请先按[上一级构建说明](../README.md)准备 ONNX Runtime 动态库和六个版面模型。使用 Apple 芯片 Mac 的原生终端及 Xcode 或 Command Line Tools，在 `Source` 目录执行：

    bash build.sh
    open ".build/cheese-ocr-v1.1.0-macOS-arm64.app"

建议先在 Apple 芯片 Mac 上执行 `bash test-frontend.sh`。此脚本在临时目录里编译并运行组件版本与 Word 导出合成测试，不联网、不启动应用、不加载模型。完整工程测试另见 `bash test.sh` 和 `bash test-layout.sh`。

运行和编译应用均不需要 Python。附加的 test-layout.sh 接口测试用到 Python 3 标准库。只有从 Paddle 原始权重重新转换模型才需要安装额外的 Python 软件包。

构建脚本校验已附的模型与推理库，生成图标，编译 Swift 和 C++，再给动态库和可执行应用添加本地临时签名。无需联网。该签名没有 Apple Developer ID 和公证，不能作为已公证的公开发行包。

## 命令行

    exe=".build/cheese-ocr-v1.1.0-macOS-arm64.app/Contents/MacOS/CheeseOCR"
    "$exe" --cli --help
    "$exe" --cli --mode layout -o example.docx Tests/LayoutSample.png
    "$exe" --cli --mode layout -o example.md Tests/LayoutSample.png
    "$exe" --cli --mode layout --keep-margins -o example.json Tests/LayoutSample.png
    "$exe" --cli --pages 1,2 -o sample.json "/path/to/your-document.pdf"
    "$exe" --cli --mode line .build/checks/samples/line.png

默认输出原始文字，-o 支持 .txt、.md、.docx、.pdf 和 .json。请为输出指定新文件名。界面和完整操作说明见 Resources/使用说明.txt。Tests/Fixtures.swift 生成原创的语言学测试样页。

Word 重排阅读顺序，并非原页的逐像素副本。无需安装 Office，导出器在本机生成 XML、原页 PNG 裁片，再用 macOS 的 `/usr/bin/zip` 封装。普通文字模式没有版面坐标时，Word 只输出文字。

--vision 在支持的系统和构建中启用 Vision 结构增强。JSON 的 layout 字段保留全部原始行 sourceText、版面顺序、隐藏状态、格内文字和坐标。格子的 row、col 均从 0 起算，rs、cs 分别是跨行、跨列数。JSON 仍然包含界面中过滤的页眉和页脚。

## 修改与许可

本移植版以 2026-12-28 的源码为基础，图文预览版于 2026-12-29 更新，非上游官方发行。本次发行的 Mac 应用自有部分采用《cheese-ocr Mac 版软件免费分发许可 1.0》，范围与例外见 [说明](Resources/Licenses/授权范围与第三方说明.md)。上游的 THIRD_PARTY.md、CONTRIBUTORS.md 和 UPSTREAM.md 是保留的原始文档，所述 Windows 组件并未全部移入 Mac 版。

- Sources/Engine.swift 和 Detector.swift 移植上游的识别、检测和方向推理，分别参考 cheese-ocr-V1/recognize.py 和 GPU源码与权重/app/ppsv3-tables/static_front.py。识别权重、检测与方向 ONNX 及词表未改动。保留 PaddlePaddle、PaddleOCR、Unicode 及模型许可。
- 栅格化和灰度转换由 Core Graphics 和 Swift 完成。检测框使用连通域、最小面积矩形、解析扩框与原图裁剪。使用较小的推理批次限制内存。未提供与 Windows 版逐像素或逐字符相同的保证。
- 自适应投影分行、原生文档导出、分栏和局部标音校正用于 Mac，校正规则默认关闭。阅读顺序与校正需要人工核对。
- Support/AppIcon.png 来自上游桌面工程，构建时转换为图标集。没有使用 Windows 安装包或 NVIDIA 运行库。
- Vendor/ORT 提供 [Microsoft ONNX Runtime v1.23.2](https://github.com/microsoft/onnxruntime/releases/tag/v1.23.2) 官方 osx-arm64 发行包的头文件和动态库。配套源码附件中的动态库取自本机已安装的 1.0.0 版，签名后字节与 1.0.0 构建产物一致，已按实际文件更新 Support/SHA256SUMS。原始 tgz 的发布摘要为 b4d513ab2b26f088c66891dbbc1408166708773d7cc4163de7bdca0e9bbb7856。库的 MIT 许可及第三方说明见 Resources/Licenses/ONNXRuntime-LICENSE.txt 与 ThirdPartyNotices.txt。
- 应用及模型按原样提供。分发时请遵守各自许可，保留许可、署名和变更记录。

## 运行时行为

命令行入口由独立的 Helpers/cheese-cli 提供，不启动 SwiftUI。图形程序启动、打开文件和提取已有的 PDF 文字层均不加载 ONNX。只有开始模型推理时才从应用自身的 Frameworks 目录加载运行库。如果 macOS 拒绝，当前进程会记住失败状态并终止本批识别，不会为后续页面重复请求。未添加任何绕过系统安全检查的设置。

组件检测默认仅手动，用户开启后每次启动检查一次。主入口连接失败时，可点「改用 GitHub API 重试」，通过 GitHub 的另一个地址读取同一份清单。程序不会自动切换地址。清单不包含草稿或单独存放的模型文件；稳定清单没有组件记录时，检测成功也不会提示升级。

## 分发

本应用的自拟许可不强制公开源代码，其他组件的独立义务不变。此版本默认采用本地临时签名，接收方可能会遇到 macOS 对来源未验证的提示。若要正式分发，应由发布者使用本人的 Developer ID Application 证书签名并完成 Apple 公证。
