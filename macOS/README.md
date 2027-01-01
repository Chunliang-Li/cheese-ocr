# cheese-ocr 1.2.0 · Apple 芯片 Mac 构建源码

**这是源码包，不是已经编译的 `.app`。** 应用与引擎 1.2.0，识别模型 **cheeseocrV1.1**。包含识别权重、轻量版面处理、Swift 与 C++ 源码、Python 后端及 13 份离线构建依赖。无需下载旧版应用、拼接旧源码或另外准备布局权重。

本次为构建 8。Mac 组合程序及对应源码按 [GNU AGPL 第 3 版](Source/LICENSE) 提供。可独立授权的自研模型等材料适用[《cheese-ocr 软件免费分发许可 1.0》](Source/Resources/Licenses/CheeseOCR-Free-Distribution-1.0.txt)，不限制 AGPL 及上游授予的权利。详细范围见[分项说明](Source/Resources/Licenses/Mac-说明.md)。

## 编译前先确认

- Apple 芯片 Mac，**macOS 15.0 及以上**，原生 arm64 终端。旧版的 macOS 13.4 要求不适用于本包：随附 OpenCV 要求 15.0，ONNX Runtime 要求 14.0。Intel Mac 和通过 Rosetta 启动的终端不适用。
- 已安装 Xcode Command Line Tools（macOS SDK 15+），运行 `xcode-select -p` 检查。若未安装，先执行 `xcode-select --install` 并完成系统提示。
- 安装 [Python 官方 macOS 安装包](https://www.python.org/downloads/macos/)中的 **CPython 3.11 universal2**，需包含 `venv`、`ensurepip`、`pip` 和 `setuptools`（≥42）。用 3.12、3.13 或 Xcode 附带的其他版本不能套用这套 wheel。构建脚本优先识别 python.org 的 3.11，也可 `export PYTHON=/实际路径/python3.11`。
- 以上系统工具和 Python 本体不随源码分发。准备好后，构建与测试无需联网，不改系统 Python；应用内的识别进程会独立打包。建议使用本机可写目录，预留 4 GB 空间，不要在云盘同步目录中编译。

## 从压缩包到本地应用

将 `cheese-ocr-v1.2.0-macOS-arm64-source.zip` 与对应的 `.sha256` 文件放进“下载”。在终端运行以下命令，创建新的临时构建目录，不会覆盖既有成品。

```bash
cd "$HOME/Downloads" &&
shasum -a 256 -c cheese-ocr-v1.2.0-macOS-arm64-source.zip.sha256 &&
work=$(mktemp -d "$HOME/CheeseBuild.XXXXXXXX") &&
ditto -x -k cheese-ocr-v1.2.0-macOS-arm64-source.zip "$work" &&
cd "$work/cheese-ocr-v1.2.0-macOS-arm64/Source" &&
bash check.sh &&
bash build.sh &&
open -R ".build/cheese-ocr-v1.2.0-macOS-arm64.app"
```

若已解压，直接进入解压后的 `Source` 目录，运行 `bash check.sh && bash build.sh`。构建先校验版本、源码、模型和依赖，再测试原始后端、冻结后的识别程序、C++ 版面及 Swift 界面组件。任何必要步骤失败都会停止，不会用旧应用替代。若 Finder 曾生成额外文件，请在新的本地目录中重新解压，不要绕过校验。

## 交付前检查

1. 在刚才的 `Source` 目录运行 `bash test.sh`。
2. 在访达打开生成的 `.app`，点「试读两页示例」和「试读图表样页」。核对页码、可编辑表格、插图、Word 导出与取消后重新识别。参阅[使用说明](Source/Resources/使用说明.txt)。
3. 核对无误后运行 `bash package-release.sh`，它会在 `.build/release.*` 新目录生成应用 ZIP 和 SHA-256，并解压复验。请勿把这个源码压缩包改名作为应用包。

默认是本机 ad hoc 临时签名，并非 Developer ID 签名或 Apple 公证。系统可能阻止来源未验证的应用；请先核实来源，不要关闭系统安全检查。对外分发前应由发布者复核授权、签名状态并提供对应源码。脚本不访问账户、不上传或触发外部构建。

## 当前验证边界

在 Windows 上已验证组合识别器的合成单行、整页、轻量版面、双向管道与表格提示，已编译测试可移植 C++ 版面部分，并检查离线依赖的架构和摘要。此包仅供重新编译，已经打包的应用另行提供。Mac 原生构建的版本、自动测试和签名情况以对应应用的构建记录为准；自动测试不代替人工 GUI 验收，也不是 Apple 公证。参阅[开发与复验说明](Source/README.md)及[许可和变更说明](Source/Resources/Licenses/Mac-说明.md)。
