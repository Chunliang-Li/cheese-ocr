"""Opt-in, loopback-only cheese-ocr HTTP API. Importing does not start a listener."""
from __future__ import annotations

import argparse
import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
from socketserver import ThreadingMixIn
import sys
import tempfile
import threading
import time


HOST = "127.0.0.1"
MIB = 1024 * 1024
MAX_UPLOAD = 16 * MIB
MAX_BODY = 22 * MIB
MAX_PAGES = 250
MAX_JOBS = 12
MAX_CLIENTS = 6
RETENTION = 30 * 60
IMAGE_TIMEOUT = 300
DOWNLOADS = {"txt": "document.txt", "md": "document.md", "jsonl": "lines.jsonl",
             "csv": "lines.csv", "json": "index.json"}
IMAGES = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "BMP": ".bmp"}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _windows_private_dir(path):
    """Atomically create a directory with a protected, inheritable user-only DACL."""
    import ctypes as c
    from ctypes import wintypes as w

    class SecurityAttributes(c.Structure):
        _fields_ = [("length", w.DWORD), ("descriptor", w.LPVOID), ("inherit", w.BOOL)]

    def check(ok):
        if not ok:
            raise c.WinError(c.get_last_error())

    kernel = c.WinDLL("kernel32", use_last_error=True)
    adv = c.WinDLL("advapi32", use_last_error=True)
    volume = c.create_unicode_buffer(32768)
    check(kernel.GetVolumePathNameW(str(path.parent), volume, len(volume)))
    flags = w.DWORD()
    check(kernel.GetVolumeInformationW(volume.value, None, 0, None, None, c.byref(flags), None, 0))
    if kernel.GetDriveTypeW(volume.value) != 3 or not flags.value & 8:  # FILE_PERSISTENT_ACLS
        raise OSError("本机 API 需要支持用户权限的本地固定卷（如 NTFS）")

    token = w.HANDLE()
    check(adv.OpenProcessToken(w.HANDLE(-1), 8, c.byref(token)))  # current process, TOKEN_QUERY
    try:
        user = c.create_string_buffer(1024)
        size = w.DWORD()
        check(adv.GetTokenInformation(token, 1, user, c.sizeof(user), c.byref(size)))
        sid = c.cast(user, c.POINTER(w.LPVOID))[0]  # TOKEN_USER.User.Sid
        name = w.LPWSTR()
        check(adv.ConvertSidToStringSidW(w.LPVOID(sid), c.byref(name)))
        try:
            sddl = f"O:{name.value}D:P(A;OICI;FA;;;{name.value})"
        finally:
            kernel.LocalFree(name)
    finally:
        kernel.CloseHandle(token)
    sd = w.LPVOID()
    check(adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, c.byref(sd), None))
    try:
        sa = SecurityAttributes(c.sizeof(SecurityAttributes), sd, False)
        check(kernel.CreateDirectoryW(str(path), c.byref(sa)))
    finally:
        kernel.LocalFree(sd)


def _session_dir(port):
    base = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" else Path.home()
    if not base.is_absolute() or base.anchor.startswith("\\\\"):
        raise OSError("需要本地用户目录")
    path = base.resolve(strict=True) / f"cheese-ocr-api-{port}-{secrets.token_hex(10)}"
    if os.name == "nt":
        _windows_private_dir(path)
    else:
        path.mkdir(mode=0o700)
    return path


def _fields(data, *allowed):
    if data.keys() - set(allowed):
        raise ApiError(400, "不支持的字段：只接受上传内容，不接受路径或网址")


def _upload(data, pdf=False):
    value = data.get("base64")
    if not isinstance(value, str) or not value:
        raise ApiError(400, "请提供 base64 文件内容")
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise ApiError(400, "base64 编码无效") from None
    if len(raw) > MAX_UPLOAD:
        raise ApiError(413, "上传文件超过 16 MiB")
    if pdf:
        if not raw.startswith(b"%PDF-"):
            raise ApiError(415, "文档接口只接受 PDF")
        return raw, ".pdf"

    from PIL import Image
    try:
        with Image.open(io.BytesIO(raw), formats=list(IMAGES)) as im:
            if im.width * im.height > 25_000_000 or max(im.size) > 16384:
                raise ApiError(413, "图片超过 2500 万像素或单边 16384 像素")
            if getattr(im, "is_animated", False):
                raise ApiError(415, "不支持动画或多帧图像")
            suffix = IMAGES[im.format]
            im.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ApiError(415, "请提供有效的单帧 PNG/JPEG/WebP/BMP 图片") from None
    return raw, suffix


def _options(data):
    mode = data.get("mode", "text")
    if mode != "text":
        raise ApiError(400, "CPU 精简版的 mode 仅支持 text")
    restore = data.get("restore_layout", True)
    if not isinstance(restore, bool):
        raise ApiError(400, "restore_layout 必须是布尔值")
    pages = data.get("pages")
    if pages is not None:
        if not isinstance(pages, str) or not 0 < len(pages) <= 1024:
            raise ApiError(400, "pages 格式无效")
        count = 0
        for part in pages.split(","):
            section = re.fullmatch(r"([1-9][0-9]{0,5})(?:-([1-9][0-9]{0,5}))?", part.strip())
            if not section or int(section[2] or section[1]) < int(section[1]):
                raise ApiError(400, "pages 示例：1,3-5")
            count += int(section[2] or section[1]) - int(section[1]) + 1
        if count > MAX_PAGES:
            raise ApiError(413, f"单任务最多 {MAX_PAGES} 页")
    return dict(mode=mode, pages=pages, strategy="scan", dpi=200, device="auto", restore_layout=restore)


def _artifact(folder, name, limit):
    # Callers choose a constant filename, never a request-supplied path.
    path = folder / name
    try:
        if path.resolve(strict=True) != path or not path.is_file():
            raise ApiError(409, "工件不可用")
        if path.stat().st_size > limit:
            raise ApiError(413, "输出过大，请缩小页码范围")
        return path.read_bytes()
    except OSError:
        raise ApiError(409, "工件不可用") from None


def _image_result(folder):
    data = json.loads(_artifact(folder, "page-00001.json", 16 * MIB))["overall_ocr_res"]
    boxes = data.get("rec_polys") or data.get("rec_boxes") or []
    scores = data.get("rec_scores") or []
    rows = []
    for i, text in enumerate(data["rec_texts"]):
        box = boxes[i] if i < len(boxes) else []
        if len(box) == 4 and isinstance(box[0], (float, int)):
            x, y, right, bottom = box
            box = [[x, y], [right, y], [right, bottom], [x, bottom]]
        rows.append(dict(text=text, box=box, score=scores[i] if i < len(scores) else None, end="\n"))
    return {"code": 100 if rows else 101, "data": rows}


@dataclass
class _Job:
    path: Path
    key: str = field(default_factory=lambda: secrets.token_hex(16))
    stop: threading.Event = field(default_factory=threading.Event)
    ready: threading.Event = field(default_factory=threading.Event)
    state: str = "queued"
    page: int = 0
    done: int = 0
    total: int = 0
    discard: bool = False
    ended: float = 0
    image_result: dict | None = None

    def status(self):
        info = dict(id=self.key, state=self.state, page=self.page, processed_count=self.done,
                    pages_count=self.total, is_done=self.ready.is_set())
        if self.state == "failed":
            info["error"] = (f"单任务最多 {MAX_PAGES} 页" if self.total > MAX_PAGES else
                             "文档处理失败，请核对文件、页码范围与本机运行环境")
        return info


class _Jobs:
    """One worker owns model loading, every process() call and shutdown."""
    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="api-ocr")
        self.items = {}
        self.closing = False

    def submit(self, data, pdf):
        options = _options(data)
        raw, suffix = _upload(data, pdf)
        with self.lock:
            if self.closing or len(self.items) >= MAX_JOBS:
                raise ApiError(429, "任务已满，请清理已完成任务后重试")
            job = _Job(Path(tempfile.mkdtemp(dir=self.root)))
            self.items[job.key] = job
            source = job.path / ("input" + suffix)
            try:
                source.write_bytes(raw)
                self.pool.submit(self._run, job, source, options)
            except Exception:
                self._forget(job)
                raise
        return job

    def _run(self, job, source, options):
        def emit(msg):
            if msg.get("event") in ("start", "page"):
                with self.lock:
                    job.total = msg["total"]
                    if job.total > MAX_PAGES:
                        raise ValueError("超出页数限制")
                    if msg["event"] == "page":
                        job.page, job.done = msg["page"], msg["done"]

        out = job.path / "output"
        image = source.suffix != ".pdf"
        state = "failed"
        try:
            with self.lock:
                if job.stop.is_set():
                    return
                job.state = "running"
            from studio_worker import process
            request = dict(path=str(source), out=str(out), **options)
            result = process(request, emit, job.stop.is_set, lambda: False)
            if Path(result["out"]) != out or out.resolve(strict=True) != out or not out.is_dir():
                raise ValueError("输出目录不正确")
            if image:
                job.image_result = _image_result(out)
            with self.lock:
                job.total = job.done = int(result["pages"])
            state = "done"
        except Exception:
            # Model / parser exceptions may contain private paths or document text.
            state = "failed"
        finally:
            with self.lock:
                job.state = "cancelled" if job.stop.is_set() else state
                job.ended = time.monotonic()
                if image or job.discard:
                    self._forget(job)
                elif job.state != "done":
                    shutil.rmtree(job.path, ignore_errors=True)
                else:
                    try:
                        source.unlink(missing_ok=True)
                    except OSError:
                        pass  # retry as part of TTL cleanup
                job.ready.set()

    def _forget(self, job):
        self.items.pop(job.key, None)
        shutil.rmtree(job.path, ignore_errors=True)

    def document(self, op, data):
        key = data.get("id")
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ApiError(400, "任务 ID 无效")
        with self.lock:
            job = self.items.get(key)
            if job is None or job.discard:
                raise ApiError(404, "任务不存在或已过期")
            if op == "download":
                if job.state != "done":
                    raise ApiError(409, "任务尚未成功完成")
                kind = data.get("type", "txt")
                if not isinstance(kind, str) or kind not in DOWNLOADS:
                    raise ApiError(400, "不支持的下载格式")
                name = DOWNLOADS[kind]
                return name, _artifact(job.path / "output", name, 32 * MIB)
            if op in ("clear", "cancel"):
                if not job.ready.is_set():
                    job.stop.set()
                    job.state = "cancelling"
                if op == "clear":
                    job.discard = True
                    if job.ready.is_set():
                        self._forget(job)
            return {"code": 100, "data": job.status()}

    def expire(self):
        cutoff = time.monotonic() - RETENTION
        with self.lock:
            for job in list(self.items.values()):
                if job.ready.is_set() and job.ended < cutoff:
                    self._forget(job)

    def close(self):
        with self.lock:
            self.closing = True
            for job in self.items.values():
                job.stop.set()
        try:
            def unload():
                release = getattr(sys.modules.get("studio_worker"), "unload", None)
                if release is not None:
                    release()
            self.pool.submit(unload).result()
        finally:
            self.pool.shutdown(wait=True)


class _Handler(BaseHTTPRequestHandler):
    server_version = "cheese-ocr"
    sys_version = ""

    def log_message(self, *args):
        pass  # no request / document / token logging

    def _send(self, status, body, name=None):
        self.close_connection = True
        if name is None:
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream" if name else "application/json; charset=utf-8")
        if name:
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        self._send(code, {"code": code, "error": "请求无效或方法不支持"})

    def _check(self):
        headers = self.headers
        expected = f"{HOST}:{self.server.server_port}"
        if headers.get_all("Host") != [expected] or self.client_address[0] != HOST:
            raise ApiError(403, "只允许本机指定地址")
        if any(key in headers for key in ("Origin", "Referer", "Sec-Fetch-Site")):
            raise ApiError(403, "不接受网页请求")
        auth = headers.get_all("Authorization", [])
        if len(auth) != 1 or not secrets.compare_digest(auth[0].encode("latin1"), self.server.auth):
            raise ApiError(401, "需要本机 Bearer 令牌")
        if (self.requestline.split()[1] != self.path or not self.path.startswith("/api/") or
                any(key in headers for key in ("Transfer-Encoding", "Content-Encoding", "Expect"))):
            raise ApiError(400, "请求格式无效")

    def _body(self):
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch("[0-9]{1,10}", lengths[0]):
            raise ApiError(411, "请提供唯一的 Content-Length")
        n = int(lengths[0])
        cap = MAX_BODY if self.path in ("/api/ocr", "/api/doc/upload", "/api/qrcode", "/api/qrcode/decode") else 65536
        if n > cap:
            raise ApiError(413, "请求体超出大小限制")
        if len(self.headers.get_all("Content-Type", [])) != 1 or self.headers.get_content_type() != "application/json":
            raise ApiError(415, "仅支持 application/json")
        try:
            raw = self.rfile.read(n)
            if len(raw) != n:
                raise ValueError
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError
            return value
        except (ValueError, RecursionError):
            raise ApiError(400, "请提供有效的 UTF-8 JSON 对象") from None

    def _codes(self, data, generate):
        import symbol_codes
        with tempfile.TemporaryDirectory(dir=self.server.root) as tmp:
            try:
                if generate:
                    _fields(data, "text", "level", "kind")
                    path = symbol_codes.generate(data.get("text"), Path(tmp) / "code.png",
                                                 data.get("level", "M"), data.get("kind", "QRCode"))
                    return {"code": 100, "data": base64.b64encode(path.read_bytes()).decode("ascii")}
                _fields(data, "base64")
                raw, suffix = _upload(data)
                path = Path(tmp) / ("input" + suffix)
                path.write_bytes(raw)
                rows = symbol_codes.decode(path)
                return {"code": 100 if rows else 101, "data": rows}
            except (ValueError, OSError, RuntimeError):
                raise ApiError(422, "读码或生成失败，请核对图像、内容、码制和纠错级别") from None

    def _dispatch(self):
        self._check()
        route = self.path
        if self.command == "GET":
            if route in ("/api/ocr/get_options", "/api/doc/get_options"):
                doc = route.startswith("/api/doc/")
                options = {"mode": ["text"], "restore_layout": True, "strategy": "scan", "dpi": 200,
                           "device": "auto", "max_bytes": MAX_UPLOAD, "formats": ["PDF"] if doc else list(IMAGES)}
                if doc:
                    options.update(download=list(DOWNLOADS), max_pages=MAX_PAGES, retention_seconds=RETENTION)
                return {"code": 100, "data": options}
            if route == "/api/qrcode/get_options":
                from symbol_codes import KINDS, LEVELS
                return {"code": 100, "data": {"kind": KINDS, "level": LEVELS}}
            raise ApiError(404, "接口不存在")

        data = self._body()
        jobs = self.server.jobs
        if route.startswith("/api/doc/"):
            op = route[len("/api/doc/"):]
            if op == "upload":
                _fields(data, "base64", "mode", "pages", "restore_layout")
                return {"code": 100, "data": jobs.submit(data, pdf=True).key}
            if op in ("result", "download", "clear", "cancel"):
                if op == "download":
                    _fields(data, "id", "type")
                else:
                    _fields(data, "id")
                return jobs.document(op, data)
        if route in ("/api/ocr", "/api/qrcode", "/api/qrcode/decode", "/api/qrcode/generate"):
            if not self.server.image_slots.acquire(blocking=False):
                raise ApiError(429, "图片请求繁忙，请稍后重试")
            try:
                if route != "/api/ocr":
                    return self._codes(data, route.endswith("/generate"))
                _fields(data, "base64", "mode", "restore_layout")
                job = jobs.submit(data, pdf=False)
                if not job.ready.wait(IMAGE_TIMEOUT):
                    job.stop.set()
                    raise ApiError(504, "图片识别等待超时")
                if job.state != "done":
                    raise ApiError(422, "图片识别失败")
                return job.image_result
            finally:
                self.server.image_slots.release()
        raise ApiError(404, "接口不存在")

    def do_GET(self):
        try:
            result = self._dispatch()
        except ApiError as exc:
            self._send(exc.status, {"code": exc.status, "error": str(exc)})
        except TimeoutError:
            self.send_error(408)
        except Exception:
            self._send(500, {"code": 500, "error": "本地处理失败"})
        else:
            if isinstance(result, tuple):
                name, body = result
                self._send(200, body, name)
            else:
                self._send(200, result)

    do_POST = do_GET


class LocalAPI(ThreadingMixIn, HTTPServer):
    allow_reuse_address = False
    request_queue_size = MAX_CLIENTS

    def __init__(self, port):
        self.clients = threading.BoundedSemaphore(MAX_CLIENTS)
        self.image_slots = threading.BoundedSemaphore(2)
        self.root = None
        self.jobs = None
        super().__init__((HOST, port), _Handler)
        try:
            self.root = _session_dir(self.server_port)
            self.token_file = self.root / "token"
            token = secrets.token_urlsafe(32)
            self.auth = ("Bearer " + token).encode("ascii")
            with self.token_file.open("x", encoding="ascii") as f:
                f.write(token)
            self.jobs = _Jobs(self.root)
        except BaseException:
            self.server_close()
            raise

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Avoid HTTPServer.server_bind() doing a reverse DNS lookup.
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address

    def process_request(self, request, client_address):
        request.settimeout(12)
        if not self.clients.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Busy\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.clients.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.clients.release()

    def handle_error(self, request, client_address):
        pass  # client disconnected; do not dump request data or tracebacks

    def service_actions(self):
        self.jobs.expire()

    def server_close(self):
        try:
            if self.jobs is not None:
                self.jobs.close()
                self.jobs = None
        finally:
            super().server_close()  # close listener and join handlers before deleting files
            if self.root is not None:
                shutil.rmtree(self.root)
                self.root = None


def main():
    parser = argparse.ArgumentParser(description="仅在 127.0.0.1 运行 cheese-ocr API；Ctrl+C 退出")
    parser.add_argument("--port", type=int, default=1224, help="端口号（0 表示由系统分配）")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口超出范围")
    with LocalAPI(args.port) as api:
        print(json.dumps({"url": f"http://{HOST}:{api.server_port}",
                          "token_file": str(api.token_file)}, ensure_ascii=False), flush=True)
        print("仅供本机程序调用；请勿分享令牌。按 Ctrl+C 关闭并清理任务。", file=sys.stderr)
        try:
            api.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    if os.name == "nt" and not str(here.parent).isascii():
        os.chdir(here.parent)  # Resolve packaged model names before accepting requests.
    sys.path.insert(0, str(here))  # Python -I omits the script directory
    vendor = here.parent / "release-work" / "codes" / "vendor"
    if vendor.is_dir():
        sys.path.append(str(vendor))
    main()
