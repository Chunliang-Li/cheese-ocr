# cheese-ocr v1.2.0 · 软件许可与第三方声明

项目：[Chunliang-Li/cheese-ocr](https://github.com/Chunliang-Li/cheese-ocr)。2027-01-01，构建 8。本次更新了帮助菜单、版权信息和分项授权说明，不更改识别参数。

## Mac 组合程序

本项目基于社区 macOS 移植。Mac 前端、命令行与原生排版桥接程序组成的受保护整体及相应源码，按 [GNU AGPL 第 3 版](LICENSE) 提供。`Grid.hpp`、`Reading.hpp`、`Figures.hpp` 和 `TableMarkdown.hpp` 沿用原有 AGPL-3.0-only 声明和代码。本版不以自拟许可限制上述程序或源码的使用、修改、收费或免费分发。请履行 AGPL 对署名、变更、对应源码和网络交互等的适用要求。

## 自研模型与其他独立材料

独立提供、权利明确的 cheeseocrV1.1 自研新增模型、权重及辅助分类器等，适用 [《cheese-ocr 软件免费分发许可 1.0》](CheeseOCR-Free-Distribution-1.0.txt)。可使用这些材料提供收费识别服务，不可依此许可把材料本身收费分发。该约定不限制 AGPL 赋予的权利；如某一部分依法须随组合程序按 AGPL 提供，以 AGPL 为准。原有 V1 底座及上游内容的既有授权不变。

## 修改及来源

- 新版变更包括：识别模型组合、CPU 子进程与管道、轻量版面和无框表格、原生调用、复核提示、组件标识、构建校验、合成测试和用户说明。旧版运行库、布局模型和已编译应用未作为新程序复用。
- 独立原识别底座中作者已明确授权的部分参阅 [Apache-2.0](Cheese-model-LICENSE.txt)。组合识别器对外名称为 cheeseocrV1.1；不从旧版许可推定新增校正器、辅助模型、训练材料、第三方素材均已获得相同授权。公开分发前由发布者逐项核实权属及适用条件。
- 保留 [PaddleOCR](LICENSE-PaddleOCR.txt)、[上游许可](LICENSE-upstream.txt)、[Unicode](LICENSE-UNICODE.txt)、[ONNX Runtime](ONNXRuntime-LICENSE.txt) 和各第三方原声明。原始 [UPSTREAM](UPSTREAM.md)、[THIRD_PARTY](THIRD_PARTY.md) 与 [CONTRIBUTORS](CONTRIBUTORS.md) 作为历史来源保留；其中的旧名称、Windows 路径和旧版链接并非此 Mac 工程的安装或运行说明。
- 离线依赖原始许可包含在随附 wheel 内。构建时从实际安装的 CPython 及校验过的 wheel 收集声明至应用资源的 `Licenses/Runtime/`。名称、商标、公众号图和其他素材相关权利归各自权利人。
- 识别与排版可能有误，专业文献应人工核对。此处未完成 Apple Developer ID 签名或公证。
