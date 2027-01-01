# cheeseocrV1.1 · 模型对照

本表描述训练包与推理包的对应关系，不是当前目录的文件列表。实际随包文件以 [SHA256SUMS](SHA256SUMS) 为准。完整的图哈希、来源哈希、接口、冻结记录及参考脚本见 [sources.json](sources.json)。

## 可核实的训练权重

| 用途 | 原始训练权重 | 推理图 | 原始参数缓冲区 |
| --- | --- | --- | ---: |
| 正文识别基座 | `app/ppsv3-tables/models/cheese-ocr-V1/cheese-ocr-V1.pdparams` | `encoder46.onnx`、`stair49.onnx`、`rec.onnx`、`base-top.onnx`、`stair-top.onnx` | 342 |
| 单元格识别 | `output/ling45/cell.pdparams` | `cell.onnx` | 42 |
| 残差纠错 | `output/ling46/round2/residual.pdparams` | `residual.onnx` | 40 |
| 细节分类 | `output/ling46/detail/detail.pdparams` | `detail.onnx` | 32 |
| 符号复核 | `output/ling47/symbol/symbol.pdparams` | `symbol.onnx` | 27 |
| 音标分支 C | `output/ling44/phon.pdparams` | `phon44.onnx` | 47 |

## 有推理图、缺原始检查点的 10 个子网

以下原文件名仅用于追溯，不是可用文件。图内来源摘要与相应冻结记录一致；未把任何其他轮次当作这些原始参数。

| 推理图 | 用途 | 原参数路径（未附） | 训练参考 |
| --- | --- | --- | --- |
| `apex.onnx` | 上部附标复核 | `output/ling24/apex.pdparams` | `ppsv3-tables/ling24/train24.py` |
| `boundary.onnx` | 边界复核 | `output/ling22/boundary.pdparams` | `ppsv3-tables/ling22/train22.py` |
| `han.onnx` | 汉字特征编码 | `output/ling21/weights/han.pdparams` | `ppsv3-tables/ling21/han21.py` |
| `local.onnx` | 局部调号分类 | `output/ling21/weights/local/best1.pdparams` | `ppsv3-tables/ling21/local21.py` |
| `margin.onnx` | 边缘附标复核 | `output/ling25/margin.pdparams` | `ppsv3-tables/ling25/train25.py` |
| `phon21.onnx` | 基础音标分支 | `output/ling21/weights/phon.pdparams` | `ppsv3-tables/ling21/phon21.py` |
| `phon36.onnx` | 音标分支 A | `output/ling36/phon.pdparams` | `ppsv3-tables/ling34/fit36.py`、`ppsv3-tables/ling34/fit34.py` |
| `phon40.onnx` | 音标分支 B | `output/ling40/phon.pdparams` | `ppsv3-tables/ling37/train40.py`、`ppsv3-tables/ling37/fit37.py` |
| `shape.onnx` | 近形复核 | `output/ling23/shape.pdparams` | `ppsv3-tables/ling22/train23.py` |
| `side.onnx` | 侧位复核 | `output/ling22b/side.pdparams` | `ppsv3-tables/ling22/train22b.py` |

这些图都位于 `app/ppsv3-tables/static_cpu/ling45/` 下。其中 `phon40.onnx` 仍参加音标复核和多分支解码；该图指向第 7 轮原参数，保留此图不代表分发早期过程版。

## 其他模型

- `index.onnx` 由汉字模板特征库导出。它与 `han.onnx`、`cell.onnx` 配合，不是独立的识别主干。
- `det.onnx` 和 `cls.onnx` 是上游转换图，分别用于检测和行方向。上游原参数指纹仅用于识别来源，不作为本项目训练检查点。

| 推理参数路径 | 用途 |
| --- | --- |
| `app/ppsv3-tables/ling51/speck53.npz` | 噪点分类树 |
| `app/ppsv3-tables/ling51/forest54b.npz` | 抗污复核树 |
| `app/ppsv3-tables/visual59/square59.npz` | 方形区域分类树 |
| `app/ppsv3-tables/visual59/print/square59.npz` | 印刷区域分类树 |
| `overlay/asp67.npz` | 送气符号复核树 |
| `overlay/star67.npz` | 星号复核网络 |
| `overlay/tail67.npz` | 末尾调值复核网络 |
| `overlay/pinyin67.npz` | 拼音附标特征库 |

## 来源证据怎么读

每张图的 `graph_sha256` 是推理图自身指纹。若有 `source_sha256`，它是图内元数据所指向的原参数或模板的指纹，并非推理图哈希。对照表使用正式应用与训练工程各自的相对路径。

- `training_checkpoint`：训练包包含可核验的原始参数；`embedding_bank`：训练包包含对应的数值模板。
- `checkpoint_missing`：只有正式推理图和对应原参数摘要；`upstream_inference`：上游推理参数转换图。
- `source_references` 是源工程定位信息。证据 `file_and_record` 表示脚本与原记录哈希一致，`file_reference` 表示核过脚本文件但原记录没有同名摘要，`record_only` 表示仅有冻结记录中的文件摘要。此处未附训练脚本、完整冻结日志或数据。
