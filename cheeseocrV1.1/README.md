# cheeseocrV1.1 · 识别模型

对应 cheese-ocr v1.2.0。要直接识别文档，请用完整 CPU 或 GPU 包，无须再解压权重。

| 目的 | 文件和说明 |
|---|---|
| 查看或集成推理流程 | [推理权重](inference/README.md)：21 张 CPU 图、2 张额外显卡图、8 项辅助参数及配套字典。 |
| 查看原始训练参数 | [训练权重](training/README.md)：V1 底座与 5 个辅助检查点，另有一个检索模板索引。 |
| 查每个模型的来源、用途与缺项 | [训练与推理对应表](training/MODEL_MAP.md) · [完整来源](training/sources.json) |

**不能只用单个 ONNX 文件还原整条链路。** 新版加载原底座及扩展字母表、细分类、光学特征、抗污及符号复核。内部路径和原始哈希保持不变。早期十个子网未取得原训练检查点，保留其生产推理图和对应来源摘要。此处不含样本、标注、优化器状态或完整续训工程。

## 校验或试读单张行图

独立校验使用 Python 3.11+。若要读图，需要匹配的 Windows 解压版：在本目录运行，按实际路径指定 CPU 或 GPU 的完整根目录，且只对可信来源的安装包执行。自制行图应为普通横排文字，不要传整页。

```powershell
python -I -B recognize.py --check
..\CPU\app\ppsv3-env\python.exe -I -B -X utf8 recognize.py --runtime ..\CPU --device cpu "行图.png"
..\GPU\app\ppsv3-env\python.exe -I -B -X utf8 recognize.py --runtime ..\GPU --device gpu:0 "行图.png"
```

示例程序先比对独立权重与实际部署的图、辅助参数和字典，再用正式运行引擎输出行文字与默认视觉复核后的结果，不写入文件。指定显卡不可用时示例会退出，不把回退当成显卡结果。正式桌面可自动回退。原始底座的编程加载入口在同级源码目录的 `load_weights.py`。

[原模型与新增组件许可范围](inference/NOTICE.md) · [训练材料说明](training/NOTICE.md)

本版可独立授权的新增自研模型、权重及工具适用[《cheese-ocr 软件免费分发许可 1.0》](LICENSE)。原有 V1 底座及上游组件各按原授权。
