# cheeseocrV1.1 · 底座与部署说明

当前发行使用 V1 原识别底座配合扩展字母表、细分类、局部校正、动态宽度与额外视觉复核。新增 20,901 类组合推理流程不是单个 V1 模型重命名。V1 的内部字典与元数据沿用原校验值。旧版的其余辅助模型、历史 Paddle 版面管线与附件不是本版的完整运行清单。

本版自研软件及新增模型的独立授权部分见[统一免费分发许可](LICENSE)；不替代任何上游、第三方或适用的 AGPL 条款。下文旧版前端许可仅作历史对照。

以下是历史来源说明，原版本的相对代码链接指向历史版本。

# 百度飞桨上游来源与本项目改动

Cheese-ocr-V1 基于百度飞桨开源生态开发。这里把**原版文件**、**转换或适配**和**重新训练的识别器**分开说明。标注用于注明来源，不代表百度官方团队参与此分支的维护或为其背书。

## 一、基础识别器与本项目权重

- **训练起点**：百度飞桨 [PP-OCRv6_small_rec](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec)（[官方模型卡原文](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec/raw/main/README.md)，Apache-2.0）。作者前言中的“PPv6-small”指这个识别器系列。
- **本项目微调**：沿用 PPLCNetV4、LightSVTR 和 CTC 识别路线，扩展字典和训练样本，增加了依据相邻帧修正部分字符分数的时序头。主干包含卷积网络，LightSVTR 编码器也使用注意力机制，并非纯卷积架构。
- **实际运行**：程序使用 Cheese-ocr-V1 单视图模型读出正文及表格文字，不把官方通用识别权重当成微调模型，也不调用 PaddleOCR-VL。上游识别器的官方权重不是这里的成品权重。
- **本项目权重**：[cheese-ocr-V1.pdparams](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/ppsv3-tables/models/cheese-ocr-V1/cheese-ocr-V1.pdparams)，SHA-256 为 `af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449`。这是第 4 轮完整权重。参见[识别结构配置](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/engine/rec.yml)、[时序头](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/ppsv3-tables/runtime_temporal.py)、[原权重加载器](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/load_weights.py) 与[独立模型接口](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/cheese-ocr-V1/README.md)。

## 二、直接使用的八套飞桨原版辅助模型

下表路径相对于解压后的 `CPU/` 或 `GPU/`。每套模型均核对了 `inference.json`、`inference.yml` 和 `inference.pdiparams`。两套版本的这 24 份文件都与本次查阅的 PaddlePaddle 官方模型仓库对象相符。单独的行识别模型包不包含这些辅助模块。

| 功能 | 飞桨官方模型卡 | 成品里的位置 |
|:--|:--|:--|
| 文字行检测 | [PP-OCRv6_small_det](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det) | `app/engine/models/det/` |
| 版面区域检测 | [PP-DocLayout-L](https://huggingface.co/PaddlePaddle/PP-DocLayout-L) | `app/ppsv3-tables/models/PP-DocLayout-L/` |
| 文字行朝向（0° / 180°） | [PP-LCNet_x1_0_textline_ori](https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_textline_ori) | `app/engine/models/cls/` |
| 有线 / 无线表分类 | [PP-LCNet_x1_0_table_cls](https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_table_cls) | `app/tables-experimental/models/PP-LCNet_x1_0_table_cls/` |
| 有线表结构 | [SLANeXt_wired](https://huggingface.co/PaddlePaddle/SLANeXt_wired) | `app/tables-experimental/models/SLANeXt_wired/` |
| 无线表结构 | [SLANeXt_wireless](https://huggingface.co/PaddlePaddle/SLANeXt_wireless) | `app/tables-experimental/models/SLANeXt_wireless/` |
| 有线表单元格检测 | [RT-DETR-L_wired_table_cell_det](https://huggingface.co/PaddlePaddle/RT-DETR-L_wired_table_cell_det) | `app/tables-experimental/models/RT-DETR-L_wired_table_cell_det/` |
| 无线表单元格检测 | [RT-DETR-L_wireless_table_cell_det](https://huggingface.co/PaddlePaddle/RT-DETR-L_wireless_table_cell_det) | `app/tables-experimental/models/RT-DETR-L_wireless_table_cell_det/` |

### 原始参数文件 SHA-256

下表数值对应 `inference.pdiparams`，不是整个 ZIP 的摘要。可用 PowerShell 的 `Get-FileHash -Algorithm SHA256` 独立检查。点击模型名可看飞桨官方文件目录；版本更新后应按摘要区分具体文件。

| 官方文件目录 | SHA-256 |
|:--|:--|
| [PP-OCRv6_small_det](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det/tree/main) | `5043d4ccc8d63402ccea8feefcee4db57077431a873e78d2191836a178a492da` |
| [PP-DocLayout-L](https://huggingface.co/PaddlePaddle/PP-DocLayout-L/tree/main) | `4df69115349e1e6215629d058e3bc7f087cad7a0d2776ef40c463daf73c38982` |
| [PP-LCNet_x1_0_textline_ori](https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_textline_ori/tree/main) | `0de2bcf996cf553e2b848dd7b1769dafffc6917b1ccdf55c1d8efe7909fbf743` |
| [PP-LCNet_x1_0_table_cls](https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_table_cls/tree/main) | `d0224afd9cfddf22da17407c6c78491baaa1f25922fbb312c9b0d2037c802db0` |
| [SLANeXt_wired](https://huggingface.co/PaddlePaddle/SLANeXt_wired/tree/main) | `ff0362a30f707fa7d27d8453c4396b992fca287377a42d01515bca6eeb3908f5` |
| [SLANeXt_wireless](https://huggingface.co/PaddlePaddle/SLANeXt_wireless/tree/main) | `6bf0568e24638491c75920954a92583d8c0d46aa76a2a635fb2fa666ffb618ff` |
| [RT-DETR-L_wired_table_cell_det](https://huggingface.co/PaddlePaddle/RT-DETR-L_wired_table_cell_det/tree/main) | `357321c2845f0a035e8d118622649685a3cdb89d28b09a64e45a5a3df7a9fedc` |
| [RT-DETR-L_wireless_table_cell_det](https://huggingface.co/PaddlePaddle/RT-DETR-L_wireless_table_cell_det/tree/main) | `c0f8c9ea07be8916ece73a8acf807bd21aed3ef11969b319c2dccb2406774c34` |

其中大文件比对官方 Git LFS 的 SHA-256，小文件按 Git blob 对象标识比对。文件相同不等于页面流程完全相同，程序还会选择设备、缩放检测图、裁取行图并做后处理。

## 三、原始代码、格式转换与应用集成

| 层次 | 来源与变化 |
|:--|:--|
| 原始 PaddleOCR 源码 | [ppocr.zip](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/engine/ppocr.zip) 里的 253 个 Python 文件与 [PaddleOCR 对应版本的 ppocr 目录](https://github.com/PaddlePaddle/PaddleOCR/tree/5cf92330404ea5860077b488557bdce2268e980e/ppocr) 的文件路径和 Git blob 标识逐一相同。未将压缩包之外的项目脚本计作上游原文件。 |
| 官方框架 | 使用 PaddlePaddle 3.4.0 和 PaddleX 3.8.0。完整版的阅读顺序、布局和表格管线基于 PP-StructureV3，参见 [pdf_pipeline.py](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/ppsv3-tables/pdf_pipeline.py) 与 [offline.py](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/ppsv3-tables/offline.py)。本项目替换文字识别器，接入共享模型、按需加载与本地运行逻辑。 |
| 转换和适配 | CPU 快速文字使用的 [det.onnx 和 cls.onnx](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/ppsv3-tables/static_cpu/) 从官方行检测和方向模型转换而来，不是官方 Paddle 文件的字节副本。[static_front.py](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/app/ppsv3-tables/static_front.py) 在 PaddleX 前后处理代码基础上适配。 |
| 本项目导出 | `rec.onnx`、独立 `cheese-ocr-V1.onnx` 和 [Paddle 识别静态图](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/cheese-ocr-V1/paddle/) 均来自本项目的微调权重。前两者是同一个模型文件的两个名称。 |
| 本地应用 | [Rust / Tauri 桌面端](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.1.0/GPU源码与权重/desktop/)、本机接口、快捷键、校对、导出、设备选择与打包整合由本项目完成，也使用了各自的开源依赖。 |

## 四、许可

[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)、[PaddleX](https://github.com/PaddlePaddle/PaddleX) 和 [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) 的上游代码许可证（[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE)、[PaddleX](https://github.com/PaddlePaddle/PaddleX/blob/develop/LICENSE)、[PaddlePaddle](https://github.com/PaddlePaddle/Paddle/blob/develop/LICENSE)）均为 Apache-2.0。上文链接的一个基础识别器与八个辅助模型，其官方模型卡也分别标明 `license: apache-2.0`。这不代表所有飞桨产品、第三方运行库或书籍材料都采用同一许可。

请保留上游版权、许可及修改声明。本版自有桌面前端使用[软件免费分发许可 1.0](./LICENSE-v1.1.0-Windows.txt)，原有引擎和文档组件中的 [AGPL-3.0](./LICENSE-engine-AGPL-3.0.txt) 部分不受该许可限制，[独立模型及其示例](./LICENSE-model-Apache-2.0.txt)中作者有权授权的部分沿用 Apache-2.0。详见[第三方说明](./THIRD_PARTY.md)。
