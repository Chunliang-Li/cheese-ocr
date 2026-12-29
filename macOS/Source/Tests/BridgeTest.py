#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
"""C ABI integration tests. Usage: python3 Tests/BridgeTest.py /path/to/libLayout.dylib"""
import ctypes as C
import json
import math
from pathlib import Path
import sys
import unittest

I, U = C.c_int32, C.c_uint8


class Box(C.Structure):
    _fields_ = [(name, I) for name in ("x", "y", "w", "h")]


class Hint(C.Structure):
    _fields_ = [("box", Box)] + [(name, I) for name in ("kind", "group", "row", "col", "rs", "cs")]


def configure(path):
    lib = C.CDLL(str(Path(path).resolve()))
    lib.cl_analyse.argtypes = [C.POINTER(U), I, I, C.POINTER(Box), I, C.POINTER(U),
                               I, C.POINTER(Hint), I]
    # c_char_p would lose the address we must pass to cl_release.
    lib.cl_analyse.restype = C.c_void_p
    lib.cl_markdown.argtypes = [I, I, C.POINTER(Hint), I, C.POINTER(U), I]
    lib.cl_markdown.restype = C.c_void_p
    lib.cl_release.argtypes = [C.c_void_p]
    lib.cl_release.restype = None
    return lib


class Sheet:
    """A small simulated scan with separate detector boxes and UTF-8 text."""

    def __init__(self, w=900, h=1200):
        self.w, self.h = w, h
        self.gray = bytearray([255]) * (w * h)
        self.lines = []

    def fill(self, x, y, w, h, value=19):
        if min(x, y, w, h) < 0 or x+w > self.w or y+h > self.h:
            raise ValueError((x, y, w, h))
        run = bytes([value]) * w
        for row in range(y, y+h):
            offset = row*self.w+x
            self.gray[offset:offset+w] = run

    def line(self, rect, text, known=True):
        x, y, w, h = rect
        for p in range(x, x+w-8, 11):
            self.fill(p, y, 8, h)
            self.fill(p+2, y+2, 4, h-4, 255)
        if known:
            self.lines.append((rect, text))

    def analyse(self, hints=()):
        pixels = (U * len(self.gray)).from_buffer(self.gray)
        boxes = (Box * len(self.lines))(*(Box(*r) for r, _ in self.lines))
        blob = b"".join(s.encode("utf-8") + b"\0" for _, s in self.lines)
        text = (U * len(blob)).from_buffer_copy(blob)
        array = (Hint * len(hints))(*hints)
        ptr = lib.cl_analyse(pixels, self.w, self.h, boxes, len(boxes), text, len(blob), array, len(hints))
        if not ptr:
            raise AssertionError("cl_analyse rejected a valid input")
        try:
            return json.loads(C.string_at(ptr))["blocks"]
        finally:
            lib.cl_release(ptr)


def vision_grid(group=27, nr=2, nc=2, x=80, y=240, dx=260, dy=86):
    hints = [Hint(Box(x, y, dx*nc, dy*nr), 2, group, 0, 0, nr, nc)]
    for r in range(nr):
        for c in range(nc):
            hints.append(Hint(Box(x+dx*c, y+dy*r, dx, dy), 3, group, r, c, 1, 1))
    return hints


def tables(blocks):
    return [b for b in blocks if b["kind"] == "table"]


def markdown(rows, cols, cells, payload):
    if isinstance(payload, list):
        payload = b"".join(t.encode("utf-8")+b"\0" for t in payload)
    texts = (U * len(payload)).from_buffer_copy(payload)
    spans = (Hint * len(cells))(*cells)
    ptr = lib.cl_markdown(rows, cols, spans, len(cells), texts, len(texts))
    if not ptr:
        return None
    try:
        return C.string_at(ptr).decode("utf-8")
    finally:
        lib.cl_release(ptr)


class BridgeTests(unittest.TestCase):
    def check_sources(self, sheet, blocks):
        # A line appears once either as a text block or within one table.
        # Cell backups are secondary lookups and do not constitute new lines.
        seen = []
        for block in blocks:
            if block["kind"] == "table":
                seen.extend(block["sourceLines"])
                rows, cols = block["rows"], block["cols"]
                slots = []
                for cell in block["cells"]:
                    self.assertTrue(set(cell["backup"]) <= set(block["sourceLines"]))
                    for r in range(cell["row"], cell["row"] + cell["rs"]):
                        for c in range(cell["col"], cell["col"] + cell["cs"]):
                            slots.append((r, c))
                    x, y, w, h = cell["box"]
                    for a, b, cw, ch in cell["crop"]:
                        self.assertTrue(cw > 0 and ch > 0)
                        self.assertTrue(x <= a and y <= b and a+cw <= x+w and b+ch <= y+h)
                self.assertCountEqual(slots, [(r,c) for r in range(rows) for c in range(cols)])
            elif block["kind"] != "figure":
                i = block["index"]
                self.assertEqual(block["box"], list(sheet.lines[i][0]))
                seen.append(i)
        self.assertEqual(sorted(seen), list(range(len(sheet.lines))))

    def test_contract(self):
        self.assertEqual((C.sizeof(Box), C.sizeof(Hint)), (16, 40))
        lib.cl_release(None)
        pixels = (U * 256)(*[255]*256)
        box, text = Box(2, 2, 7, 5), (U * 2)(65, 0)
        args = [pixels, 16, 16, C.pointer(box), 1, text, 2, None, 0]
        for index, value in ((0,None), (1,0), (1,8193), (2,-1), (3,None), (4,-1),
                             (4,8193), (5,None), (6,-1), (6,32000001), (6,0), (6,1),
                             (8,-1), (8,1), (8,16385)):
            with self.subTest(index=index, value=value):
                values = list(args)
                values[index] = value
                ptr = lib.cl_analyse(*values)
                try:
                    self.assertFalse(ptr)
                finally:
                    lib.cl_release(ptr)
        # Do not accept leftovers after the expected number of UTF-8 fields.
        extra = (U * 4)(65, 0, 66, 0)
        ptr = lib.cl_analyse(pixels, 16, 16, C.pointer(box), 1, extra, len(extra), None, 0)
        try:
            self.assertFalse(ptr)
        finally:
            lib.cl_release(ptr)
        self.assertEqual(Sheet(64, 64).analyse(), [])
        # An empty Swift buffer may pass nil when its count is zero.
        ptr = lib.cl_analyse(pixels, 16, 16, None, 0, None, 0, None, 0)
        self.assertTrue(ptr)
        try:
            self.assertEqual(json.loads(C.string_at(ptr)), {"blocks": []})
        finally:
            lib.cl_release(ptr)

    def test_reading_order(self):
        page = Sheet()
        page.line((71, 29, 163, 14), "语言学论丛")
        page.line((181, 111, 557, 33), "汉语方言中的声调")
        expected = [0, 1]
        for y in [216, 592]:
            start = len(page.lines)
            for j in range(4):
                page.line((474, y + 35*j, 342 - 9*j, 20), "右栏 [tɕʰi⁵⁵]、[ɛn̩]。")
                page.line((65, y + 3 + 35*j, 337 - 5*j, 20), "左栏 [ŋaː]、[ɛ̃]。")
            expected.extend(range(start+1, start+8, 2))
            expected.extend(range(start, start+8, 2))
            if y == 216:
                expected.append(len(page.lines))
                page.line((109, 431, 690, 27), "第二节　韵母与声调的配合")
        expected.append(len(page.lines))
        page.line((425, 1160, 53, 14), "— 38 —")
        blocks = page.analyse()
        self.check_sources(page, blocks)
        self.assertEqual([b["index"] for b in blocks], expected)
        self.assertEqual([blocks[i]["kind"] for i in (0, 1, 10, -1)],
                         ["header", "title", "heading", "pageNumber"])

    def test_ruled_spans_multiline_and_blanks(self):
        sheet = Sheet(700, 640)
        sheet.line((177, 48, 221, 16), "表 1　声母及例字")
        # Four rows and three columns; the top-left spans two columns, and
        # the cell below spans two rows. There is no text in the last row.
        for y in (83, 160, 320, 400):
            sheet.fill(50, y, 483, 3, 120)
        sheet.fill(210, 240, 323, 3, 120)
        for x in (50, 370, 530):
            sheet.fill(x, 83, 3, 320, 120)
        sheet.fill(210, 160, 3, 243, 120)
        sheet.line((112, 106, 141, 16), "发音部位")
        sheet.line((394, 106, 80, 16), "例字")
        sheet.line((79, 211, 104, 16), "舌面前音")
        sheet.line((231, 173, 66, 15), "[tɕ]")
        sheet.line((231, 207, 76, 15), "[tɕʰ]")
        sheet.line((391, 182, 74, 15), "鸡、七")
        sheet.line((258, 268, 65, 15), "[ɕ]")
        # Detection missed this cell. The bridge should still find its pixels.
        sheet.line((400, 267, 50, 15), "西", known=False)
        sheet.line((69, 491, 454, 16), "表中只列了三个例字。")
        # Good but contradictory hints must not override explicit ruled lines.
        for hints in ([], vision_grid(x=52, y=86, dx=240, dy=156)):
            blocks = sheet.analyse(hints)
            self.check_sources(sheet, blocks)
            self.assertEqual([b["kind"] for b in blocks], ["caption", "table", "text"])
            table, = tables(blocks)
            self.assertEqual((table["rows"], table["cols"], table["ruled"]), (4, 3, True))
            cells = {(c["row"],c["col"]):c for c in table["cells"]}
            self.assertEqual(len(cells), 10)
            self.assertEqual((cells[0,0]["cs"], cells[1,0]["rs"]), (2, 2))
            self.assertEqual(cells[1,1]["backup"], [4, 5])
            a, b = cells[1,1]["crop"]
            self.assertLess(a[1]+a[3], b[1])
            self.assertEqual(len(cells[2,2]["crop"]), 1)
            self.assertEqual(cells[2,2]["backup"], [])
            for col in range(3):
                self.assertEqual(cells[3,col]["crop"], [])
                self.assertEqual(cells[3,col]["backup"], [])

    def test_complete_and_incomplete_vision(self):
        sheet = Sheet()
        sheet.line((181, 143, 353, 18), "语音调查")
        sheet.line((127, 275, 110, 19), "声母")
        sheet.line((417, 275, 120, 19), "韵母")
        sheet.line((127, 359, 118, 19), "[tɕʰ]")
        sheet.line((417, 359, 116, 19), "[i]")
        sheet.line((78, 624, 550, 18), "说明文字")
        sheet.line((78, 711, 554, 18), "保留列表标记")
        labels = [Hint(Box(166, 130, 411, 45), 1, 3),
                  Hint(Box(64, 611, 620, 48), 4, 33),
                  Hint(Box(64, 692, 630, 68), 5, 92)]
        good = vision_grid()
        blocks = sheet.analyse(labels + list(reversed(good)))
        self.check_sources(sheet, blocks)
        self.assertEqual([b["kind"] for b in blocks], ["title","table","text","list"])
        self.assertEqual(blocks[2]["paragraph"], 33)
        t, = tables(blocks)
        self.assertFalse(t["ruled"])
        self.assertEqual(t["sourceLines"], [1,2,3,4])
        self.assertEqual([c["backup"] for c in t["cells"]], [[1],[2],[3],[4]])
        self.assertTrue(all(len(c["crop"]) == 1 for c in t["cells"]))
        # A missing cell, inconsistent row/column spans or an invalid bounding
        # box must not suppress the corresponding standalone OCR results.
        malformed = [good[:-1], good[1:], good[:1], good[:-1] + [good[1]]]
        for attr, value in (("row",-1), ("col",2), ("rs",2), ("cs",0),
                            ("box",Box(720,616,90,50)), ("group",91),
                            # A logically different cell cannot reuse another physical region.
                            ("box",good[1].box)):
            hints = vision_grid()
            setattr(hints[2], attr, value)
            malformed.append(hints)
        for n, hints in enumerate(malformed):
            with self.subTest(case=n):
                result = sheet.analyse(labels + hints)
                self.check_sources(sheet, result)
                self.assertFalse(tables(result))

    def test_vision_groups_and_merged_cells(self):
        sheet = Sheet()
        sheet.line((109, 271, 312, 18), "合并的表头")
        sheet.line((136, 360, 125, 18), "送气")
        sheet.line((429, 360, 89, 18), "不送气")
        sheet.line((97, 531, 523, 20), "第二张表只填写了一个格。")
        sheet.line((115, 708, 100, 20), "[tɕʰ]")
        first = vision_grid(group=1)
        # A merged cell may be enumerated more than once by the source API.
        first[1].cs = 2
        first[1].box = Box(80, 240, 520, 86)
        first[2] = first[1]
        second = vision_grid(group=2, y=680)
        blocks = sheet.analyse(second + first)
        self.check_sources(sheet, blocks)
        one, two = tables(blocks)
        self.assertEqual(one["sourceLines"], [0,1,2])
        self.assertEqual(len(one["cells"]), 3)
        self.assertEqual(one["cells"][0]["cs"], 2)
        self.assertEqual(two["sourceLines"], [4])
        self.assertEqual([len(c["crop"]) for c in two["cells"]], [1,0,0,0])

    def test_fallback_unruled(self):
        sheet = Sheet(700, 630)
        for row in range(5):
            for col in range(3):
                if (row, col) != (2, 1):
                    sheet.line((74 + col*205, 106 + row*40, 43 + row*2, 16), "[m̩]")
        hints = vision_grid(nr=5, nc=3, x=50, y=97, dx=187, dy=40)
        hints.pop()
        blocks = sheet.analyse(hints)
        self.check_sources(sheet, blocks)
        t, = tables(blocks)
        self.assertEqual((t["rows"], t["cols"], t["ruled"]), (5,3,False))
        self.assertEqual(t["cells"][7]["crop"], [])
        self.assertEqual(sum(len(c["crop"]) for c in t["cells"]), 14)

    def test_parallel_exercises_are_columns_not_cells(self):
        # Compact, regularly spaced paragraphs from the two-column IPA sample.
        # Submit them in row order, so the result must actually reorder them.
        for left, right in [
            (["一、声母辨音", "先读左栏的三组例字。", "第一组 八 [pa] 趴 [pʰa]", "第二组 搭 [ta] 他 [tʰa]"],
             ["二、声调辨音", "再读右栏的四个音节。", "第一声 妈 [ma⁵⁵]", "第二声 麻 [ma³⁵]"]),
            (["We tested the vowels.", "Which pair was different?", "Now play the tape.", "Compare both words."],
             ["Begin with the tones.", "Say the last example.", "Record your answer.", "Listen once more."]),
        ]:
            sheet = Sheet()
            for row, (a, b) in enumerate(zip(left, right)):
                sheet.line((110, 260+row*43, 144, 26), a)
                sheet.line((486, 260+row*43, 140, 26), b)
            models = []
            for kind in (20,21):
                proposal = vision_grid(group=-11, nr=4, x=80, y=252, dx=325, dy=43)
                proposal[0].kind = kind
                models.append(proposal)
            for hints in ([], vision_grid(nr=4, x=80, y=252, dx=325, dy=43), *models):
                result = sheet.analyse(hints)
                self.check_sources(sheet, result)
                self.assertFalse(tables(result))
                self.assertEqual([b["index"] for b in result], [0,2,4,6,1,3,5,7])

    def test_two_column_word_list_is_still_a_table(self):
        for gloss in (["阴平", "阳平", "上声", "去声"],
                      ["Read the first word.", "Read the second word.", "Read the third word.", "Read the last word."]):
            sheet = Sheet()
            for row, word in enumerate(["妈 [ma⁵⁵]", "麻 [ma³⁵]", "马 [ma²¹⁴]", "骂 [ma⁵¹]"]):
                sheet.line((110, 260+row*43, 144, 26), word)
                sheet.line((486, 260+row*43, 140, 26), gloss[row])
            result = sheet.analyse()
            self.check_sources(sheet, result)
            t, = tables(result)
            self.assertEqual((t["rows"], t["cols"], t["ruled"]), (4, 2, False))

    def test_figure_with_ipa(self):
        sheet = Sheet(800,1100)
        sheet.line((60,80,650,20), "单音节的基频曲线。")
        sheet.fill(150,205,3,250)
        sheet.fill(150,452,450,3)
        for x in range(160,590):
            sheet.fill(x,350+int(50*math.sin(x*.023)),2,3)
        sheet.line((120,228,25,16), "55")
        sheet.line((281,238,46,16), "tɕʰ")
        sheet.line((360,458,40,16), "秒")
        sheet.line((275,493,185,20), "Fig. 2 Tone contours")
        sheet.line((312,263,110,16), "上声 tɕʰiɑŋ")
        blocks = sheet.analyse()
        self.check_sources(sheet, blocks)
        self.assertEqual(len([b for b in blocks if b["kind"]=="figure"]), 1)
        self.assertEqual([b["index"] for b in blocks if b["kind"]=="caption"], [4])
        model = [Hint(Box(120,205,480,269), 14), Hint(Box(150,205,449,250), 14)]
        blocks = sheet.analyse(model)
        self.check_sources(sheet, blocks)
        self.assertEqual([b["box"] for b in blocks if b["kind"]=="figure"], [[120,205,480,269]])

    def test_semantics_and_paragraphs(self):
        sheet = Sheet()
        rows = [(8,38,"研究报告","header"), (15,145,"综合调查","title"),
                (6,230,"研究方法","heading"), (16,312,"这里是正文。","text"),
                (10,405,"55","text"), (11,495,"基频分布","caption"),
                (13,594,"E(x)","formula"), (12,720,"赵元任","reference"),
                (7,889,"本次调查仅限市区。","footnote"), (9,1112,"刊物信息","footer"),
                (10,1166,"第 56 页","pageNumber")]
        hints = [Hint(Box(30,110,812,308), 16, 52), Hint(Box(30,220,812,160), 4, 36),
                 Hint(Box(35,189,802,95), 12), Hint(Box(55,120,805,51), 5)]
        for n,(kind,y,label,_) in enumerate(rows):
            rect = (100, y, 78 if kind == 10 else 441, 19)
            sheet.line(rect, label)
            hints.append(Hint(Box(*rect), kind, 201+n))
        for supplied in (hints, list(reversed(hints))):
            blocks = sheet.analyse(supplied)
            self.check_sources(sheet, blocks)
            by_id = {b["index"]: b for b in blocks}
            self.assertEqual([by_id[n]["kind"] for n in range(len(rows))], [x[3] for x in rows])
            self.assertEqual(by_id[3]["paragraph"], 204)

    def test_model_table_priority_and_fallback(self):
        sheet = Sheet(700, 650)
        for x in (80,240,400,560):
            sheet.fill(x,200,2,242)
        for y in (200,280,360,440):
            sheet.fill(80,y,482,2)
        sheet.line((110,225,92,15), "送气音")
        sheet.line((418,384,90,16), "[tɕʰ]")
        original, = tables(sheet.analyse())
        self.assertEqual((original["rows"],original["cols"],original["ruled"]), (3,3,True))
        self.assertNotIn("modelGroup", original)
        apple = vision_grid(nr=3,nc=2,x=80,y=200,dx=240,dy=80)
        # A model figure cannot conceal a selected table. The second figure is
        # adjacent and its slight detector bleed should be clipped.
        figures = [Hint(Box(50,172,530,305),14), Hint(Box(91,436,420,140),14)]
        for kind, wired in [(20,True),(21,False)]:
            model = vision_grid(group=-3,nr=2,nc=2,x=80,y=200,dx=240,dy=120)
            model[0].kind = kind
            for hints in (apple+model, model+apple, list(reversed(model))):
                blocks = sheet.analyse(hints+figures)
                self.check_sources(sheet, blocks)
                t, = tables(blocks)
                self.assertEqual((t["modelGroup"],t["rows"],t["cols"],t["ruled"]), (-3,2,2,wired))
                self.assertEqual([b["box"] for b in blocks if b["kind"]=="figure"], [[91,440,420,136]])
            # Without the final model cell, the visible 3x3 grid wins.
            fallback, = tables(sheet.analyse(apple+model[:-1]))
            self.assertNotIn("modelGroup", fallback)
            self.assertEqual((fallback["rows"],fallback["cols"],fallback["ruled"]), (3,3,True))
            # Without a physical grid, the same invalid model should leave Vision intact.
            vision, = tables(Sheet().analyse(apple+model[:-1]))
            self.assertNotIn("modelGroup", vision)
            self.assertEqual((vision["rows"],vision["cols"],vision["ruled"]), (3,2,False))

    def test_markdown_roundtrip(self):
        # Use cells returned by cl_analyse instead of assuming bridge order.
        page = Sheet()
        model = vision_grid()
        model[1].cs = 2
        model[1].box = Box(80, 240, 520, 86)
        del model[2]
        table, = tables(page.analyse(model))
        spans = [Hint(Box(*c["box"]), 3, 0, c["row"], c["col"], c["rs"], c["cs"])
                 for c in table["cells"]]
        data = ["声母 & 韵母", "", "tɕʰi⁵⁵\nn̩", "ɛ̃<ɔ̃"]
        html = markdown(2, 2, spans, data)
        self.assertIn('<th colspan="2">声母 &amp; 韵母</th>', html)
        self.assertIn("<td>tɕʰi⁵⁵<br>n̩</td><td>ɛ̃&lt;ɔ̃</td>", html)
        # A manual correction to a covered slot must be retained after flattening.
        data[1] = "用户补录"
        edited = markdown(2, 2, spans, data)
        self.assertIn("| 声母 &amp; 韵母 | 用户补录 |", edited)
        self.assertNotIn("<table>", edited)
        plain = vision_grid()[1:]
        result = markdown(2, 2, plain, ["例字", "音值", "鸡|七", "tɕi⁵⁵ ǀ tɕʰi⁵⁵"])
        self.assertEqual(result, "| 例字 | 音值 |\n| --- | --- |\n| 鸡\\|七 | tɕi⁵⁵ ǀ tɕʰi⁵⁵ |")

    def test_markdown_failures(self):
        plain = vision_grid()[1:]
        data = b"a\0b\0c\0d\0"
        for malformed in [data[:-1], data+b"\0", b"", b"a\0\0b"]:
            self.assertIsNone(markdown(2, 2, plain, malformed))
        for rows, cols in [(0,2), (2,0), (1,2), (513,2), (2,129)]:
            self.assertIsNone(markdown(rows, cols, plain, data))
        self.assertIsNone(markdown(2, 2, plain[:-1], data))
        plain[0].cs = 2
        self.assertIsNone(markdown(2, 2, plain, data))
        plain[0].cs = 0
        self.assertIsNone(markdown(2, 2, plain, data))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    lib = configure(sys.argv.pop(1))
    unittest.main()
