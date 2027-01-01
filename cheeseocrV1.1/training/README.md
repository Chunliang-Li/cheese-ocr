# cheeseocrV1.1 · 训练权重

本包提供 6 项可核实来源的原始 Paddle `.pdparams`、1 份配套汉字特征索引、字典和结构配置。**这是已有训练参数的归档，不是覆盖全部子网的一键续训工程。**

## 从哪里开始

1. **主干**：`app/ppsv3-tables/models/cheese-ocr-V1/` 中是完整第 4 轮识别参数、原 `model.json` 和 `dict.txt`。结构参考 `app/engine/rec.yml`；主干采用 PPLCNetV4、LightSVTR、CTC 和项目时序头。只按通用 YAML 构网会遗漏项目时序头。
2. **辅助检查点**：`output/` 下另有音标、单元格、残差、细节和符号模型。必须使用各自匹配的网络定义、类别及输入，不能相互替代，也不能把辅助参数作为主干直接加载。详见 [逐项对照](MODEL_MAP.md)。
3. **检索和类别**：`output/ling21/weights/templates.npz` 是检索库，不是第七个训练检查点。内容只有 `bank`（118089 × 192，float32）和 `labels`（118089，int32）。核对时确认推理索引采用 `bank` 的转置和转为 int64 的标签，TopK 为 12。`tokens.json` 与 `local/classes.json` 的顺序分别对应 `rules.json` 中的 249 个音标类别和 46 个调号类别。
4. **对接**：`app/ppsv3-tables/static_cpu/` 仅收录标签、门限、解码和图关联配置；运行所需的 ONNX 与已拟合推理分类器请使用同名推理包。`sources.json` 中的训练和导出脚本路径属于源码工程，供核对，不表示本包附带这些脚本。

## 能验证什么

这 6 个原始文件的 SHA-256 均匹配相应 ONNX 内部的 `weights_sha256` 或 `source_sha256`。按检查点中原始数组字节及重复次数比对，共 530 个参数缓冲区均在对应图的初始化器中命中。校验未执行 pickle 载荷。仅从可信来源取得并先校验权重；加载 Paddle 参数前应确认来源和环境。

未收录 10 个早期子网的原始训练文件，未附上游检测或方向模型的训练断点；它们的推理图仍属于正式流程。没有从 ONNX 反推检查点、填入试验权重或用旧轮次充数。不含训练原图、文字标注、样本切分、优化器状态、完整训练工程或训练环境。缺失部分不能据此精确续训。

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
