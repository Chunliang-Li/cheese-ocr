"""Synthetic, offline checks: python -B -X utf8 tests/word_win_export.py"""
import ast
import io
import json
import runpy
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


HERE = Path(__file__).resolve().parent
CODE = (HERE.parent / "desktop/src/word_export.py").read_text(encoding="utf-8")
CMD = [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", CODE]
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
SRC = "images/page-00008-01.png"
HTML = f'<div style="text-align: center;"><img src="{SRC}" alt="甲 &amp; 乙" width="80%" /></div>'


def png(w=20, h=10, level=-1):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    head = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    pixels = zlib.compress((b"\0" + b"\x85" * w) * h, level)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", pixels) + chunk(b"IEND", b""))


def text(root):
    return "".join(node.text or "" for node in root.iter(W+"t"))


def style(p):
    return p.find(W+"pPr/"+W+"pStyle").get(W+"val")


class Export(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="word_win_合成 ", dir=HERE)
        self.addCleanup(t.cleanup)
        self.out = Path(t.name)
        self.put("index.json", [{"page": 8}])

    def put(self, name, data):
        p = self.out / name
        p.parent.mkdir(exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            s = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
            p.write_text(s + "\n", encoding="utf-8")
        return p

    def execute(self, file=False, fail=None, **options):
        source = json.dumps({"out": str(self.out), **options}, ensure_ascii=False).encode()
        if file:
            target = self.out / "word_win_合成.docx"
            with target.open("xb") as f:
                r = subprocess.run(CMD, input=source, stdout=f, stderr=subprocess.PIPE, timeout=20)
            data = target.read_bytes()
        else:
            r = subprocess.run(CMD, input=source, capture_output=True, timeout=20)
            data = r.stdout
        msg = r.stderr.decode()
        if fail:
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(fail, msg)
            self.assertNotIn("Traceback", msg)
            return
        self.assertEqual(r.returncode, 0, msg)
        self.assertEqual(msg, "")
        self.assertEqual(data[:4], b"PK\x03\x04")
        self.assertEqual(data[-22:-18], b"PK\x05\x06")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip(), [(x.filename, x.header_offset, x.flag_bits) for x in z.infolist()])
            self.assertEqual(len(set(z.namelist())), len(z.namelist()))
            self.parts = {k: z.read(k) for k in z.namelist()}
        self.xml = {k: ET.fromstring(v) for k, v in self.parts.items() if not k.endswith(".png")}
        for name in ("[Content_Types].xml", "_rels/.rels", "word/document.xml",
                     "word/styles.xml", "word/_rels/document.xml.rels"):
            self.assertIn(name, self.xml)
        root = self.xml["word/document.xml"]
        self.body = root.find(W+"body")
        self.assertEqual(self.body[-1].tag, W+"sectPr")
        self.assertEqual(self.body[-1].find(W+"pgSz").get(W+"w"), "11906")
        rels = {}
        for rel in self.xml["word/_rels/document.xml.rels"]:
            self.assertIsNone(rel.get("TargetMode"))
            self.assertIn("word/" + rel.get("Target"), self.parts)
            rels[rel.get("Id")] = rel.get("Target")
        for blip in root.iterfind(".//{*}blip"):
            self.assertIn(blip.get(R+"embed"), rels)
            self.assertIsNone(blip.get(R+"link"))
        self.data = data
        return text(root)

    def test_limit_and_index_order(self):
        ast.parse(CODE, feature_version=(3, 11))
        self.assertLessEqual(len(CODE), 27000)
        self.assertLess(len(subprocess.list2cmdline(CMD)), 32767)
        self.put("index.json", [{"page": 8, "file": "../ignored"}, {"page": 2}, {"page": 11}])
        self.put("page-00008.md", "# 原始标题\n\n读音 /t͡ɕɥɛn˥˩/ &amp; &lt;r&gt; 𠀀")
        self.put("page-00008.raw.txt", "不能覆盖版面")
        self.put("page-00002.raw.txt", "  # 原样 <k> &amp; ![文字](URL)  \n\t第二行\x03末")
        self.put("page-00011.json", {"overall_ocr_res": {"rec_texts": ["丙", "丁"]}})
        content = self.execute(file=True)
        self.assertEqual(content, "原始标题读音 /t͡ɕɥɛn˥˩/ & <r> 𠀀  # 原样 <k> &amp; ![文字](URL)  第二行�末丙丁")
        self.assertEqual(len(list(self.body.iter(W+"tab"))), 1)
        self.assertEqual(len(list(self.body.iter(W+"br"))), 2)
        self.assertIn(b"w:eastAsia", self.parts["word/styles.xml"])
        self.assertEqual(style(self.body[0]), "Heading1")

    def test_native_tables_captions_and_images(self):
        bitmap = png(3000, 1500)
        self.put(SRC, bitmap)
        self.put("page-00008.md", "\n".join([
            "## 示例", "首段", HTML, "<div align=\"center\">未编号图题</div>",
            '<table border="1"><caption>词表</caption><thead><tr>',
            '<th rowspan="2" colspan="2">合并</th><th>表头</th></tr></thead>',
            f'<tbody><tr><td>一<br>二<img src="{SRC}"></td></tr>',
            "<tr><td>α</td><td>β</td><td>γ</td></tr></tbody></table>",
            f"图前![再次 <a> & 乙]({SRC})图后", "图 8 题注", "脚注",
            "A | B", ":--- | :---:", r"C\|D | E", "收尾",
        ]))
        self.put("page-00008.json", {"parsing_res_list": [
            {"block_label": "figure_title", "block_content": "未编号图题"},
            {"block_label": "footnote", "block_content": "脚注"},
        ]})
        result = self.execute()
        self.assertEqual(result, "示例首段未编号图题词表合并表头一二αβγ图前图后图 8 题注脚注ABC|DE收尾")
        self.assertEqual(self.parts["word/media/page-00008-01.png"], bitmap)
        self.assertEqual(len(self.parts), 6)
        self.assertEqual([style(p) for p in self.body[:5]],
                         ["Heading2", "Normal", "Figure", "Caption", "Caption"])
        self.assertEqual(style(self.body[7]), "Caption")
        self.assertEqual(style(self.body[8]), "FootnoteText")
        self.assertIsNotNone(self.body[2].find(".//"+W+"keepNext"))
        self.assertEqual(len(list(self.body.iter(W+"drawing"))), 3)
        self.assertEqual(len(list(self.body.iter(W+"tbl"))), 2)
        self.assertEqual(len(list(self.body.iter(W+"gridSpan"))), 2)
        self.assertEqual([v.get(W+"val") for v in self.body.iter(W+"vMerge")], ["restart", "continue"])
        self.assertEqual(len(list(self.body.iter(W+"tblHeader"))), 2)
        self.assertEqual(len(list(self.body[5].iter(W+"drawing"))), 1)
        props = self.body.findall(".//{*}docPr")
        self.assertEqual([p.get("id") for p in props], ["1", "2", "3"])
        self.assertEqual(props[0].get("descr"), "甲 & 乙")
        for ext in self.body.findall(".//{*}extent"):
            self.assertLessEqual(int(ext.get("cx")), 9360 * 635)
            self.assertLessEqual(abs(int(ext.get("cx")) - int(ext.get("cy"))*2), 1)

    def test_text_revisions(self):
        self.put(SRC, png())
        self.put("page-00008.md", f"# 原文标题\n{HTML}\n图 8 旧题注\n<table><tr><td>单元</td></tr></table>")
        for fmt in ("raw", "flow", "paragraph", None):
            with self.subTest(format=fmt):
                formats = {"8": fmt} if fmt else {}
                s = self.execute(drafts={"8": "标题 <a> & ɑ̃\r\n图 8 新说明\n  # 最新单元格  "},
                                 draft_formats=formats)
                self.assertEqual(s, "标题 <a> & ɑ̃图 8 新说明  # 最新单元格  ")
                self.assertEqual([style(p) for p in self.body[:3]], ["Heading1", "Figure", "Caption"])
                self.assertEqual(text(self.body[3]), "  # 最新单元格  ")
                self.assertEqual(self.body[3].tag, W+"tbl")
        content = self.execute(drafts={"8": "原文标题图 8 旧题注单元"}, draft_formats={"8": "flow"})
        self.assertEqual(content, "原文标题图 8 旧题注单元")
        self.assertEqual(style(self.body[1]), "Figure")
        self.assertEqual(text(self.body[3]), "单元")
        alt = "重写整页：<img src=外部> &lt; ![保留](未知)"
        self.assertEqual(self.execute(drafts={"8": alt}), alt)
        self.assertEqual(style(self.body[1]), "Figure")
        self.assertEqual(self.execute(drafts={"8": ""}), "")
        self.assertEqual(len(list(self.body.iter(W+"drawing"))), 1)

    def test_markdown_replaces_layout(self):
        self.put("page-00008.md", HTML)
        src = "images/page-00008-02.png"
        self.put(src, png())
        text1 = f'### 新标题\n![本页图]({src} "title")\n<figcaption>新图示</figcaption>'
        self.assertEqual(self.execute(drafts={"8": text1}, draft_formats={"8": "md"}), "新标题新图示")
        self.assertEqual([style(p) for p in self.body[:3]], ["Heading3", "Figure", "Caption"])
        self.assertIn("word/media/page-00008-02.png", self.parts)
        self.assertEqual(self.execute(drafts={"8": ""}, draft_formats={"8": "md"}), "")
        self.assertEqual(len(self.parts), 5)

    def test_reject_invalid_images(self):
        self.put("page-00008.md", HTML)
        self.execute(fail="图片缺失")
        self.put(SRC, b"not an image")
        self.execute(fail="PNG 图片无效")
        self.put(SRC, png()[:-5])
        self.execute(fail="PNG 图片不完整")
        self.put(SRC, png()[:-1] + b"X")
        self.execute(fail="PNG 图片不完整")
        for src in ("../" + SRC, "images/../page-00008-01.png", "https://example.invalid/img.png",
                    "images/page-00009-01.png", "images/page-00008-00.png", "images/page-00008-01.png:ads"):
            with self.subTest(src=src):
                self.execute(drafts={"8": f"![图]({src})"}, draft_formats={"8": "md"}, fail="图片引用无效")
        self.execute(drafts={"8": '<img src="file:///outside">'}, draft_formats={"8": "md"}, fail="图片引用无效")

    def test_reject_special_files(self):
        self.put("page-00008.md", HTML)
        (self.out / SRC).mkdir(parents=True)
        self.execute(fail="特殊文件")
        # Also exercise NTFS metadata on volumes without link support.
        functions = runpy.run_path(str(HERE.parent / "desktop/src/word_export.py"))
        for mode, attrs, links in ((stat.S_IFREG, 0x400, 1), (stat.S_IFDIR, 0x400, 1),
                                   (stat.S_IFREG, 0, 2), (stat.S_IFIFO, 0, 1)):
            path = Mock()
            path.lstat.return_value = SimpleNamespace(st_mode=mode, st_file_attributes=attrs, st_nlink=links)
            with self.assertRaises(functions["ExportError"]):
                functions["check"](path, mode == stat.S_IFDIR)

    def test_reject_invalid_index_and_drafts(self):
        self.execute(fail="缺少可导出内容")
        self.execute(out="relative", fail="绝对路径")
        self.execute(drafts={"1": "正文"}, fail="不在识别结果中")
        self.execute(drafts={"8": False}, fail="校订内容或格式无效")
        self.execute(draft_formats={"8": "html"}, fail="校订内容或格式无效")
        for entries in ([], [{"page": True}], [{"page": 0}], [{"page": 8}, {"page": 8}]):
            self.put("index.json", entries)
            self.execute(fail="页码索引")

    def test_json_backup_and_large_png(self):
        blob = png(1200, 1000, level=0)
        self.put(SRC, blob)
        self.put("page-00008.raw.txt", "")
        self.put("page-00008.json", {"overall_ocr_res": {"rec_texts": []}, "parsing_res_list": [
            {"block_label": "doc_title", "block_content": "仅有版面"},
            {"block_label": "image", "block_content": SRC},
            {"block_label": "figure_title", "block_content": "原图说明"},
        ]})
        self.assertEqual(self.execute(), "仅有版面原图说明")
        self.assertEqual([style(p) for p in self.body[:3]], ["Heading1", "Figure", "Caption"])
        self.assertEqual(self.parts["word/media/page-00008-01.png"], blob)

    def test_many_pages_pipe(self):
        self.put("index.json", [{"page": i} for i in range(1, 101)])
        for i in range(1, 101):
            self.put(f"page-{i:05d}.md", f"第{i}页\n" + "ɲɑ⁵⁵\n" * 30)
        result = self.execute()
        self.assertEqual(result.count("ɲɑ⁵⁵"), 3000)
        self.assertEqual(len(list(self.body.iter(W+"br"))), 99)


if __name__ == "__main__":
    unittest.main(verbosity=2)
