# cheese-ocr v1.1.0｜语言学 OCR

[Windows 源码](./GPU源码与权重/desktop/) · [Mac 源码](./macOS/) · [Windows 老用户更新教程](./docs/Windows-v1.0-to-v1.1.0.md) · [正式下载](https://github.com/Chunliang-Li/cheese-ocr/releases)

**这里是 v1.1.0 源码。** 可下载的程序以 [Releases 已公开的版本](https://github.com/Chunliang-Li/cheese-ocr/releases) 为准。请勿把 **Code → Download ZIP** 或 **Source code** 当成安装包。

- **Windows v1.0.0 老用户**：原 CPU 或 GPU 版能正常用，等 v1.1.0 出现在发布页后，只下约 **1.6 MB** 的 `cheese-ocr-v1.1.0-Windows-x64-frontend.zip`。[查看放置位置、检查版本及回退方法](./docs/Windows-v1.0-to-v1.1.0.md)。
- **Windows 首次安装**：v1.1.0 CPU 版只需一个 ZIP，GPU 版请下齐 `.7z.001`、`.7z.002`，放在同一目录，用 7-Zip 或 Bandizip **只解压 `.001`**。下方保留的双 ZIP 说明只适用于 v1.0.0。
- **Apple 芯片 Mac**：目标系统为 macOS 13.4 及以上。请看 [Mac 构建与使用说明](./macOS/README.md)，不适用 Windows 前端包。特别感谢 **Sumyez** 提供 Mac 编译帮助。

本版支持按原页位置校对，点击文字后逐行修改。「完整排版」可以保留插图，导出带正文、图片和表格的 Word 文档。新增鸣谢、关注作者和 Star 入口；检测更新通过 GitHub 查询，默认只手动检查，不自动安装。前端升级至 1.1.0，识别引擎、模型和版面组件的基线仍为 1.0.0。

## Cheese-ocr-V1 开源识别模型

Cheese-ocr-V1是基于百度PPv6-small训练得来的专用于语言学内容进行OCR识别的小模型。开发者本人并不懂模型训练，所以整个训练操作都由DeepSeek与GPT协助完成，开发者只为AI提供训练方向和问题解决方案。

经过本人投喂数据的训练，Cheese-ocr-V1在百度PPv6-small的基础上识别正确率得到了大幅提升。

| 字符类别 | 识别率 |
|:--|--:|
| 全部字符 | 98.35% |
| 汉字 | 98.86% |
| 调号（含上下标数字） | 96.66% |
| IPA 专用字符 | 96.36% |
| 基字与附标配对 | 90.63% |
| 方言汉字 | 97.17% |

在此，提醒广大语言学研究者，以上识别率看似很高，但是在面对一页动辄千来字的图书，实际体现下来错误是不少的。我们的识别模型参数量只有10M左右，受限于本人的设备，同时为了能够在本地运行，基础模型ppv6s采取的仍然是传统的光学识别方案，用卷积神经网络去做识别，而百度最新的VL-1.8采用的已经是Transformer，参数量也达到了0.9B，故而面对正常PDF，我们是远远不如的。这实在受制于本人的设备，RTX 2050显卡的4G显存不足以支持我训练更强更大的模型，在此致歉。

为后续有人愿意在此基础上训练语言学OCR模型的愿景，以及调用者的方便，我在此说明一些训练上的困难以及训练思路。

当下语言学领域OCR的难题是国际音标识别率过低，而且识别字符不正确。其实百度的VL-1.8已经有足够能力训练出对国际音标的高准确度，但是由于语言学学科过于冷门，同时国际音标的识别需求并不大，而且相对传统拉丁字母以及汉字，国际音标的识别难度偏大，故而对国际音标做优化训练是吃力不讨好的，这也导致了VL-1.8对国际音标的识别率不尽如人意。

训练国际音标识别能力，数据来源是个大问题。在训练初期，我首先是让AI生成国际音标基本字符的训练数据集，然后慢慢加带附加符号的数据集。在此一般不会遇到什么困难，进行一些训练，国际音标的基本识别正确率就会大幅提升。针对过拟合问题，本人采用通用方法，首先是训练数据集不能全用训练目标的专用数据集，在专用数据集之中加入大量的汉语训练文本，维持汉语文本识别准确性。针对已经产生的过拟合现象，需要再次训练汉语识别能力纠正回来。

关于调号的训练。在方言学领域，用五度制调号标记声调是很常见的，但是目前市面上没有任何一款OCR模型字典里存在调号符号。本人向模型字典里添加调号符号训练，效果仍然不佳。解决办法是考虑到调号符号针对双调、三调的显示实际上是一段折线，折线末尾是五度高度参考，于是按照起始点、曲折点、末尾点与右侧参考高度的相对位置读出调号信息，训练以后调号准确率大幅提升。

关于语言学用字的训练。国内语言学领域，需要大量用到国际音标的主要是方言学领域，于是训练OCR模型不得不考虑方言用字，本人参考《全国汉语方言用字总表》，将其中字形纳入字典，并进行了训练。

关于真书材料的训练：除了生成数据集以外，训练必须要有真书材料，才能让模型识别准确率更上一层楼。感谢“中国少数民族语言参考语法”系列丛书的作者，我将这套丛书的部分书籍进行了处理，转化为了真书训练数据集。同样在数据集中的还有林焘、王理嘉老师的《语音学教程》。这些材料一部分利用了成熟的OCR模型进行识别，然后由本人校对大错误，最后生成了数据集，一部分由Google Gemini自行识别并生成数据集，然后由本人进行校对处理。

关于前处理：本人投喂给模型的训练图片几乎全是灰度图。有些 PDF 虽然看上去是黑白的，书页图像却是按彩色格式保存的。直接识别这类 PDF 时，部分书籍的识别率会大幅下降。为了避免这种情况，我们在进行 OCR 识别前，将送入识别模型的所有文字行图片统一转为灰度图。

关于后处理：语言学书籍的标音有一些特点。比如，夹在国际音标之间的数字一般是表示声调的上标数字，形似冒号“：”的符号往往是国际音标中的长音符号“ː”。我们也针对这类材料做了后处理优化，尽量保留原有的上标调号和组合附标。

---

## 源码和下载内容

本仓库提供两端桌面应用源码、识别引擎、识别器原始权重和可独立调用的文字行模型。Windows CPU、GPU 和 Mac 共用同一套文字识别权重。

### 代码仓库里的文件

| 组成 | 位置 | 包含什么 |
|:--|:--|:--|
| Windows 源码 | [GPU源码与权重/desktop](./GPU源码与权重/desktop/) | Rust / Tauri 工程，含窗口、文件队列、截图、校对与导出界面、图标、构建配置和依赖版本锁定文件。 |
| Mac 源码 | [macOS](./macOS/) | Swift、SwiftUI、C++ 桥接、测试和构建脚本。原生 Apple 芯片版本，不依赖 Windows 运行环境。 |
| 识别引擎 | [app/engine](./GPU源码与权重/app/engine/) | 网络配置 `rec.yml`、模型构建与 CTC 解码、行图预处理、文字检测与方向模型，以及保留原始结构的上游 `ppocr.zip` 源码。 |
| 应用与文档处理 | [app/ppsv3-tables](./GPU源码与权重/app/ppsv3-tables/) · [命令行](./GPU源码与权重/app/ocr.py) · [本机 API](./GPU源码与权重/app/本机API.md) | CPU / GPU 推理、设备切换、PDF 与电子书处理、排版和表格、结果导出及本机接口。目录名虽带 GPU，源码同时包含 CPU 后端。 |
| 原始权重与网络结构 | [模型目录](./GPU源码与权重/app/ppsv3-tables/models/cheese-ocr-V1/) · [时序头](./GPU源码与权重/app/ppsv3-tables/runtime_temporal.py) · [加载器](./GPU源码与权重/load_weights.py) | `cheese-ocr-V1.pdparams` 含完整基座与时序头，并非增量补丁。随附原序词表 `dict.txt` 和模型配置 `model.json`，供研究和二次开发。 |
| 独立识别模型 | [cheese-ocr-V1](./cheese-ocr-V1/) | `cheese-ocr-V1.onnx` 是包含参数的单文件模型；`paddle/` 内有默认编号图、全概率图和共用参数。还提供专用词表、输入输出配置、摘要和 `recognize.py` 双后端示例。 |
| 开发环境装配 | [prepare_runtime.py](./GPU源码与权重/prepare_runtime.py) · [runtime-files.json](./GPU源码与权重/runtime-files.json) | 按清单从完整 GPU 包提取配套运行库及版面、表格模型，在新目录装配开发版，无需接触训练材料。 |
| 文档与许可 | [首版 CPU 指南](./docs/CPU.md) · [首版 GPU 指南](./docs/GPU.md) · [贡献者](./CONTRIBUTORS.md) · [授权范围](./LICENSE) · [模型许可](./cheese-ocr-V1/LICENSE) · [第三方声明](./THIRD_PARTY.md) | 使用、开发、授权范围和上游来源。 |

### v1.0.0 首版附件（历史下载）

- **CPU 版（1 个 ZIP）**：`CPU/cheese-ocr.exe`、`app/`、使用说明和许可。内置 CPU 运行环境、识别模型、检测与方向组件、完整排版及有线表和无线表模型。
- **GPU 版（2 个 ZIP 合成 1 套程序）**：第 1 包包含程序入口、模型、文档处理组件及部分运行库，第 2 包补齐 Paddle 和 cuBLAS 组件。合并后在同一个 `GPU/` 内运行，支持 NVIDIA GPU 加速与 CPU 回退。
- **独立模型（1 个 ZIP）**：把上面的 `cheese-ocr-V1/` 单独打包。无需安装桌面程序，但需要自己的推理环境。
- **`SHA256SUMS.txt`**：四个 ZIP 的 SHA-256 校验值。GitHub 自动生成的 `Source code` 另为本版本仓库快照，不是桌面程序。

**未公开**：训练数据集、真书裁图、原书、转写标注及私人运行记录。开放的原始权重可用于继续研究，但本仓库不是包含全部历史数据和训练环境的一键重训包。

## 哪些是百度飞桨原版，哪些是本项目的工作？

感谢**百度飞桨（PaddlePaddle）及 PaddleOCR、PaddleX 团队和社区贡献者**。本项目基于他们公开的代码和模型开发，并非百度官方发布或联合开发。相关上游代码与下列官方模型卡均标注 Apache-2.0。

| 部分 | 使用方式 |
|:--|:--|
| 文字识别器 | 以百度飞桨 [PP-OCRv6_small_rec](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec) 为基础。**Cheese-ocr-V1 不是百度原版识别权重**：本项目扩充字典，针对国际音标、组合附标、声调和方言用字训练，加入时序修正头。正文和表格中的文字均由本项目的识别器读出。 |
| 检测和方向 | 原版 [PP-OCRv6_small_det](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det) 负责定位文字，原版 [PP-LCNet_x1_0_textline_ori](https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_textline_ori) 判断文字行是否倒置。CPU 快速文字路径使用由上述模型转换的 ONNX 图，转换没有重新训练。 |
| 版面与表格 | 使用飞桨原版 [PP-DocLayout-L](https://huggingface.co/PaddlePaddle/PP-DocLayout-L)、[PP-LCNet_x1_0_table_cls](https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_table_cls)，以及 SLANeXt 和 RT-DETR-L 各自的有线、无线表模型，负责版面、表格结构与单元格，不负责读出文字。 |
| 引擎源码与应用 | 随附 `ppocr.zip` 中的 253 个 Python 文件与上游提交逐文件一致。完整排版接入 PaddleX 的 PP-StructureV3；快速文字前后处理是在 PaddleX 代码基础上适配的。桌面界面、本机接口、校对与导出、设备调度和模型整合由本项目实现。 |

[查看逐项上游来源、模型文件位置和原权重校验值](./UPSTREAM.md)。八套辅助模型的 Paddle 参数、推理图和配置已与官方发布文件逐一比对。

## 下载和使用（以下为 v1.0.0）

[首版发布与详细操作步骤](https://github.com/Chunliang-Li/cheese-ocr/releases/tag/v1.0.0) · [文件校验值](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.0.0/SHA256SUMS.txt)

| 我想做什么 | 下载或查看 |
|:--|:--|
| 在 Windows 上直接用，或没有 NVIDIA 显卡 | [CPU 完整版](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.0.0/cheese-ocr-v1.0.0-Windows-x64-CPU.zip) · [使用说明](./docs/CPU.md) |
| 用 NVIDIA 显卡加速 | [GPU 第 1 包](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.0.0/cheese-ocr-v1.0.0-Windows-x64-GPU-1-of-2.zip) ＋ [GPU 第 2 包](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.0.0/cheese-ocr-v1.0.0-Windows-x64-GPU-2-of-2.zip)，两包都要下载 · [使用说明](./docs/GPU.md) |
| 只识别已裁好的文字行 | [完整模型包](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.0.0/cheese-ocr-V1-model.zip) · [模型说明](./cheese-ocr-V1/README.md) · [Python 示例](./cheese-ocr-V1/recognize.py) |
| 修改网络或接入自己的软件 | [原始权重](./GPU源码与权重/app/ppsv3-tables/models/cheese-ocr-V1/cheese-ocr-V1.pdparams) · [模型加载器](./GPU源码与权重/load_weights.py) · [源码和构建指南](./GPU源码与权重/README.md) |

**v1.0.0 CPU 版只下载一个 ZIP。GPU 版请下载两个 ZIP，分别解压到同一个空目录，让两份内容合到同一个 `GPU` 文件夹里。** 两份都是普通 ZIP，没有先后顺序。不要把 CPU 和 GPU 两套程序混在一起。

1. Windows 10/11 x64：完整解压后，双击所选文件夹中的 `cheese-ocr.exe`。必须保留旁边的 `app` 文件夹，不要再拆开内部 ZIP。
2. 把 PDF 或图片拖入窗口。扫描文档先选“快速文字”；有分栏、表格或需要阅读顺序时选“完整排版”。PDF 默认 200 DPI，页码可填 `1,3-5`。
3. 点击“开始识别”或按 `Ctrl+Enter`。可在原图旁校对，再导出 TXT、Markdown 或 PDF。请在退出前保存校订稿。
4. 桌面程序自带运行环境。Windows 需要 WebView2 和媒体组件；GPU 版需要支持所附 CUDA 12.9 运行库的 NVIDIA 驱动。自动模式优先使用兼容显卡，不可用时可回退到 CPU。

### 只调用识别模型

独立模型需要**已裁切且方向正确的单行图片**，不负责检测整页文字。使用 Python 3.11 或以上兼容环境，先进入解压后的 `cheese-ocr-V1` 目录。

```powershell
python -m pip install numpy opencv-python onnxruntime
python -X utf8 recognize.py --device cpu "D:/images/line.png"
```

[ONNX](./cheese-ocr-V1/cheese-ocr-V1.onnx) 内含网络和权重，请使用[对应词表](./cheese-ocr-V1/dict.txt)。模型共有 19,650 类，采用 FP32 和单视图 CTC 解码。默认 ONNX 和 Paddle 图输出逐帧编号；另附一张共用参数的 [Paddle 全概率图](./cheese-ocr-V1/paddle/probabilities.json)，供研究候选字符使用。训练数据集、原书和转写标注不随项目发布。

## 如何理解识别率

作者前言中的模型比较、参数量估计及训练经验属于个人说明，不是与其他产品统一条件下的横向评测。上表的依据是本项目第 4 轮权重的历史留出记录：**5,263 张裁好的文字行，31,743 个计分字符，524 次编辑**。不含检测、页面方向和排版。整行完全一致 4,862 行（92.38%）。

字符识别率按 `1 − (替换 + 删除 + 插入) / 参考字符数` 计算。逐行 NFC 规范化，忽略空白，只折叠宽窄标点。汉字、调号、IPA 专用字符和基字与附标配对分别取子序列评分，分母不能直接相加。调号不包括普通数字；IPA 专用字符不把所有普通拉丁字母都算进去。

### 特殊字符命中率

| 类型 | 命中 / 参考 | 命中率 |
|:--|--:|--:|
| 新增方言汉字单字 | 962 / 990 | 97.17% |
| 基字与整组附标完全匹配 | 331 / 352 | 94.03% |

前言表中的方言汉字一项是单字命中率。带标字符的 94.03% 按完整组合是否对齐命中计算，不额外扣插入；90.63% 则按基字和每个附标的配对序列计算，插入计错。

### 按文字行样本类型统计（节选）

| 样本类型 | 行数 | 参考字符数 | 编辑次数 | 字符识别率 |
|:--|--:|--:|--:|--:|
| 通用 | 200 | 3,194 | 9 | 99.72% |
| 真书行 | 1,321 | 16,208 | 229 | 98.59% |
| IPA 专项行 | 150 | 1,638 | 6 | 99.63% |
| 声调专项行 | 150 | 2,055 | 104 | 94.94% |
| 方言字与混排 | 3,142 | 5,236 | 125 | 97.61% |

这里只展示部分样本组，总体准确率仍按全部留出行计算。每组统计的是该类行里的**所有字符**，例如 IPA 专项行的 99.63% 不能代替 IPA 专用字符的 96.36%。真书行中有 954 行的附标参考仍待复核。

## CPU 速度参考

Intel Core i5-12500H，16 GB 内存，静态 CPU 后端 6 线程。以下是引擎加载后的已有记录，不是本次打包的重新测试。

| 场景 | 用时 | 折算速度 |
|:--|:--|:--|
| 已裁文字行 | 5,263 行，79.01 秒 | **66.61 行/秒**，约 402 个参考字符/秒 |
| 快速文字，PDF 200 DPI、检测长边 1440 | 预热后十页平均 22.99 秒 | **2.30 秒/页**，约 26.1 页/分钟 |

前者含读图、预处理、推理、CTC 解码与计分；后者含渲染、检测、方向、裁图、识别及预览导出，不代表完整排版或表格速度。

## 贡献者与致谢

- 项目作者：[Chunliang-Li](https://github.com/Chunliang-Li)，负责训练方向、数据整理与校对、问题解决方案和版本发布。
- Mac 编译协助：**Sumyez**。感谢社区移植作者和上游贡献者。
- AI 协作贡献者：**DeepSeek** 与 **ChatGPT（OpenAI）**，协助训练、代码开发与问题排查。
- 上游项目与致谢：**百度飞桨 PaddlePaddle、PaddleOCR、PaddleX 团队及社区贡献者**，提供基础模型、识别框架和文档解析组件。

详见[贡献者名单及致谢](./CONTRIBUTORS.md)。

## 许可证

- v1.1.0 自有部分：[Windows 桌面前端](./GPU源码与权重/desktop/LICENSE)和 [Mac 应用](./macOS/LICENSE)分别采用软件免费分发许可 1.0。可以商用、修改、免费分享和收费做识别或校对。依本许可取得的软件，未经另行授权，不得付费转卖、收费下载、设为付费会员专享或与收费商品、服务捆绑销售。
- [许可范围](./LICENSE) · [Windows 变更说明](./许可与变更说明.md) · [Mac 授权范围](./macOS/Source/Resources/Licenses/授权范围与第三方说明.md)。既有授权不撤销；原有引擎和文档组件中适用 [GNU AGPL 第 3 版](./LICENSE-engine-AGPL-3.0.txt) 的部分保留原许可，不附加收费限制。
- 独立识别模型、识别器权重和模型调用示例中作者有权授权的部分：[Apache-2.0](./cheese-ocr-V1/LICENSE)。
- 上游模型、字表、文档扩展和运行库保留各自许可，详见[第三方说明与对应源码](./THIRD_PARTY.md)。
