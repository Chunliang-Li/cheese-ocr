"""Conservative, whole-scan-only visual review. Never mutate the initial text list."""
from html import escape
import os
import cv2
from markdown_rows import rebuild_markdown


def _edits(image, original, reader, warnings):
    from collections import Counter
    from importlib import import_module
    proposals = []
    for name in ("chuan59", "vertical59", "square59"):
        try:
            module = import_module("visual59." + name)
            edits = module.propose(image, original, reader)
            if not all(0 <= r["i"] < len(original["rec_texts"]) and
                       r["old"] == original["rec_texts"][r["i"]] and r["new"].strip() and
                       "\n" not in r["new"] for r in edits):
                raise ValueError("原行不匹配")
            proposals.extend(dict(r, method=name) for r in edits)
        except Exception as exc:
            warnings.append(f"{name} 局部复核失败（{type(exc).__name__}），该项保留初读")
    counts = Counter(r["i"] for r in proposals)
    if any(n > 1 for n in counts.values()):
        warnings.append("局部判定重叠，相关行保留初读")
    return sorted((r for r in proposals if counts[r["i"]] == 1), key=lambda r: r["i"])


def refine(image, result, reader, warnings):
    if os.environ.get("LING_VISUAL_REVIEW") == "0":
        return
    data = result.json["res"]
    if data.get("visual_review_v1") or data.get("parsing_res_list") or data.get("table_res_list"):
        return
    original = data["overall_ocr_res"]
    whole = hint = None
    try:
        from visual59 import cover59
        whole = cover59.classify(image, original)
        hint = whole or cover59.suggest_image(image, original)
    except Exception as exc:
        warnings.append(f"图片复核失败（{type(exc).__name__}），保留文字")
    edits = [] if whole else _edits(image, original, reader, warnings)
    if not edits and not hint:
        return

    audit = dict(changes=edits, whole_image=bool(whole), figure=hint)
    ocr = dict(original, rec_texts=list(original["rec_texts"]))
    if whole:
        audit["source_ocr"] = original
        for key in ("dt_polys", "textline_orientation_angles", "rec_scores", "rec_polys", "rec_texts", "rec_boxes"):
            ocr[key] = []
    for item in edits:
        ocr["rec_texts"][item["i"]] = item["new"]
    updated = dict(data, overall_ocr_res=ocr, visual_review_v1=audit)
    text = "  \n".join(escape(s) for s in ocr["rec_texts"])
    images = {}
    if hint:
        from PIL import Image
        x, y, r, b = hint["box"]
        patch = image[y:b, x:r]
        key = "images/visual-review-asset.png"
        while key in text:
            key = "v-" + key
        images[key] = Image.fromarray(cv2.cvtColor(patch, cv2.COLOR_BGR2RGB))
        if not whole:
            text = rebuild_markdown(updated, text)
        text = f"![]({key})" + ("\n\n" + text if text else "")
        updated["parsing_res_list"] = [dict(block_label="image", block_content=key, block_bbox=hint["box"])]
        updated["layout_det_res"] = dict(boxes=[dict(label="image", coordinate=hint["box"])])
    # Publish both representations only once crop creation and every check have succeeded.
    result.json["res"] = updated
    result.markdown = dict(markdown_images=images, markdown_texts=text)
