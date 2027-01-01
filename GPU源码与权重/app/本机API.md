# cheese-ocr 本机 API 与条码工具

## 启动与授权

默认不开启。需要时在发行包内显式运行 API 启动脚本，或在**源码树**根目录执行：

```powershell
.\ppsv3-env\python.exe -B -X utf8 -I .\ppsv3-tables\local_api.py --port 1224
```

监听地址只能是 `127.0.0.1`。省略端口时为 1224；端口已占用可指定其他端口，`--port 0` 由系统分配。服务进程的标准输出第一行是 JSON，含 `url` 和 `token_file`，不含令牌值。按 **Ctrl+C** 正常关闭；正在运行的任务会尝试在安全边界取消，退出可能需要等待当前页完成。

- Windows 每次启动在 `%LOCALAPPDATA%\cheese-ocr-api-<端口>-<随机串>\` 建立独立目录。要求支持持久 ACL 的本地固定卷，例如 NTFS；DACL 仅给当前用户完全控制，子目录和文件继承。服务不能保证隔离使用同一 Windows 账号的其他程序。
- 客户端按启动行的 `token_file` 读取当前会话 ASCII 令牌（32 字节安全随机数的 URL-safe Base64 表示）。每次请求都要带 `Authorization: Bearer <令牌>` 和 `Host: 127.0.0.1:<端口>`。不要将令牌写入 URL、命令行、日志或共享配置。重启后必须重新读取。
- 只供可信本机程序直接访问，不经代理、不面向浏览器、不提供 CORS。拒绝 `Origin`、`Referer`、`Sec-Fetch-Site`、其他 Host 和远程 URL / 本地路径参数。码内的文字即使是链接，也只是数据，服务不会打开它。
- 仅在本次会话的临时任务目录中保存上传内容和处理结果。正常退出清理会话目录及令牌。强制结束进程、断电或文件被占用时可能残留；确认对应服务已退出后，可按当次启动记录检查和清理该会话目录。

## 最短客户端示例

使用本机 Python 3 标准库。只粘贴自己启动的服务打印的 JSON 行，示例在内存中生成并回读二维码，不调用 OCR。

```python
import http.client, json
from pathlib import Path

info = json.loads(input("服务的 JSON 启动行："))
port = int(info["url"].rsplit(":", 1)[1])
token = Path(info["token_file"]).read_text(encoding="ascii").strip()

def call(route, data=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=320)
    headers = {"Host": f"127.0.0.1:{port}", "Authorization": "Bearer " + token,
               "Content-Type": "application/json"}
    body = None if data is None else json.dumps(data).encode("utf-8")
    try:
        conn.request("GET" if data is None else "POST", "/api/" + route, body, headers)
        with conn.getresponse() as r:
            raw = r.read()
            if r.status != 200:
                raise RuntimeError(r.status, raw.decode("utf-8", errors="replace"))
            if r.getheader("Content-Type") == "application/octet-stream":
                return raw
            return json.loads(raw)
    finally:
        conn.close()

png = call("qrcode/generate", {"text": "中文与 IPA / ɔː", "level": "H"})["data"]
print(call("qrcode", {"base64": png})["data"])
```

## 接口速查

下表路径均以 `/api/` 开头。POST 只接受 UTF-8 的 `application/json` 对象，须有一个 `Content-Length`，不支持分块、压缩或 `Expect`。`base64` 是文件本身的标准 Base64（含所需填充、无换行、无 Data URL 前缀）；例如客户端可用 `base64.b64encode(file_bytes).decode("ascii")`。不接受未列出的请求字段。

成功的 JSON 响应为 `{"code":100,"data":...}`；图片无文字或读码没有结果时为 `{"code":101,"data":[]}`。下载成功直接返回附件字节。发生错误时 HTTP 状态不是 200，通常有同号 `code` 和简短 `error`；连接过多时可只返回 HTTP 503。

| 方法及路径 | 请求字段 | 成功结果 |
|---|---|---|
| GET `ocr/get_options`、`doc/get_options`、`qrcode/get_options` | 无 | 支持的选项、格式和部分限制 |
| POST `ocr` | `base64`，可选 `mode`、`restore_layout` | 同步返回逐行数组：`text`、四角 `box`（不可用时为空数组）、`score`（缺失时为 `null`）、`end`（换行） |
| POST `doc/upload` | `base64`，可选 `mode`、`restore_layout`、`pages` | `data` 是 32 位十六进制任务 ID；提交成功不代表识别成功 |
| POST `doc/result` | `id` | `id`、`state`、`is_done`、`page`、`processed_count`、`pages_count`，失败时有简短 `error` |
| POST `doc/download` | `id`，可选 `type` | 只允许成功任务；每次直接返回一种附件 |
| POST `doc/cancel` | `id` | 请求取消，但保留任务状态供查询；不会强杀当前页 |
| POST `doc/clear` | `id` | 立即使 ID 失效，运行中的任务先请求取消，待工作线程返回后清理 |
| POST `qrcode` 或 `qrcode/decode` | `base64` | 多码数组，每项有 `text`、`format`、`points`、`orientation`、`ec_level` |
| POST `qrcode/generate` | `text`，可选 `kind`、`level` | `data` 为 PNG 的 Base64 字符串 |

CPU 精简版图片及文档的 `mode` 只接受 `text`（默认）。`restore_layout` 仅接受布尔值，默认 `true`，传 `false` 关闭有线表格及正文段落还原。图片返回格式仍为逐行数组，不增加网格字段；PDF 的 Markdown 可包含还原表格。策略固定为 `scan`、200 DPI、`device=auto`。图片用单帧 PNG、JPEG、WebP、BMP。文档只接受无密码 PDF；`pages` 从 1 起，示例 `"1,3-5"`，省略或 `null` 表示全部，工作器按页码升序去重。

文档查询建议间隔约 1 秒并设置总超时。`page` 是最近完成的物理页码，`processed_count` 与 `pages_count` 是本次选页的处理数与总数，未开始时可能为 0。状态有 `queued`、`running`、`cancelling`、`done`、`cancelled`、`failed`。只有 `is_done=true` 且 `state="done"` 才应下载。处理失败或取消不提供部分工件。下载后按需调用 `doc/clear`。

| `type` | 文件内容 |
|---|---|
| `txt`（默认） | 文档纯文本 `document.txt` |
| `md` | Markdown `document.md`，不附其中引用的图片 |
| `json` | 页索引 `index.json`，不是逐字识别结果 |
| `jsonl` | 逐行结果 `lines.jsonl`：页码、行号、文字、坐标 |
| `csv` | 逐行表格 `lines.csv`，UTF-8 BOM，可能对公式样式的开头加单引号 |

## 资源边界与差异

- 请求体上限：上传接口 22 MiB，其他 64 KiB；单文件解码后最多 16 MiB。图片最多 2500 万像素且任一边不超过 16384 像素。单图 OCR 内部页 JSON 上限 16 MiB；每份下载最多 32 MiB。
- PDF 每次最多 250 页。显式页码表达式限 1024 字符，单个页码至多六位，重复范围在初检时重复计数。未指定范围的大文档在启动回调得知页数后才会被拒绝。
- 最多 6 个 HTTP 处理线程，图片 OCR 与码图处理共享 2 个请求名额。最多保留 12 个 OCR 任务（含等待、运行和未清理的文档）；所有 OCR 由同一工作线程串行处理。图片请求含排队最多等待 300 秒。HTTP 读写不活动超时 12 秒。忙时可返回 429/503。
- 图片和条码任务完成后即清理，文档结束后保留状态及成功工件约 30 分钟，不因下载续期。空闲时模型可能仍保留在内存，关闭服务会尝试卸载。不要处理不可信文件；本服务不是操作系统级文件解析沙箱，也不是公网服务器。
- **不是 Umi-OCR HTTP 的直接替代品。** 参考图片、文档异步任务和读码工作流，但强制本机鉴权，上传一律 JSON Base64（非 multipart），选项为顶层字段；不支持增量拉取、下载链接、ZIP、双层 PDF、远程地址、密码、任意文件名或 GET 删除。服务与桌面程序是独立进程，可能各自占用模型内存。

## 条码规则

`kind` 默认 `QRCode`，`level` 默认 `M`，QR 支持 L/M/Q/H。二维码及 DataMatrix、PDF417、Aztec 支持 UTF-8 中文。一维码支持 Code128、Code39、Code93、EAN13、EAN8、UPCA、ITF、Codabar。输入不能为空，最多 8192 UTF-8 字节，具体容量取决于码制和纠错级别。一维码最多 80 个可打印 ASCII 字符；ITF 为至少 6 位偶数位数字；Code39 不自动大写；Codabar 须以 A–D 开头和结尾。生成后会在内存回读核验；若内容过长或解释有歧义请改用二维码或缩短内容。

EAN/UPC 可省略末位校验位；提供时必须正确。UPC-A 可能按前导零的 EAN-13 回读。`points` 为按 EXIF 扶正后图像中的像素坐标，依次为码的左上、右上、右下、左下。直接在 Python 中调用 `symbol_codes.decode(path)` 时还可读 TIFF/GIF 的第一帧；直接 `generate(text, dest, level="M", kind="QRCode")` 写一个新的 PNG，目标父目录必须存在，已有文件不覆盖。
