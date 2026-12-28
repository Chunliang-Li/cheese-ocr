# cheese-ocr · GPU 源码与原始权重

这是 Windows 桌面端和本地 OCR 推理端的可编辑源码，不含编译好的 EXE、DLL、个人文档或训练图。**只用模型，不必编译桌面端。** 要直接打开软件，请下载 [首版 Windows 程序](https://github.com/Chunliang-Li/cheese-ocr/releases/tag/v1.0.0)。

## 从哪里开始

| 目的 | 文件 |
|---|---|
| 取原始权重 | [cheese-ocr-V1.pdparams](./app/ppsv3-tables/models/cheese-ocr-V1/cheese-ocr-V1.pdparams) · [dict.txt](./app/ppsv3-tables/models/cheese-ocr-V1/dict.txt) · [model.json](./app/ppsv3-tables/models/cheese-ocr-V1/model.json) |
| 读懂网络 | [原权重加载器](./load_weights.py) · [网络配置](./app/engine/rec.yml) · [模型构造与词表](./app/engine/ocr_common.py) · [时序头](./app/ppsv3-tables/runtime_temporal.py) |
| 查看 GPU 推理 | [设备和模型选择](./app/ppsv3-tables/local_recognizer.py) · [显卡后端](./app/ppsv3-tables/gpu_backend.py) · [静态图](./app/ppsv3-tables/static_gpu/) |
| 查看 CPU 回退与分段 | [静态后端](./app/ppsv3-tables/static_backend.py) · [行图处理](./app/engine/recognize09.py) · [CPU 图](./app/ppsv3-tables/static_cpu/) |
| 修改文档和命令行 | [命令行入口](./app/ocr.py) · [排版与表格](./app/ppsv3-tables/pdf_pipeline.py) · [桌面工作进程](./app/ppsv3-tables/studio_worker.py) · [本机 API](./app/本机API.md) |
| 修改桌面端 | [Rust 主入口](./desktop/src/main.rs) · [界面模板](./desktop/src/panel.html) · [前端](./desktop/ui/) · [Tauri 配置](./desktop/tauri.conf.json) · [Cargo 工程](./desktop/Cargo.toml) |

## 1. 不装桌面端，直接加载原始权重

[原权重](./app/ppsv3-tables/models/cheese-ocr-V1/cheese-ocr-V1.pdparams) 为 22,257,615 字节，含完整基座与时序头，**不是补丁**。不需要再叠加历史基座。仅加载可信来源的 Paddle 权重。

- 权重 SHA-256：`af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449`
- 词表 SHA-256：`1aa1987a5b76e7813f0a05f6aa80d2d2187faa3f6673566f9ba90ead872afcbe`
- 原训练为第 4 轮 temporal。采用 PPLCNetV4、LightSVTR、CTC 与时序修正头；后者利用邻帧证据修正 71 个输出类别，不是识别完成后的替换表。
- [load_weights.py](./load_weights.py) 使用 `pool_mode="proportional"`，先创建识别网络，**挂接时序头，再严格加载**，最终返回 `eval()` 模型与字符表。仅返回网络，不负责读图、裁行或排版。

在本目录和干净的 Python 3.11 环境使用；建议匹配原环境的 PaddlePaddle GPU 3.4.0、NumPy、PyYAML、OpenCV 以及所用 PaddleOCR 模块的依赖。显卡环境须匹配本机驱动。上游 Python 模块由 [ppocr.zip](./app/engine/ppocr.zip) 直接导入，无需安装同名 `ppocr` 包。

```python
from load_weights import load_model
model, charset = load_model("gpu:0")  # 或在相容的 Paddle 环境使用 cpu
```

动态图在 `eval()` 下返回逐帧类别概率，需要先取类别最大值的索引；本目录的 CPU、GPU **静态**读字图则已经输出整数编号，不能再做 argmax。两者都按 CTC 先折叠相邻重复，再去掉 0。词表条目 1–19,648，空格 19,649。输入为转正的文字行，灰度复制三通道，FP32、高 48、宽按 320 的倍数补到最多 1920，像素除 127.5 后减 1，右侧补归一化的 0。参见[独立模型双后端示例](../cheese-ocr-V1/recognize.py)。

## 2. 从源码装配本地 GPU 工作目录

这里没有重复打入多 GB 的第三方环境，直接点击源码中的 `app/OCR.cmd` 不会得到完整运行环境。请先从 [首版附件](https://github.com/Chunliang-Li/cheese-ocr/releases/tag/v1.0.0) 下载两个 GPU ZIP，全部解压到同一位置，将合并好的 `GPU` 文件夹放到本目录旁，或通过 `--runtime` 指定。装配脚本只从本地取件，用系统 Python 3.11+ 执行。无需训练数据。单独加载上一节的网络不需要这套桌面运行材料。

```powershell
# 在源码根目录执行；默认读取同级 GPU，生成全新的 run 子目录。
python -X utf8 prepare_runtime.py
# 下面是装好依赖后可自行运行的示例，请换成自己的输入文件。
& .\run\app\OCR.cmd "D:/images/sample.png" --device gpu:0 --pipeline text
```

[prepare_runtime.py](./prepare_runtime.py) 按显式名单从当前 `app` 取 48 个文件，再按 [runtime-files.json](./runtime-files.json) 从 GPU 成品取 332 个外部组件，逐一核对长度和 SHA-256。外部部分约 4.44 GiB，包括内嵌 Python、Paddle 和 GPU 运行库、CPU 备用运行库、PP-DocLayout-L 版面与表格模型。建议另留 5 GiB 空间。它不复制 GPU 目录中的程序、设置或识别结果，也不会启动应用。

- `--runtime "D:/路径/GPU"` 可指定配套运行库根目录，**不是**它下面的 `app`。不要用 CPU 目录代替。
- 输出只接受新建的 `run` 或 `run-名称`（英文数字、短横线或下划线）。已有目录不会被覆盖。异常中断后不要使用未完成的目录，请改新名称重建。新增应用源文件须同步更新脚本中的 `APP`；默认名单不会盲目收集本地文件。
- `--device auto` 允许自动回退，`gpu:0` 明确要求显卡，`cpu` 强制 CPU。`--pipeline text` 是快速文字，`structure` 是完整排版。
- [上游原始清单](./app/engine/model.json)、词表、读字图、部分引擎源码等受字节摘要约束。阅读可解压上游代码到别处，正式运行时保留原 ZIP。修改受保护资源须配套更新版本和摘要，不能把改过的权重冒作当前模型。内部旧协议、环境变量和历史上游标识为兼容保留。

## 3. 需要桌面窗口时再编译

使用 Windows x64、Rust stable MSVC、Visual Studio C++ 构建工具与 Windows SDK。目标机器需 Edge WebView2 和 Windows 媒体组件。前端是当前 [ui](./desktop/ui/) 中的静态文件，不需要 Node 构建。以下示例假定未设置 `CARGO_TARGET_DIR`，若设置了它，请相应修改 `--exe`。

```powershell
cargo build --manifest-path .\desktop\Cargo.toml --release --locked
python -X utf8 prepare_runtime.py --out run-desktop --exe .\desktop\target\release\cheese-ocr.exe
```

Cargo 依赖已缓存时可加 `--offline`。装配后程序是 `run-desktop/cheese-ocr.exe`，应与旁边的 `app` 一同保留。仅编译桌面壳不会自动生成推理环境。

## 4. 版本与许可

- 这份材料是**推理工程与模型**，不是完整的历史训练流水线。没有训练数据、优化器、第三方商业授权或云端凭据。
- 上游声明：[PaddleOCR](./app/engine/LICENSE-PaddleOCR.txt)、[基础工程](./app/engine/LICENSE-upstream.txt)、[Unicode](./app/engine/LICENSE-UNICODE.txt)、[PyMuPDF 与 MuPDF](./app/NOTICE-PyMuPDF.md)。文档扩展适用 AGPL-3.0 或商业许可；再分发请核查所需的完整许可、署名、对应源码和第三方模型及 NVIDIA 组件条款。
- 桌面应用采用 [AGPL-3.0](../LICENSE)。独立识别模型、模型权重和模型调用示例中作者有权授权的部分采用 [Apache-2.0](../cheese-ocr-V1/LICENSE)。第三方组件详见[声明](../THIRD_PARTY.md)。
- 公开版采用与本目录一致的桌面源码编译，通过 Rust 路径重映射去除构建机用户路径。此版本按文件清单核验，没有重新运行 OCR 或性能评测。
