# cheese-ocr-V1 · 文字行识别模型

**给一张已裁好、方向正确的单行图片，输出一行文字。** 不需要桌面程序或训练包。多行图片、扫描页和 PDF 请先检测、裁行、转正，或交给完整的 cheese-ocr 应用。

## 选择一种格式

| 使用场景 | 必需文件 | 说明 |
|---|---|---|
| 通用部署、CPU | [cheese-ocr-V1.onnx](./cheese-ocr-V1.onnx) + [dict.txt](./dict.txt) | ONNX 单文件内含完整网络和参数，22,253,532 字节，无外置权重。词表用于把编号还原成字符。 |
| NVIDIA GPU | [Paddle 图](./paddle/inference.json) + [Paddle 参数](./paddle/inference.pdiparams) + 同一词表 | 两个 Paddle 文件必须配套使用。另附[原图校验记录](./paddle/verified.json)。 |
| 继续开发 | [原始权重](https://github.com/Chunliang-Li/cheese-ocr/blob/v1.0.0/GPU源码与权重/app/ppsv3-tables/models/cheese-ocr-V1/cheese-ocr-V1.pdparams) 和 [网络源码](https://github.com/Chunliang-Li/cheese-ocr/tree/v1.0.0/GPU源码与权重) | 仅在重建可编辑网络时需要，不是静态图的运行前提。 |

两种默认导出都来自同一套第 4 轮 temporal 权重，单视图、FP32。原始权重 SHA-256：`af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449`。完整图、词表与参数的摘要和输入约定见 [model.json](./model.json)。

## 最小用法

[recognize.py](./recognize.py) 是独立调用示例。请保留模型目录结构，在该目录中使用 Python 3.11 或更高的兼容版本。两条命令任选其一；把路径换成自己的**单行**图，支持多张输入，每张按传入顺序输出一行。示例不改写图片，不读取训练数据。

```powershell
# CPU：需 numpy、opencv-python、onnxruntime，原程序使用 ONNX Runtime 1.32.0。
python -X utf8 recognize.py --device cpu "D:/images/line-01.png" "D:/images/line-02.png"

# GPU：需 numpy、opencv-python、paddlepaddle-gpu 3.4.0 和匹配的 CUDA / 驱动。
python -X utf8 recognize.py --device gpu "D:/images/line-01.png"
```

本目录不含 Python 和运行库。示例只加载所选后端，不会自动换设备。Windows 下的 Paddle 对非 ASCII 模型路径敏感，请先进入本模型目录；有问题时把整个模型目录放在纯英文路径。若只用一个后端，可以不复制另一个后端的图文件；示例还需本目录的 `model.json`。

## 输入与输出约定

1. 输入为已转正的 BGR 行图。转灰度，再复制为 3 个相同通道。极宽的行若有明显竖向空栏，示例按原实现分段识别、按次序用空格连接。
2. 设原图尺寸为 `h × w`。从 `320 / 640 / 960 / 1280 / 1600 / 1920` 中选能容纳 `48 × w / h` 的最小宽度 W，超长时取 1920。双线性缩放为高 48、宽 `min(W, max(1, ceil(48 × w / h)))`。
3. 输入是连续的 FP32 张量 `[B, 3, 48, W]`。像素归一化为 `x / 127.5 - 1`，**右侧补归一化后的 0**。只把同宽图放在同一批。
4. 两种默认静态图已内置逐帧取最大值，返回 `[B, W/8]` **整数编号**，不是概率、置信度或 logits。不要再做 argmax、softmax，也不要直接套默认 PaddleOCR 后处理。
5. 按 UTF-8（允许 BOM）读词表，只按 LF 拆行，去掉对应 CR 和末尾的换行，不要 strip、排序、去重或重做 Unicode 规范化。编号 0 是 CTC blank，1–19,648 按词表原序，19,649 是额外空格，共 19,650 类。
6. 先折叠相邻相同编号，再去掉 blank；blank 分隔的相同字符仍输出两次。保留组合附标与调号，示例不做拼写修正或整字替换。

Paddle 图参考设置：GPU 0、FP32、新 IR 与新执行器、关闭 MKL-DNN、识别图优化等级 0。该设置只针对读字图。没有检测、方向、版面或表格模型，也不包含优化器。

## 可选：取得每帧的完整概率

如果要研究候选字，另附 [Paddle 全概率图](./paddle/probabilities.json)。它与默认图使用**字节完全相同**的 [inference.pdiparams](./paddle/inference.pdiparams)，所以只存一份参数。按原导出清单核对了图与参数，未重新推理。此图不是桌面默认后端，也不属于 `paddle/verified.json` 中的默认编号图；其摘要另列在 `model.json`。

在本目录用 `paddle.inference.Config("paddle/probabilities.json", "paddle/inference.pdiparams")` 显式指定两份文件。输入同上，输出为 FP32 `[B, T, 19650]` 的逐帧 softmax 概率；**仅此图**需要先 `probs.argmax(axis=-1)` 再做 CTC 折叠。不要把逐帧最大值当作已校准的整行置信度。它占用的内存更大，适合小批量分析。随附的命令行示例只使用默认编号图。

## 既有文字行识别结果

第 4 轮原权重，单视图、CTC 贪心解码。独立留出 **5,263 张已裁文字行、31,743 个计分字符**，不经过整页检测、方向、版面和表格流程，也不按桌面打包版本计分。下表来自既有验收记录，不是本次重新跑分。

| 字符类别 | 参考数 | 编辑次数 | 识别率（1 − CER） |
|:--|--:|--:|--:|
| 全体计分字符 | 31,743 | 524 | **98.35%** |
| 汉字 | 13,707 | 156 | **98.86%** |
| 调号（含上下标数字） | 4,461 | 149 | **96.66%** |
| IPA 专用字符 | 3,354 | 122 | **96.36%** |
| 基字与附标配对 | 352 | 33 | **90.63%** |

准确率 = 1 −（替换 + 删除 + 插入）/ 参考单位数。逐行比较，先做 Unicode NFC、忽略空白、只折叠宽窄标点。各类分别抽出子序列再计算编辑距离，附标按分解后的基字与每个组合标记配对。各行分母不相加，不能从差额反推普通拉丁字母、普通数字和标点的独立准确率。

按完整的“基字＋整组附标”对齐、不额外扣插入时，命中 331/352（94.03%），其中短音 ă 为 146/158（92.41%）。这与上表计入插删的附标配对识别率口径不同。真书行中有 954 行的附标参考仍待复核，结果只代表该留出集。

## 许可与核实范围

独立识别模型及其示例中作者有权授权的部分采用 [Apache-2.0](./LICENSE)。[licenses](./licenses/) 保留上游、PaddleOCR 和 Unicode 声明。该授权不包括训练数据、第三方素材或整个桌面应用。此次按源文件摘要整理，未重新执行示例或评测。
