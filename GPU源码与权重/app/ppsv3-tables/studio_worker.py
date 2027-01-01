"""Private JSON-lines control channel. One inference owner; no background network listener."""
from pathlib import Path
import sys, os, json, time, gc, csv
from contextlib import closing

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
if (ROOT/"release-work").is_dir():
    for group in ("codes", "books"):
        sys.path.append(str(ROOT/"release-work"/group/"vendor"))
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
os.environ.setdefault("FLAGS_use_mkldnn", "0")
_engine = None
_key = None


def unload():
    global _engine, _key
    if _engine is not None:
        _engine.close()
        _key = _engine = None
        gc.collect()


def get_engine(device, mode, emit):
    global _engine, _key
    if device not in ("cpu", "auto") or mode != "text":
        raise ValueError("无效的运行参数")
    if _engine is not None and getattr(_engine, "device_failed", False):
        unload()
    if _key == (device, mode):
        emit({"event": "phase", "text": _engine.cfg.get("device_note") or "复用上次的识别引擎"})
        return _engine
    from local_recognizer import text_runner
    emit({"event": "phase", "text": "正在加载本地识别引擎，首次运行需要一些时间"})
    unload()
    _engine = text_runner(device, notify=emit)
    _key = device, mode
    return _engine


def per_page(folder, index):
    for row in index:
        src = folder / row["file"]
        if src.resolve().parent != folder.resolve():
            raise ValueError("输出路径错误")
        data = json.loads(src.read_bytes())["overall_ocr_res"]
        boxes = data.get("rec_boxes", [])
        for i, line in enumerate(data.get("rec_texts", [])):
            yield {"page": row["page"], "line": i+1, "text": line, "box": boxes[i] if i<len(boxes) else []}


def tables(folder, index):
    with (folder/"lines.jsonl").open("x",encoding="utf8") as dest, (folder/"lines.csv").open("x",encoding="utf-8-sig",newline="") as sheet:
        writer = csv.writer(sheet)
        writer.writerow(["页", "框号", "原文（防公式注入）", "边界坐标"])
        for row in per_page(folder, index):
            print(json.dumps(row,ensure_ascii=False), file=dest)
            s = row["text"]
            if s.lstrip().startswith(("=", "+", "-", "@")) or s.startswith(("\t", "\r", "\n")):
                s = "'"+s
            writer.writerow([row["page"],row["line"],s,json.dumps(row["box"])])


def process(req, emit, cancelled, paused):
    from pdf_document import run_document, Cancelled, PageSource
    src = Path(req["path"]).resolve(strict=True)
    out = Path(req["out"]).resolve()
    if not src.is_file() or out.exists():
        raise ValueError("请选择有效文件和新的输出位置")
    mode = req.get("mode", "text")
    if mode != "text":
        raise ValueError("CPU 精简版仅支持快速文字")
    strategy = req.get("strategy", "scan")
    restore = req.get("restore_layout", True) if strategy == "scan" else False
    if not isinstance(restore, bool):
        raise ValueError("restore_layout 必须是布尔值")
    dpi = int(req.get("dpi", 200))
    pages = req.get("pages") or None
    password = req.get("password") or ""
    if not 72 <= dpi <= 400:
        raise ValueError("分辨率需在 72–400 DPI 之间")
    if strategy not in ("scan", "native", "mixed", "images"):
        raise ValueError("未知的提取方式")
    suffix = src.suffix.lower()
    if suffix not in (".pdf", ".xps", ".epub", ".mobi", ".fb2", ".cbz", ".oxps"):
        strategy = "scan"
        password = ""
        if suffix not in (".tiff", ".tif", ".gif", ".webp"):
            pages = None
    extended = suffix in (".epub", ".mobi", ".xps", ".oxps", ".fb2", ".cbz") or password or strategy != "scan"
    if not extended:
        with closing(PageSource(src, pages, dpi)) as probe:
            probe.open()
    start = time.monotonic()
    if cancelled():
        raise Cancelled("已取消")
    def progress(row, done, count):
        nonlocal reported_note
        note = row.get("device_note", "")
        if note and note != reported_note:
            emit(dict(event="phase", text=note))
            reported_note = note
        emit(dict(event="page", page=row["page"], done=done, total=count, lines=row.get("lines",0),
                  width=row.get("width"),height=row.get("height"),tables=row.get("tables",0),
                  warnings=row.get("warnings", []), seconds=round(time.monotonic()-start,2)))
    def started(n, total):
        emit(dict(event="start", total=n, source_pages=total))
    options = dict(progress=progress, started=started, cancelled=cancelled, paused=paused,
                   explain=True, preview=req.get("preview", False), areas=req.get("areas") or [])
    if strategy == "scan" and restore:
        options["restore_layout"] = True
    runner = None if strategy == "native" else get_engine(req.get("device", "auto"), mode, emit)
    reported_note = runner.cfg.get("device_note", "") if runner else ""
    if cancelled():
        raise Cancelled("已取消")
    emit(dict(event="phase", text="正在提取文档原文" if not runner else "正在识别首选页"))
    if extended:
        import book_tools
        options["password"] = password
        index = book_tools.process(src, out, pages, dpi, "full" if strategy=="scan" else strategy, runner, options)
    else:
        index = run_document(runner, src, out, pages, dpi, **options)
    tables(out, index)
    cfg = runner.cfg if runner else {}
    return dict(out=str(out), pages=len(index), seconds=round(time.monotonic()-start, 3),
                lines=sum(r.get("lines",0) for r in index), device=cfg.get("device", "native"),
                backend=cfg.get("backend", ""), device_note=cfg.get("device_note", ""))


def execute(req, emit, cancelled, paused):
    action = req.get("op", "ocr")
    if action == "ocr":
        return process(req, emit, cancelled, paused)
    if action == "searchable":
        import book_tools
        dest=Path(req["dest"])
        book_tools.searchable(Path(req["path"]),Path(req["out"]),dest,req.get("password", ""),mode=req.get("pdf_mode","layered"))
        return dict(file=str(dest))
    if action == "decode":
        from symbol_codes import decode
        return dict(codes=decode(Path(req["path"])))
    if action == "generate":
        from symbol_codes import generate
        import base64
        target = Path(req["dest"])
        generate(req["text"],target,req.get("level","M"),req.get("kind","QRCode"))
        return dict(file=str(target), png=base64.b64encode(target.read_bytes()).decode("ascii"))
    if action == "preview":
        from pdf_document import PageSource
        import base64, cv2
        src=Path(req["path"])
        with closing(PageSource(src,None,120)) as source:
            source.open()
            img,_=source.read(int(req.get("page",1)))
        ratio=min(1.,1280/max(img.shape[:2]))
        if ratio<1: img=cv2.resize(img,None,fx=ratio,fy=ratio,interpolation=cv2.INTER_AREA)
        ok,jpg=cv2.imencode(".jpg",img)
        if not ok: raise ValueError("预览生成失败")
        return dict(jpg=base64.b64encode(jpg).decode("ascii"),total=source.count)
    raise ValueError("不支持的操作")


class Commands:
    """Poll only at document boundaries, leaving no thread blocked in Windows CRT calls."""
    def __init__(self):
        import ctypes as ct, msvcrt
        from ctypes import wintypes as wt
        from collections import deque
        self.ready=deque()
        self.control={}
        self.pending=bytearray()
        self.fd=sys.stdin.fileno()
        self.handle=msvcrt.get_osfhandle(self.fd)
        self.count=wt.DWORD()
        self.peek=ct.WinDLL("kernel32",use_last_error=True).PeekNamedPipe
        self.peek.argtypes=[wt.HANDLE,wt.LPVOID,wt.DWORD,wt.LPVOID,ct.POINTER(wt.DWORD),wt.LPVOID]
        self.peek.restype=wt.BOOL
        self.closed=False

    def pull(self):
        import ctypes as ct
        while not self.closed:
            if not self.peek(self.handle,None,0,None,ct.byref(self.count),None):
                self.closed=True
                return
            if not self.count.value:return
            block=os.read(self.fd,min(65536,self.count.value))
            if not block:
                self.closed=True
                return
            self.pending.extend(block)
            if len(self.pending)>1048576:raise ValueError("单条指令超长")
            while b"\n" in self.pending:
                pos=self.pending.index(10)
                req=json.loads(self.pending[:pos]);del self.pending[:pos+1]
                key=req["id"]
                if "control" in req:
                    if key in self.control and self.control[key]!="stop":self.control[key]=req["control"]
                else:
                    self.ready.append(req);self.control[key]="run"

    def state(self,key):
        self.pull()
        return "stop" if self.closed else self.control.get(key)


def main():
    pipe=sys.stdout
    sys.stdout=sys.stderr
    inbox=Commands()
    idle=time.monotonic()
    while not inbox.closed:
        inbox.pull()
        if not inbox.ready:
            if _engine is not None and time.monotonic()-idle>180:unload()
            time.sleep(.075)
            continue
        req=inbox.ready.popleft()
        job=req["id"]
        def emit(msg):
            print("@ling "+json.dumps(dict(msg,id=job),ensure_ascii=False,allow_nan=False),file=pipe,flush=True)
        def stopped():return inbox.state(job)=="stop"
        def paused():return inbox.state(job)=="pause"
        try:
            if stopped():
                emit(dict(event="cancelled"))
            else:
                emit(dict(event="begin"))
                result=execute(req, emit, stopped, paused)
                emit(dict(event="done", **result))
                del result
        except Exception as exc:
            if stopped():
                emit(dict(event="cancelled"))
            else:
                error=str(exc)[:500] or type(exc).__name__
                if req.get("password"):error=error.replace(req["password"],"***")
                emit(dict(event="error", error=error))
        finally:
            idle=time.monotonic()
            inbox.control.pop(job,None)
            req.clear()
    unload()


if __name__ == "__main__":
    main()
