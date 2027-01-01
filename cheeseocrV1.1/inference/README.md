# cheeseocrV1.1 · 推理权重

本包提供 06 CPU 和 08 GPU 共用的识别模型。它不是安装程序，也不是一个可以单独还原整条识别流程的 ONNX 文件。

## 选择文件

- **06 CPU**：对应目录为 `app/ppsv3-tables/`、`overlay/`；`app/engine/models/` 下两个 YAML 供查阅官方前处理设置。保留 `static_cpu/assets.json` 原件和同路径的全部模型。
- **08 GPU**：使用全部共用资源，另需 `gpu-runtime/base-top.onnx` 与 `gpu-runtime/stair-top.onnx`。08 仍会核验 CPU 图，也会使用 CPU 辅助模型。两张加速图不能独立代替 06 的整条识别流程。
- **研究或集成**：先查 [模型对照](MODEL_MAP.md)，再读 [接口和来源](sources.json) 中每张图的输入输出名、形状、类型及权重哈希。对接正式版时请使用与本版匹配的加载、裁切、分组、解码和复核代码。不要把本目录当成增量补丁直接覆盖旧版。

## 运行依赖

共 23 张 ONNX：21 张在 CPU 静态清单中，另 2 张供 GPU 调度。`rec.onnx` 在静态清单中参与启动完整性校验，主路径改用带特征输出的 `ling46/encoder46.onnx` 等图，不再为 `rec.onnx` 单独创建会话。06 的 `cpu_models(frontend=True)` 按 20 张实际装载的不同图创建 22 个会话；不能用会话数推断模型文件数。

另有 8 项 NPZ：噪点与抗污分类器、两套方形区域分类器，以及送气、星号、末尾调值、拼音附标复核参数。拼音库保存归一化的附标特征和类别编号；汉字索引保存嵌入向量与字符类别。两者都不是原图、逐行文字或完整训练集。

不含运行库、动态库、程序、设备驱动、原始训练检查点或独立的 GPU 运行库清单。`assets.json` 仍引用正式程序中的读取器及 CPU 运行库；这些条目特意未删改。模型包本身的完整性用 `SHA256SUMS` 校验，正式程序的运行库及代码校验仍由其原加载器执行。

## 核验范围

打包时用 ONNX Runtime 1.22.1 的 CPUExecutionProvider 逐图创建会话，检查接口和来源摘要。这不是正式应用的库版本承诺，也不代表用 CUDA 完成了推理测试。GPU 与 CPU 的两组主干图逐一比对，426 个同名初始化张量一致；每张 GPU 图另有一个 `one69` 常量。

## 字典与版本

公开模型名是 **cheeseocrV1.1**。内部目录、节点名、字典顺序、静态清单和模型指纹为兼容调用方保留。内部数字只是组件标识，不代表另行发布过程版本。基座字典有 19,648 条，加上空白和空格共 19,650 类；扩展字母表共 20,901 类，编号 0 是空白。不要互换、排序或重新编码。

## 校验与授权

解压至独立空目录。进入含本说明的目录，在有 `sha256sum` 的系统上运行 `sha256sum -c SHA256SUMS`。PowerShell 可使用：

```powershell
Get-Content -LiteralPath 'SHA256SUMS' -Encoding utf8 | ForEach-Object {
    $hash, $path = $_ -split '  ', 2
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256 -ErrorAction Stop).Hash -ne $hash) { throw $path }
}
```

清单核对文件完整性，不代替可信来源。新增可独立授权的自研部分适用[《cheese-ocr 软件免费分发许可 1.0》](LICENSE)，原有 V1 底座及上游授权不变，详见[来源和许可](NOTICE.md)。
