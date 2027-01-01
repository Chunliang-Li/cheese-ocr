# cheeseocrV1.1 · 来源和许可范围

本包仅整理 06 CPU 与 08 GPU 识别流程采用的模型资料。保留原始权重和模型指纹，新增说明、对照和校验清单；未随包取得训练样本、第三方素材或完整应用的再授权。

## 原有识别基座

项目原有独立 `cheese-ocr-V1` 基座来自 [PP-OCRv6_small_rec](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec)，在原有识别结构上扩充字符类别、微调并加入时序头。原仓库 `UPSTREAM.md`、`THIRD_PARTY.md`、独立模型 `LICENSE` 和发布说明对作者有权授权的该基座部分采用 [Apache License 2.0](licenses/LICENSE-cheese-ocr-V1-Apache-2.0.txt)。基座原始参数 SHA-256 为 `af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449`。在此沿用原有声明，不更改版权和原授权范围。

## 上游组件

- 文字行检测与方向图分别转换自 [PP-OCRv6_small_det](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det) 与 [PP-LCNet_x1_0_textline_ori](https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_textline_ori)。ONNX 是转换结果，并非官方 Paddle 权重的原始字节。上游参数指纹另见 `sources.json`。
- 上游框架、字表和其他第三方组件各自保留原有版权与许可。附 [上游许可](licenses/LICENSE-upstream.txt)、[PaddleOCR 声明](licenses/LICENSE-PaddleOCR.txt)、[Unicode 声明](licenses/LICENSE-UNICODE.txt)。涉及的项目包括 [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)、[PaddlePaddle](https://github.com/PaddlePaddle/Paddle) 与 [PaddleX](https://github.com/PaddlePaddle/PaddleX)。上游项目未因此为本次集成背书。

## cheeseocrV1.1 新增自研部分

本版由 Chunliang-Li 有权独立授权的新增自研部分采用[《cheese-ocr 软件免费分发许可 1.0》](LICENSE)，包括新增纠错子网、可独立授权的训练检查点和推理参数、辅助分类器、特征库、索引、适配与配置。可以使用模型提供收费识别等服务，但不能按本许可对模型副本本身收费分发。分享和修改版须附带许可、标明来源与变更，并遵守相同方式共享等要求。

V1 原有底座、上游检测和方向模型、字表及其他既有材料不因此改授。对包含原参数的转换图或混合文件，自拟许可只涉及可单独授权的新增部分，原有 Apache-2.0 等许可和声明继续有效。训练数据、字体、图像及第三方运行库不因随包提供而额外授权。依法须按其他许可提供的部分不受本自拟许可限制。
