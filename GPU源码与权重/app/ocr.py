"""Local PDF document parsing and legacy image OCR with the same verified recognizer."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "ppsv3-tables"))
from local_recognizer import (DEFAULT, DEFAULT_VIEWS, ENGINE, PROFILES, VIEW_MODES, WEIGHT,
                              decode, engine, load_recognizer)


def main():
    parser = argparse.ArgumentParser(description="本机离线 PDF、图片与文件夹识别，默认使用 cheese-ocr-V1 单视图。")
    parser.add_argument("images", nargs="+", type=Path, help="PDF、图片或文件夹（不递归）")
    parser.add_argument("--pages", help="PDF 物理页码，例如 1,3-5；默认全部")
    parser.add_argument("--dpi", type=int, default=200, help="PDF 渲染分辨率，默认 200，范围 72–400")
    parser.add_argument("--model", choices=PROFILES, default=DEFAULT, help="默认 cheese-ocr-V1；本发行版只提供该模型")
    parser.add_argument("--views", type=int, choices=VIEW_MODES, default=DEFAULT_VIEWS, help="默认 1 单视图；发行版请使用 1")
    parser.add_argument("--device", default="auto", choices=["auto", "gpu:0", "cpu"])
    parser.add_argument("--pipeline", choices=["structure", "text", "rows"], help="完整排版 / 快速文字 / 旧式图片行识别")
    parser.add_argument("--explain", action="store_true", help="另存音标原始码位，不改写文本")
    parser.add_argument("--out", type=Path, help="新的输出目录；默认自动创建")
    args = parser.parse_args()
    files = []
    for path in args.images:
        if not path.exists():
            parser.error(f"路径不存在：{path}")
        for f in (sorted(path.iterdir()) if path.is_dir() else [path]):
            if f.is_file() and f.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif", ".jfif"}:
                files.append(f.resolve())
            elif not path.is_dir():
                parser.error(f"不支持的输入：{f}")
    if not files or len(set(files)) != len(files):
        parser.error("未找到 PDF 或图片，或输入文件重复")
    pdfs = [f for f in files if f.suffix.lower() == ".pdf"]
    full = (ROOT / "ppsv3-tables/models/PP-DocLayout-L/inference.pdiparams").is_file()
    mode = args.pipeline or (("structure" if full else "text") if pdfs else "text" if args.model == DEFAULT else "rows")
    if mode == "rows" and (pdfs or args.pages or args.explain):
        parser.error("旧式行识别仅用于单帧图片，不支持页码或码位导出")
    if args.model == DEFAULT and args.views != 1:
        parser.error("cheese-ocr-V1 使用单视图，本发行版仅支持 --views 1")
    if mode == "structure" and not full:
        parser.error("当前为便携文字版，请装入版面和表格组件后再使用完整排版。")
    if not 72 <= args.dpi <= 400:
        parser.error("PDF 分辨率应在 72–400 DPI 之间")
    base = ROOT / ("output/pdf" if pdfs else "output/images" if mode != "rows" else "ppsv3-tables/out")
    prefix = (pdfs[0].stem + "-") if len(pdfs) == 1 else ""
    out = args.out or base / (prefix + args.model + datetime.now().strftime("-%Y%m%d-%H%M%S-%f"))
    if out.exists():
        parser.error("请使用新目录，以免覆盖既有识别结果")
    # Keep user paths absolute before choosing the local model working directory.
    if sys.platform == "win32" and not str(ROOT).isascii():
        import os
        out = out.absolute()
        os.chdir(ROOT)
    if mode != "rows":
        from pdf_document import process_pdfs, pdfium
        try:
            process_pdfs(files, out, args.device, args.model, args.pages, args.dpi, views=args.views,
                         mode=mode, explain=args.explain)
        except (pdfium.PdfiumError, ValueError) as exc:
            parser.error(str(exc))
        return
    from PIL import Image
    import cv2
    import numpy as np
    from page_front import PageFront
    from static_front import DET_MAX_SIDE
    for f in files:
        with Image.open(f) as im:
            if getattr(im, "n_frames", 1) != 1:
                parser.error(f"请先拆分多帧图像：{f}")
    model, cs, cfg = load_recognizer(args.device, args.model, args.views)
    print("model:", cfg["profile"], cfg["files"][WEIGHT], cfg["device"], cfg["mode"], cs.num_classes, flush=True)
    cv2.setNumThreads(1)
    models = Path("engine/models") if sys.platform == "win32" and not str(ROOT).isascii() else ENGINE / "models"
    front = PageFront(models, max_side=DET_MAX_SIDE)
    out.mkdir(parents=True, exist_ok=False)
    print("output:", out.resolve(), flush=True)
    summary = []
    for i, src in enumerate(files):
        im = cv2.imdecode(np.frombuffer(src.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise ValueError(f"无法读取：{src}")
        page = front.process(im)
        crops = [r["image"] for r in page["lines"]]
        texts = decode(model, cs, crops, cfg["mode"]) if crops else []
        row = engine.write_page(out, i, src, page["meta"], texts, cfg)
        summary.append(dict(row, model=cfg["profile"], weight=cfg["files"][WEIGHT], device=cfg["device"],
                            dictionary=cs.sha256, classes=cs.num_classes, views=cfg["views"], mode=cfg["mode"]))
        print(i + 1, "/", len(files), "lines:", len(texts), flush=True)
    with (out / "index.json").open("x", encoding="utf8") as fp:
        json.dump(summary, fp, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
