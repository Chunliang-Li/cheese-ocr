# cheese-ocr v1.2.0 · Windows 源码与权重

此目录对应 Windows x64 CPU 和 NVIDIA GPU 两个完整包。随附模型为运行所需的原件，不含训练图文。原始训练检查点另见 `cheeseocrV1.1-training.zip`，推理权重另见 `cheeseocrV1.1-inference.zip`；请同时查看各包的用途与缺项说明。

## 重新编译

使用 Windows x64、.NET Framework 4.8（系统自带的 64 位 C# 编译器）、MSVC C++ 工具集、WebView2 和 Rust MSVC。本次使用 rustc / cargo 1.98.1。以下命令在本目录运行，首次编译需先准备 Cargo.lock 对应依赖缓存，已离线备齐时可加 `--offline`。

```powershell
cargo test --release --locked --manifest-path desktop/Cargo.toml
cargo build --release --locked --manifest-path desktop/Cargo.toml
```

二进制位于 `desktop/target/release/cheese-ocr.exe`（若自设 target 目录则以该目录为准）。同时将 Cargo 构建消息 `Ship the matching installer` 中给出的同次构建 `cheese-ocr-Windows-Setup.exe` 放到程序旁，不能与其他构建混用。可执行文件相邻必须存在 `app` 和 `overlay`，GPU 还需要 `gpu-runtime`。构建脚本会内嵌 UI、帮助、字体与 Word 导出代码。`tests/package68.py` 可在没有同名单文件教程时生成离线阅读版。

## 对应运行文件

- 以同版完整包为依赖底座，在独立的解压目录替换自己编译的程序。`app` 是共用源码和模型；CPU 用 `app/ppsv3-tables/release.json`，GPU 使用 `variants/GPU/release.json` 代替该文件。`variants` 下的文件清单给出每条路径的大小和 SHA-256。
- `overlay` 是两个版本的并集。按各自清单选择，不能把 GPU 脚本直接放进 CPU 版。CPU 使用 worker67，GPU 用 worker69、独立 CUDA 子进程以及动态宽度和显存调度。
- 大型运行库不进 Git 源码目录。CPython 3.11 环境（`app/ppsv3-env`）、CPU ORT（`app/ppsv3-tables/static_cpu/runtime`）、GPU ORT 与 NVIDIA 组件可分别从匹配发行包取得；保留相对路径与许可，不混用。`app/engine/ppocr.zip` 是随附的上游 Python 源码，不需要手工解压。
- 包括用于前端的实际程序、扩展、锁文件、词表、字典和参数；不包含私有训练集、开发机缓存和用户识别记录。运行时的内部模块名、原始来源摘要及校验路径保留，不代表需要安装历史过程版。

## 验证

Rust 默认单测不调用正在使用的程序。需要 GPU 集成测试时设置 `CHEESE_TEST_GPU` 为配套 GPU 根目录、`CHEESE_TEST_APP` 为 CPU 的 app 目录，并追加 `-- --include-ignored`。前端回归在独立测试区进行，不访问个人识别记录。

[软件许可与修改记录](许可与变更说明.md) · [第三方说明](THIRD_PARTY.md) · [原项目](https://github.com/Chunliang-Li/cheese-ocr)

## 开发目录和底座

在与完整包同级的源码目录运行（Python 3.11+）：

```powershell
python -I -B prepare_runtime.py --variant CPU --runtime ../CPU --check
python -I -B prepare_runtime.py --variant GPU --runtime ../GPU --exe desktop/target/release/cheese-ocr.exe --out run-gpu
```

`--check` 只读检查。省略 `--exe` 时要求完整包中的正式启动程序。开发副本只从固定清单选文件；自改的 Python 源码不沿用原版校验表，受模型加载器固定的代码仍需满足原始校验。不要把 run 目录提交到公开仓库。

`load_weights.py` 复用项目 V1 的训练底座加载入口 `load_model("cpu")`，需独立 PaddlePaddle 3.4.0 开发环境。它不包括新增子网、图像检测与复核，不是完整 cheeseocrV1.1 推理入口。完整流程用对应的 `overlay` 工作进程和运行库。

## Windows 完整升级协议 1

Windows 源代码含 `desktop/updater`。助手只读取指定更新仓的稳定清单，并从固定主仓同名标签读取 `Windows-Install.json`，对照另一仓库的 SHA-256，再核验分卷和每个文件。只使用 HTTPS 与仓库控制权作为信任基础，摘要并非独立发布签名。切勿将两个仓库的发布权限交给不可信方。
同一版本不可替换已发布的附件。下一版需同步提升三段式前端版本、助手的 Floor、稳定标签和组件版本。用 7-Zip 创建分卷并核实无遗漏，CPU ZIP 只收文件，根路径为 CPU/；GPU 根路径为 GPU/。下列工具要求预先核准完整包、模板及运行文件清单，生成到全新目录，不自动发布：

```powershell
python tests/update_index.py --archives <附件目录> --template <候选清单> --seven <7z.exe完整路径> --version 1.2.0 --out <新目录>
node --test tests/full-update.cjs tests/cell-insert.cjs
```

可将 `desktop/updater/Installer.cs` 与 `tests/InstallTests.cs` 编译成独立控制台测试入口（引用 System.Runtime.Serialization 与 System.IO.Compression），依次传入新目录、附件目录、空白测试路径（必须不存在）、CPU、GPU，离线验证两个完整包。发布时先放主仓索引、独立助手和完整包，最后再启用更新仓的 manifest.json。
