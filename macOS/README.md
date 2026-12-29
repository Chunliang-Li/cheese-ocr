# cheese-ocr v1.1.0 · macOS arm64

**Apple 芯片 Mac，macOS 13.4 或以上。** 本目录为 v1.1.0（构建 6）的原生 Swift 和 C++ 源码。应用包请以 [Releases](https://github.com/Chunliang-Li/cheese-ocr/releases) 已公开的版本为准。完整应用自带模型和运行库，不需另装 Python 或 Office。感谢 **Sumyez** 帮忙编译。

## 软件许可

本次发行的 Mac 应用自有部分采用[软件免费分发许可 1.0](LICENSE)。可以免费分享和修改，也可以使用软件开展收费识别、整理与校对工作。按本许可取得的软件不得付费转卖、收费下载、设为付费会员专享，或与收费商品、服务捆绑销售。分享时请按许可保留署名、正文与变更记录。

[授权范围与第三方说明](Source/Resources/Licenses/授权范围与第三方说明.md) · [贡献者](Source/Resources/Licenses/CONTRIBUTORS.md) · [使用说明](Source/Resources/使用说明.txt)。独立模型及第三方代码、运行库、素材的既有许可不变；本许可不撤销既往取得的任何有效授权。

## 从源码构建

在 Apple 芯片 Mac 上安装 Xcode 或 Command Line Tools，并使用原生终端。仅运行 `bash Source/test-frontend.sh` 时，无需模型、应用包或动态库。

### 运行库和模型

Git 仓库保留 ONNX Runtime 头文件、许可、文字识别、检测和方向模型，不提交预编译动态库、应用包或样例 PDF。完整构建还需要两类文件，摘要见 [Support/SHA256SUMS](Source/Support/SHA256SUMS)。

**1. ONNX Runtime。** 配套源码附件 `cheese-ocr-v1.1.0-macOS-arm64-r2-source.zip` 中含构建时使用的 arm64 动态库。取得该附件后，把 ZIP 放到本目录的上一级，在本目录执行以下命令提取并核验。该库的签名会影响文件摘要，请勿直接用重签后的应用包内文件替换。

```bash
archive="../cheese-ocr-v1.1.0-macOS-arm64-r2-source.zip"
printf '%s  %s\n' "d858c789508a3682d487e322b21d63bebb9415ca4824ad5f97b947b4ded3e5c5" "$archive" | shasum -a 256 -c - &&
  unzip -n -j "$archive" "cheese-ocr-v1.1.0-macOS-arm64-r2-source/Source/Vendor/ORT/lib/libonnxruntime.1.23.2.dylib" -d Source/Vendor/ORT/lib &&
  (cd Source && printf '%s\n' '7745dad2f02e2956791ca84a1fb226bc73bd88a53ecd8a2b2471da536c60a6d4  Vendor/ORT/lib/libonnxruntime.1.23.2.dylib' | shasum -a 256 -c -)
```

如需内置普通话示例，可以从同一源码附件还原 `Source/Resources/普通话与方言.pdf`，不影响其他文件的识别。

**2. 六份版面模型。** 可选以下任一种来源，不需要重复下载：

1. 将同版 `cheese-ocr-v1.1.0-macOS-arm64.app` 或历史 `cheese-ocr-v1.0.0-macOS-arm64-preview.2.app` 放在本目录，与 `Source` 并排；
2. 将 `CheeseOCR-v1.0.0-preview.2-macOS-arm64.zip` 或原始 `CheeseOCR-Mac-1.2.0-arm64.zip` 放在本目录的上一级，即与解压出的源码目录并排，无须解压模型包；
3. 按[版面模型说明](Source/LAYOUT.md)准备并校验 `Source/Resources/Models/Layout/` 下的模型。

### 测试与编译

从本说明所在目录执行：

```bash
bash Source/test-frontend.sh &&
bash build-mac.sh &&
open -R "Source/.build/cheese-ocr-v1.1.0-macOS-arm64.app"
```

验证后执行 `bash Source/package-release.sh`。脚本核对架构、构建号、许可证与签名，并在独立目录生成应用 ZIP 和校验值。默认是临时签名，不是 Developer ID 签名或 Apple 公证。

## 版本与来源

本版基于社区移植的 Swift、SwiftUI 与 C++ 工程。保留原有校对及导出功能、编译者加入的 SDK 探测和 Swift 6.4 Word 自测修复。前端版本取自应用的 Info.plist；引擎、文字识别模型和版面组件的版本仍为 1.0.0。

本次资源发行复用 Mac 上已编译的 64 位 ARM 程序，调整应用属性、许可与本地化资源并重新做临时签名，不是一次新的 Swift 编译。命令行帮助里的旧版本字符串及未命中本地化时的旧文字属于原二进制，系统与组件检测以应用属性为准。原始测试记录不代表本次重签版本通过 Mac 真机测试。

[开发说明](Source/README.md) · [模型与布局](Source/LAYOUT.md) · [依赖及许可](Source/Resources/Licenses/授权范围与第三方说明.md)
