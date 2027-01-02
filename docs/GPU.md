# cheese-ocr v1.2.0 · Windows x64 GPU

> v1.2.0 两卷都要下载：[第 1 卷 .001](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.2.0/cheese-ocr-v1.2.0-Windows-x64-GPU.7z.001)、[第 2 卷 .002](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.2.0/cheese-ocr-v1.2.0-Windows-x64-GPU.7z.002)（合计约 1.91 GB） · [SHA-256 校验表](https://github.com/Chunliang-Li/cheese-ocr/releases/download/v1.2.0/SHA256SUMS.txt)

下载 GPU 的 `.7z.001`、`.7z.002` 两卷，放入同一文件夹，用 7-Zip 打开 `.001` 解压。NVIDIA GPU 版包含 CPU 路径和 `gpu-runtime`。请保留完整目录；需要兼容 CUDA 12 的 NVIDIA 显卡与驱动。首次加载会校验运行库。默认自动选择时，16 万像素以内的单张 PNG、JPEG、BMP 走 CPU；其他任务可用显卡，显卡失效时切回 CPU。请看任务结束后的实际设备提示。

## 快速开始

1. 将完整程序解压到可写的新目录，保留 `app`、`overlay` 和随附说明。不要单独移动主程序，不要把新文件覆盖到旧目录。
2. 双击 `cheese-ocr.exe`，将文件拖入队列。扫描件和照片用「整页识别 · 快速文字」，按 Ctrl+Enter 开始。按 F1 查步骤，或打开随附的离线教程（完整包里的 `使用教程.html`）。
3. 需要保留文档已有的正文，同时读出插图里的字，选「文档原文与图片识别」。程序直接提取正文，只对内嵌图片做 OCR，不会重新识别正文。
4. 只取已有文字用「仅提取文档原文」；只取插图文字用「仅识别文档内图片」。若原文本层是乱码，改选整页识别。
5. 结果和偏好保存于程序目录下的 `识别结果`、`用户设置`。导出后请核对音标、组合附标、送气记号及声调。不要把个人目录一并打包给他人。

## 环境与升级

- 建议 Windows 10/11 x64、16 GB 内存、SSD，以及 Microsoft Edge WebView2 和 Windows 媒体组件。不需要另装 Python。不要解开内部运行库 ZIP。
- 界面和引擎 1.2.0，识别模型 cheeseocrV1.1（组件 1.1.0），版面 1.2.0。识别使用 20,901 类组合模型、单视图 FP32、R2 复核和括号保护；旧底座和各层的内部文件名是校验和兼容接口。
- 从 v1.1.0 升级需要完整包，不能只换主程序。请保存校订稿并保留旧目录，设置、识别记录和校订稿不会自动迁移。
- v1.1.0 的「检测更新」只提示版本，不会自动安装。配套通道启用后，安装助手的「更新已有版本…」会把 GPU 版升级为新版 GPU 版。详见[Windows 升级步骤](Windows-v1.1.0-to-v1.2.0.md)。
- 桌面以外的入口见 `app/本机API.md`。本机 API 默认关闭，使用者自行开启；命令行与 API 不是桌面端的显卡入口。
- [许可与变更](../许可与变更说明.md) · [第三方声明](../THIRD_PARTY.md) · [字体来源](../GPU源码与权重/字体许可/README.txt)
