"""Ling45 CPU: multi-head line reading and optional pixel-driven grid refinement."""
import numpy as np
from . import body as b
from .matrix import TableReader, segments


class Reader:
    def __init__(self, nets, cfg):
        self.cfg = cfg
        self.nets = nets
        self.vis = b.Vision(nets)
        self.layout = TableReader(nets)
        if len(b.ABC) != cfg["num_classes"] or len(b.HAN) != 18135:
            raise ValueError("Ling45 字表与模型不一致")

    def _aux(self, blocks, grays):
        b.side_check(self.nets["side"], blocks, grays)
        b.add_sounds(self.nets["shape"], blocks, grays)
        b.add24(self.nets["apex"], blocks, grays)
        b.evidence25(self.nets["margin"], blocks, grays)

    def _batch(self, images):
        nets, rules = self.nets, b.RULES
        parts = b.apply_models(self.vis, nets["boundary"], images, self._aux)
        v25 = [b.decode25(row, rules["level"]) for row in parts]
        checks = b.sense36(images, v25, None, nets["phon36"], rules["photo"])
        v36 = [b.merge36(row, rules["v36"]) for row in checks]
        checks = b.evidence37(images, v36, nets["phon21"], nets["phon40"])
        base = [b.active40(row, rules["v40"]) for row in checks]

        # Only the three-view zones can participate in apply44. Unused raw
        # predictions from the research audit are not needed for inference.
        ids, batch = [], []
        for i, (img, text) in enumerate(zip(images, base, strict=True)):
            if b.zones37(text) and img.shape[1] <= 24 * img.shape[0]:
                ids.append(i)
                batch.extend(b.views(img))
        if ids:
            paths = [b.decode31(nets[name], batch) for name in ("phon21", "phon40", "phon44")]
            for j, i in enumerate(ids):
                row = base[i]
                zones = [[b.details41(p, "[" in row) for p in path[j * 3:j * 3 + 3]] for path in paths]
                base[i], _ = b.apply44({"base": row, "zones": zones}, rules["v44"])
        return base

    def recognize(self, crops):
        if self.vis is None:
            raise RuntimeError("Ling45 识别器已经关闭")
        texts = [""] * len(crops)
        ids = [i for i, im in enumerate(crops) if im is not None and min(im.shape[:2]) > 1]
        for start in range(0, len(ids), 96):
            sub = ids[start:start + 96]
            images = [b.bgr(crops[i]) for i in sub]
            for i, text in zip(sub, self._batch(images), strict=True):
                texts[i] = text
        return texts

    def refine(self, image, boxes, texts):
        """Return corrected text in source order and the independent reading permutation."""
        if len(boxes) != len(texts):
            raise ValueError("文字与检测框数量不符")
        if image is None or len(boxes) < 8:
            return list(texts), list(range(len(texts)))
        h, w = image.shape[:2]
        xyxy = np.asarray(boxes).reshape(-1, 4)
        xyxy = np.clip(np.rint(xyxy), 0, [w, h, w, h]).astype(np.int32).tolist()
        result = self.layout.infer(image, xyxy, list(texts))
        return result["final"], result["order"]

    def align(self, image, ocr):
        """Adapt auto-rotated crops before the layout engine builds its block map."""
        source = ocr["rec_boxes"]
        if len(source) < 8:
            return
        h, w = image.shape[:2]
        boxes = np.clip(np.rint(source), 0, [w, h, w, h]).astype(np.int32).tolist()
        out = self.layout.infer(image, boxes, ocr["rec_texts"], rotated=True)
        if not out["active"]:
            return
        text = out["final"]
        joined, absorbed = {}, set()
        # A long stack and a detached last/first character can occupy one cell.
        # Require a second read of their union to confirm both pieces exactly.
        for i, word, evidence in out["stacks"]:
            if not word or word != text[i]:
                continue
            left, top, right, bottom = boxes[i]
            width = right - left
            for j, (x, y, a, z) in enumerate(boxes):
                suffix = text[j].strip()
                if j == i or j in absorbed or len(suffix) != 1 or suffix not in b.HSET:
                    continue
                if max(abs(x - left), abs(a - right)) > 0.35 * width:
                    continue
                if not 0.55 * width <= z - y <= 1.5 * width:
                    continue
                if not -0.5 * width <= max(y - bottom, top - z) <= 0.45 * width:
                    continue
                l, t, r, d = min(x, left), min(y, top), max(a, right), max(z, bottom)
                if any(t < line < d and lo <= (l + r) / 2 <= hi for line, lo, hi in out["grid"][0]):
                    continue
                tiles = segments(b.gray29(image[t:d, l:r]))
                label, _ = self.layout.vertical(tiles)
                if label == (word + suffix if y > top else suffix + word):
                    joined[i] = [l, t, r, d]
                    text[i] = label
                    absorbed.add(j)
                    break
        order = [i for i in out["order"] if i not in absorbed]
        ocr["rec_texts"] = [text[i] for i in order]
        coords = [joined.get(i, source[i]) for i in order]
        ocr["rec_boxes"] = np.asarray(coords, dtype=source.dtype) if isinstance(source, np.ndarray) else coords
        for key in ("rec_polys", "dt_polys", "rec_scores", "textline_orientation_angles", "vis_fonts"):
            old = ocr.get(key)
            if old is None or len(old) != len(source):
                continue
            aligned = []
            for i in order:
                item = old[i]
                if i in joined and key in ("rec_polys", "dt_polys"):
                    l, t, r, d = joined[i]
                    quad = [[l, t], [r, t], [r, d], [l, d]]
                    item = np.asarray(quad, dtype=item.dtype) if isinstance(item, np.ndarray) else quad
                aligned.append(item)
            ocr[key] = aligned

    def close(self):
        self.layout = self.vis = self.nets = None
