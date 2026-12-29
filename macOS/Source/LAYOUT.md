# 完整排版开发说明 · cheese-ocr v1.1.0（基于社区移植版 1.2.0）

## 模型与执行路径

Mac 版在原有文本检测、文本行方向和 Cheese 识别的基础上增加以下六个模型。所有推理都在 Apple Silicon CPU 本地执行，图像通过 Core Graphics 解码，Swift 和 C++ 组织推理与校对数据。选择「完整排版」或命令行 --mode layout 启用。

| 模型 | 用途 |
| --- | --- |
| PP-DocLayout-L | 定位标题、正文、图表、脚注等区域 |
| PP-LCNet_x1_0_table_cls | 在检测到的表格区域区分有线表和无线表 |
| RT-DETR-L_wired_table_cell_det | 检测有线表的单元格 |
| RT-DETR-L_wireless_table_cell_det | 检测无线表的单元格 |
| SLANeXt_wired | 解析有线表的行列结构和合并关系 |
| SLANeXt_wireless | 解析无线表的行列结构和合并关系 |

FullLayout.swift 结合整页模型与图像线段、投影、文字框产生候选区域。每张表按分类结果选择对应的一组结构和检测模型。切换类型时替换同类会话，每页结束释放大型表格模型。FullSession.swift 在首次加载权重时检查 SHA-256。LayoutDetr.swift、LayoutSlanet.swift 完成张量预处理与解码。LayoutBridge.cpp 校验位置与结构，优先使用通过校验的模型网格，再由 Cheese 逐格读取。模型网格不可靠时保留可验证的几何网格或原行，界面提示核对。无表页无需启动表格模型。

命令行导出 JSON 后，pages[].layout.modelsUsed 记录调用过的模型，modelRegions 为区域输出，modelTables 记录表型、置信度、行列、检测格数、预测格数。applied 为 true 表示该模型网格已用于结果。单元格的 rs 与 cs 记录行列跨度。Markdown 导出合并表时使用 HTML，插图保存在旁边的文件夹。构建时若系统 SDK 支持，可在 macOS 26 及以上选用 Vision 辅助，默认关闭。

## 来源与转换

上游 [cheese-ocr](https://github.com/Chunliang-Li/cheese-ocr/tree/f0b567e7576d406dfcfec6472cfcb9839d011df3) 的 GPU源码与权重/runtime-files.json 提供了校验基准。Support/ModelTools/models-v1.json 摘录了六套模型的 18 个文件的大小和 SHA-256。原始参数、计算图、配置共 1,128,268,194 字节。Configs 保留各模型的预处理与标签配置。PaddleOCR 许可见 Resources/Licenses/LICENSE-PaddleOCR.txt。

将 Paddle 官方推理包转换为 FP32 ONNX，opset 17。Paddle2ONNX 2.1.0 导出的两张 SLANeXt 图存在 Loop 维数不兼容，fix_loop.py 将循环条件恢复到标量并校正临时状态的形状信息。未量化或替换训练参数。在 Tests/Samples 的有线表、无线表两张裁图上，原 Paddle 与转换后 ONNX 的逐步类别分别 66/66、56/56 一致，含结束标记及尾部空白步。这项测试只覆盖这两张图的结构模型。

普通构建直接复用压缩包内的模型，无需下载。只有希望自行转换模型的开发者，才需要在尚未回填大型 ONNX 文件的独立 Source 副本中，使用 Python 3.12 的虚拟环境并联网执行以下命令。

    python3.12 -m venv .conversion
    source .conversion/bin/activate
    python3 -m pip install paddlepaddle==3.3.1 paddle2onnx==2.1.0 onnx==1.17.0 numpy==1.26.4 protobuf==5.29.5
    bash Support/ModelTools/regenerate.sh
    ./build.sh
    ./test.sh

转换脚本逐个验证原始文件并生成新的摘要清单。工具版本或计算图序列化方式可能影响导出文件摘要。直接从同级应用构建时使用原始随包摘要。

## 测试与限制

- ./test.sh 检查文档、目录、行框、标音、CLI、版面与表格模型。Tests/FullTests.sh 直接用 PNG 测试两种表型、模型调用、模型网格采纳、合并格和 HTML 导出。
- ./test-layout.sh 检查 C++ 版面引擎、Swift 桥接、编辑后导出与回退行为。接口测试使用 Python 3 标准库。
- Tests/LayoutSample.png 是原创中文双栏样页，Tests/Samples 中另有有线表、无线表和预期结果。应用推理时只读取图片。
- 适于横排印刷文字。复杂绕排、竖排、侧注、严重倾斜、跨页续表、稀疏无框表仍需人工校对。插图检测可能遗漏小图标或满页图片。公式只标记区域，不生成 LaTeX。
- 单页最长边限制 8192 像素，面积最多 1805 万像素。在 8 GB 内存的 Mac 上可先按 200 DPI 处理一页。Mac 端使用独立预处理、后处理和阅读顺序算法，实际识别结果可能与 Windows 版不同。
