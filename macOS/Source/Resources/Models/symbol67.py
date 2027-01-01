"""Whole-scan visual review for the CPU test build. Original results remain auditable."""
import importlib
import math
import os
from html import escape

MARKS = {"prime": "′", "quote": "‘", "ipa": "ʰ"}


def apply(image, ocr, reader, options, warnings):
    texts = list(ocr["rec_texts"])
    if len(texts) != len(ocr["rec_boxes"]) or not texts:
        return texts, []
    mark = MARKS.get(options.get("aspiration67", "prime"))
    policy = [("asp67", "送气", bool(mark)), ("star67", "星号", options.get("star67", True)),
              ("tail67", "末尾调值", options.get("tail67", True)),
              ("pinyin67", "普通话拼音", options.get("pinyin67", True))]
    changes = []
    for name, label, enabled in policy:
        if enabled is not True:
            continue
        try:
            support = importlib.import_module(name)
            if name == "asp67":
                # The isolated worker has exactly one inference owner; set it for every job.
                support.MARK = mark
            view = dict(ocr, rec_texts=texts.copy())
            candidates = support.propose(image, view, reader)
            pending = {}
            for event in candidates:
                i, old, new = (event[k] for k in ("i", "old", "new"))
                if type(i) is not int or i in pending or not 0 <= i < len(texts) or old != texts[i]:
                    raise ValueError("重复或错位的识别框")
                # Do not let a Mandarin tone repair overwrite an explicit accent.
                if name == "pinyin67" and not old.isascii():
                    continue
                if old == new:
                    continue
                if (not isinstance(new, str) or not new.strip() or len(new) > len(old)+16
                        or any(x in new for x in ("\r", "\n", "\0", chr(0x56D7)))):
                    raise ValueError("不合规的行内容")
                item = dict(i=i, old=old, new=new, method=name)
                score = event.get("score")
                if score is not None and math.isfinite(float(score)):
                    item["score"] = round(float(score), 5)
                pending[i] = item
            for i, item in pending.items():
                texts[i] = item["new"]
                changes.append(item)
        except Exception as error:
            warnings.append(f"{label}复核未应用（{type(error).__name__}），请检查原图")
    return texts, changes


def review(image, result, reader, options, warnings):
    data = result.json["res"]
    if (os.getenv("LING_VISUAL_REVIEW") == "0" or data.get("symbol_review_v1")
            or data.get("parsing_res_list") or data.get("table_res_list")
            or data.get("visual_review_v1", {}).get("whole_image")):
        return
    ocr = data["overall_ocr_res"]
    texts, changes = apply(image, ocr, reader, options, warnings)
    if not changes:
        return
    audit = {"version": 1, "changes": changes}
    rewritten = "  \n".join(escape(s) for s in texts)
    result.json["res"] = dict(data, overall_ocr_res=dict(ocr, rec_texts=texts), symbol_review_v1=audit)
    result.markdown = dict(result.markdown, markdown_texts=rewritten)
