"""Local OCR pages -> editable OOXML. Invoked with python -c; stdout is binary."""
import html
import json
import os
import re
import stat
import struct
import sys
import zipfile
import zlib
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path


class ExportError(Exception):
    pass


def check(path, directory=False):
    s = path.lstat()
    ok = stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink == 1
    if not ok or getattr(s, "st_file_attributes", 0) & 0x400:
        raise ExportError(f"拒绝链接、重解析点或特殊文件：{path.name}")
    return s


def local(path):
    before = check(path)
    f = path.open("rb")
    if not os.path.samestat(before, os.fstat(f.fileno())):
        f.close()
        raise ExportError(f"文件已变更：{path.name}")
    return f


def read(path, optional=False):
    try:
        with local(path) as f:
            return f.read().decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n")
    except FileNotFoundError:
        if optional:
            return None
        raise ExportError(f"缺少识别结果：{path.name}")


class Para:
    def __init__(self, parts, style="Normal"):
        self.parts, self.style = parts, style


def paragraphs(blocks):
    for b in blocks:
        if isinstance(b, Para):
            yield b
        else:
            for row in b:
                for p, _, _ in row:
                    yield p


def flat(s):
    return "".join(s.split())


def split_row(line):
    s = line.strip().removeprefix("|")
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    return [v.strip().replace(r"\|", "|") for v in re.split(r"(?<!\\)\|", s)]


HEAD = {f"h{i}": f"Heading{i}" for i in range(1, 7)}
HEAD.update(caption="Caption", figcaption="Caption")
CAPTION = re.compile(r"^(?:[附插]?[图圖表]|fig(?:ure)?\.?|table)\s*(?:[0-9０-９一二三四五六七八九十:：注]|[A-Z]\d)", re.I)
MD_IMAGE = re.compile(r"!\[([^\]\n]*)\]\(\s*([^\n)]*)\)")


class Layout(HTMLParser):
    """Keep OCR text as data. Both image syntaxes become inline tokens, even in cells."""
    def __init__(self, md, hints):
        super().__init__()
        self.blocks, self.refs, self.buf = [], [], []
        self.hints, self.style = hints, None
        self.rows = self.cell = None
        self.feed(MD_IMAGE.sub(self.markdown_image, md.replace("\0", "�")))
        self.close()
        self.handle_endtag("table")

    def image(self, src, alt):
        self.refs.append((src or "", alt or ""))
        return f"\0{len(self.refs)-1}\0"

    def markdown_image(self, m):
        src = re.sub(r"\s+[\"'].*[\"']$", "", m[2].strip())
        if src.startswith("<") and src.endswith(">"):
            src = src[1:-1]
        return self.image(html.unescape(src), html.unescape(m[1]))

    def para(self, s, style=None):
        fields = re.split(r"\0([0-9]+)\0", s)
        parts = [self.refs[int(x)] if i % 2 else x for i, x in enumerate(fields) if x]
        if not style:
            style = self.style or self.hints.get(flat(s))
            if not "".join(fields[::2]).strip() and len(fields) > 1:
                style = "Figure"
            elif CAPTION.match(s):
                style = "Caption"
        return Para(parts, style or "Normal")

    def flush(self):
        text = "".join(self.buf)
        self.buf.clear()
        if self.cell:
            style, width, height = self.cell
            self.rows[-1].append((self.para(text.strip(), style), width, height))
            self.cell = None
            return
        lines = text.split("\n")
        i = 0
        while i < len(lines):
            s = lines[i].strip()
            i += 1
            if not s:
                continue
            if "|" in s and i < len(lines) and "|" in lines[i]:
                head, sep = split_row(s), split_row(lines[i])
                if len(sep) == len(head) and all(re.fullmatch(r":?-+:?", x) for x in sep):
                    table = [[(self.para(x, "TableHead"), 1, 1) for x in head]]
                    i += 1
                    while i < len(lines) and "|" in lines[i]:
                        table.append([(self.para(x, "Cell"), 1, 1) for x in split_row(lines[i])])
                        i += 1
                    self.blocks.append(table)
                    continue
            title = re.match(r"(#{1,6})\s+(.+)", s)
            self.blocks.append(self.para(title[2], f"Heading{len(title[1])}") if title else self.para(s))

    def handle_data(self, data):
        self.buf.append(data)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "img":
            self.buf.append(self.image(a.get("src"), a.get("alt")))
        elif tag == "table":
            self.handle_endtag(tag)
            self.rows = []
        elif tag == "tr" and self.rows is not None:
            self.flush()
            self.rows.append([])
        elif tag in ("td", "th") and self.rows is not None:
            self.flush()
            if not self.rows:
                self.rows.append([])
            def span(key):
                v = a.get(key) or ""
                return max(1, int(v)) if re.fullmatch("[0-9]{1,5}", v) else 1
            self.cell = ("TableHead" if tag == "th" else "Cell", span("colspan"), span("rowspan"))
        elif tag in HEAD and not self.cell:
            self.flush()
            self.style = HEAD[tag]
        elif tag in ("p", "div", "figure", "center", "br"):
            self.buf.append("\n")
        elif tag not in WRAPPERS:
            self.buf.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if tag == "table":
            self.flush()
            if self.rows and any(self.rows):
                self.blocks.append(self.rows)
            self.rows = None
        elif tag in ("td", "th", "tr"):
            self.flush()
        elif tag in HEAD and not self.cell:
            self.flush()
            self.style = None
        elif tag in ("p", "div", "figure", "center"):
            self.buf.append("\n")
        elif tag not in WRAPPERS:
            self.buf.append(f"</{tag}>")


WRAPPERS = set("html body thead tbody tfoot col colgroup span b i u strong em a font img br".split())

LABELS = {"doc_title": "Heading1", "paragraph_title": "Heading2", "abstract_title": "Heading2",
          "reference_title": "Heading2", "content_title": "Heading2", "figure_title": "Caption",
          "table_title": "Caption", "chart_title": "Caption", "footnote": "FootnoteText"}


def align(slots, draft):
    """Use original text only as anchors. Slice the revision, never copy old wording."""
    lines = draft.split("\n")
    if len(slots) == len(lines) and all(x.strip() for x in lines):
        return lines
    if len(slots) < 2 or not draft.strip():
        return
    old = "".join(slots)
    new = flat(draft)
    if old == new:
        matches = [(0, 0, len(old))]
    elif max(len(old), len(new)) <= 8000:
        m = SequenceMatcher(None, old, new)
        if m.ratio() < .65:
            return
        matches = m.get_matching_blocks()
    else:
        return
    positions = [i for i, c in enumerate(draft) if not c.isspace()]
    offset = j = 0
    cuts = [0]
    for slot in slots[:-1]:
        offset += len(slot)
        while matches[j][0] + matches[j][2] < offset:
            j += 1
        a, b, _ = matches[j]
        k = b + offset - a
        if offset < a or not 0 < k < len(new) or positions[k] <= cuts[-1]:
            return
        cuts.append(positions[k])
    return [draft[a:b].removesuffix("\n") for a, b in zip(cuts, cuts[1:])] + [draft[cuts[-1]:]]


def corrected(blocks, draft):
    slots, images = [], []
    for p in paragraphs(blocks):
        for i, part in enumerate(p.parts):
            if isinstance(part, tuple):
                images.append(Para([part], "Figure"))
            elif part.strip():
                slots.append((p.parts, i, flat(part)))
    pieces = align([item[2] for item in slots], draft)
    if pieces:
        for (parts, i, _), replacement in zip(slots, pieces):
            parts[i] = replacement
        return blocks
    return [Para([s]) for s in draft.split("\n")] + images


def page(out, number, draft, fmt):
    stem = out / f"page-{number:05d}"
    meta = read(stem.with_suffix(".json"), True)
    try:
        data = json.loads(meta) if meta else {}
    except json.JSONDecodeError:
        data = {}  # Optional hints must not prevent export from intact Markdown or text.
    if not isinstance(data, dict):
        data = {}
    hints, backup = {}, []
    for block in data.get("parsing_res_list") or []:
        if not isinstance(block, dict) or not isinstance(block.get("block_content"), str):
            continue
        label, content = block.get("block_label"), block["block_content"]
        if label in LABELS:
            hints[flat(content)] = LABELS[label]
        if label in ("image", "chart") and content.startswith("images/"):
            content = f"![]({content})"
        backup.append(content)
    if draft is not None and fmt == "md":
        return Layout(draft, hints).blocks
    md = read(stem.with_suffix(".md"), True)
    if not md or not md.strip():
        if draft is None:
            draft = read(stem.with_suffix(".raw.txt"), True)
            rec = data.get("overall_ocr_res") or {}
            if not (draft or "").strip() and isinstance(rec, dict) and isinstance(rec.get("rec_texts"), list):
                draft = "\n".join(rec["rec_texts"])
            if backup and not (draft or "").strip():
                draft = None  # Empty OCR lines must not erase a JSON-only layout.
            if draft is None and md is None and not backup:
                raise ExportError(f"第 {number} 页缺少可导出内容")
        md = "\n".join(backup)
    blocks = Layout(md, hints).blocks
    return blocks if draft is None else corrected(blocks, draft)


def grid(rows):
    """Expand active rowspans into Word continuation cells at their original columns."""
    result, active = [], {}
    for n, row in enumerate(rows):
        i = col = 0
        merged = []
        while i < len(row) or any(c >= col for c in active):
            if col in active:
                end, width, style = active[col]
                merged.append((Para([], style), width, 0))
                if end == n:
                    del active[col]
            elif i < len(row):
                p, width, height = row[i]
                i += 1
                if col + width > 63 or any(col < c < col + width for c in active):
                    return None  # Invalid spans / Word column limit: keep every cell as text.
                height = min(height, len(rows) - n)
                if height > 1:
                    active[col] = n + height - 1, width, p.style
                merged.append((p, width, height))
            else:
                width = 1
                merged.append((Para([], "Cell"), 1, 1))
            col += width
        result.append((col, merged))
    return result

BASE = "http://schemas.openxmlformats.org/"
W = BASE + "wordprocessingml/2006/main"
R = BASE + "officeDocument/2006/relationships"
D = BASE + "drawingml/2006/"
PKG = BASE + "package/2006/"
TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml."
CONTENT = (f'<Types xmlns="{PKG}content-types">'
           '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
           '<Default Extension="xml" ContentType="application/xml"/>'
           '<Default Extension="png" ContentType="image/png"/>'
           f'<Override PartName="/word/document.xml" ContentType="{TYPE}document.main+xml"/>'
           f'<Override PartName="/word/styles.xml" ContentType="{TYPE}styles+xml"/></Types>')
OPEN = (f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:a="{D}main" '
        f'xmlns:wp="{D}wordprocessingDrawing" xmlns:pic="{D}picture"><w:body>')
CLOSE = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
         '<w:pgMar w:top="1330" w:right="1273" w:bottom="1330" w:left="1273" '
         'w:header="680" w:footer="680" w:gutter="0"/></w:sectPr></w:body></w:document>')
CENTER = '<w:jc w:val="center"/>'
BORDERS = "".join(f'<w:{e} w:val="single" w:sz="5" w:color="A8B6BF"/>'
                  for e in "top left bottom right insideH insideV".split())


def styles():
    result = [f'<w:styles xmlns:w="{W}"><w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
              '<w:name w:val="Normal"/><w:qFormat/><w:pPr><w:widowControl/>'
              '<w:spacing w:after="110" w:line="322" w:lineRule="auto"/></w:pPr>'
              '<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>'
              '<w:color w:val="222B31"/><w:sz w:val="23"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/>'
              '</w:rPr></w:style>']
    sizes = {"Caption": 20, "Figure": 20, "TableHead": 20, "Cell": 20, "FootnoteText": 19}
    for level, size in enumerate((36, 31, 28, 26, 24, 23), 1):
        sizes[f"Heading{level}"] = size
    for style, size in sizes.items():
        title = style.startswith("Heading")
        name = f"heading {style[-1]}" if title else style
        prop = '<w:spacing w:after="50" w:line="270" w:lineRule="auto"/>'
        run = ""
        if title:
            prop = ('<w:keepNext/><w:keepLines/><w:spacing w:before="220" w:after="130"/>'
                    f'<w:outlineLvl w:val="{int(style[-1])-1}"/>')
            run = '<w:rFonts w:eastAsia="黑体"/><w:b/><w:color w:val="163954"/>'
        elif style == "Figure":
            prop = '<w:spacing w:before="60" w:after="70" w:line="240" w:lineRule="auto"/>' + CENTER
        elif style == "Caption":
            prop = '<w:keepLines/><w:spacing w:after="130"/>' + CENTER
            run = '<w:color w:val="395C70"/>'
        elif style == "TableHead":
            prop += CENTER
            run = "<w:b/>"
        result.append(f'<w:style w:type="paragraph" w:styleId="{style}"><w:name w:val="{name}"/>'
                      '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
                      f'<w:pPr>{prop}</w:pPr><w:rPr>{run}<w:sz w:val="{size}"/></w:rPr></w:style>')
    return "".join(result) + "</w:styles>"


def escape(s):
    return html.escape(re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "�", s))


def run(s):
    start = '<w:t xml:space="preserve">'
    text = escape(s).replace("\t", "</w:t><w:tab/>" + start).replace("\n", "</w:t><w:br/>" + start)
    return "<w:r>" + start + text + "</w:t></w:r>"


def rels(entries):
    return (f'<Relationships xmlns="{PKG}relationships">' +
            "".join(f'<Relationship Id="{key}" Type="{R}/{kind}" Target="{name}"/>'
                    for key, kind, name in entries) + "</Relationships>")


PNG = b"\x89PNG\r\n\x1a\n"


def copy_png(src, dest, name, width, height):
    """Verify structure and chunk checksums while copying. Never decompress pixels."""
    invalid = ExportError(f"PNG 图片不完整或已损坏：{name}")
    if src.read(8) != PNG:
        raise invalid
    dest.write(PNG)
    first, pixels = True, False
    while True:
        head = src.read(8)
        if len(head) != 8:
            raise invalid
        size, tag = struct.unpack(">I4s", head)
        if first and (tag != b"IHDR" or size != 13) or not first and tag == b"IHDR":
            raise invalid
        if tag == b"IEND" and (size or not pixels):
            raise invalid
        dest.write(head)
        crc = zlib.crc32(tag)
        pixels |= tag == b"IDAT" and size > 0
        while size:
            buf = src.read(min(size, 256 * 1024))
            if not buf or first and buf[:8] != struct.pack(">II", width, height):
                raise invalid
            dest.write(buf)
            crc = zlib.crc32(buf, crc)
            size -= len(buf)
        first = False
        checksum = src.read(4)
        if checksum != struct.pack(">I", crc):
            raise invalid
        dest.write(checksum)
        if tag == b"IEND":
            if src.read(1):
                raise invalid
            return


class Document:
    def __init__(self, out):
        self.folder = out / "images"
        self.media = {}
        self.count = 0

    def image_file(self, name):
        try:
            check(self.folder, True)
            return local(self.folder / name)
        except OSError:
            raise ExportError(f"图片缺失或无法读取：{name}")

    def drawing(self, ref, width):
        src, alt = ref
        m = re.fullmatch(r"images/page-([0-9]{5,19})-([0-9]{2,19})\.png", src)
        if not m or int(m[1]) != self.number or int(m[2]) < 1:
            raise ExportError(f"第 {self.number} 页图片引用无效，仅支持本页 images 下的 PNG")
        name = f"page-{self.number:05d}-{int(m[2]):02d}.png"
        if src != "images/" + name:
            raise ExportError(f"第 {self.number} 页图片文件名不规范")
        if name not in self.media:
            with self.image_file(name) as f:
                header = f.read(24)
            if len(header) != 24 or header[:16] != PNG + b"\0\0\0\rIHDR":
                raise ExportError(f"PNG 图片无效：{name}")
            w, h = struct.unpack(">II", header[16:])
            if min(w, h) < 1 or w * h > 100000000:
                raise ExportError(f"图片尺寸无效或过大：{name}")
            self.media[name] = (f"img{len(self.media)+1}", w, h)
        key, w, h = self.media[name]
        scale = min(7620, width * 635 / w, 7650000 / h)
        dim = f'cx="{max(1, round(w * scale))}" cy="{max(1, round(h * scale))}"'
        self.count += 1
        return (f'<w:r><w:drawing><wp:inline><wp:extent {dim}/>'
                f'<wp:docPr id="{self.count}" name="{name}" descr="{escape(alt)}"/>'
                '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
                f'<a:graphic><a:graphicData uri="{D}picture"><pic:pic><pic:nvPicPr>'
                f'<pic:cNvPr id="0" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>'
                f'<pic:blipFill><a:blip r:embed="{key}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {dim}/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
                '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')

    def paragraph(self, p, width=9360, keep=False):
        text = "".join(run(x) if isinstance(x, str) else self.drawing(x, width) for x in p.parts)
        follow = "<w:keepNext/>" if keep else ""
        return f'<w:p><w:pPr><w:pStyle w:val="{p.style}"/>{follow}</w:pPr>{text}</w:p>'

    def table(self, rows):
        layout = grid(rows)
        if not layout:
            return "".join(self.paragraph(p) for p in paragraphs([rows]))
        ncols = max(n for n, _ in layout)
        unit = 9360 // ncols
        cells = ['<w:tbl><w:tblPr><w:tblW w:w="9360" w:type="dxa"/>'
                 f'<w:tblBorders>{BORDERS}</w:tblBorders></w:tblPr><w:tblGrid>',
                 f'<w:gridCol w:w="{unit}"/>' * ncols, "</w:tblGrid>"]
        for i, (n, row) in enumerate(layout):
            cells.append("<w:tr>")
            if not i and row and all(p.style == "TableHead" for p, _, _ in row):
                cells.append("<w:trPr><w:tblHeader/></w:trPr>")
            for p, span, height in row + [(Para([], "Cell"), 1, 1)] * (ncols - n):
                width = unit * span
                cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>')
                if span > 1:
                    cells.append(f'<w:gridSpan w:val="{span}"/>')
                if height != 1:
                    cells.append('<w:vMerge w:val="restart"/>' if height else '<w:vMerge w:val="continue"/>')
                if p.style == "TableHead":
                    cells.append('<w:shd w:val="clear" w:fill="E0EBF2"/>')
                cells.extend(['<w:vAlign w:val="center"/></w:tcPr>',
                              self.paragraph(p, max(32, width - 210)), "</w:tc>"])
            cells.append("</w:tr>")
        return "".join(cells) + "</w:tbl>"

    def write(self, z, pages, drafts, formats):
        with z.open("word/document.xml", "w") as body:
            body.write(OPEN.encode())
            for index, n in enumerate(pages):
                self.number = n
                draft = drafts.get(str(n))
                if draft is not None:
                    draft = draft.replace("\r\n", "\n").replace("\r", "\n")
                blocks = page(self.folder.parent, n, draft, formats.get(str(n))) or [Para([])]
                if index:
                    body.write(b'<w:p><w:pPr><w:spacing w:after="0" w:line="20" w:lineRule="exact"/>'
                               b'</w:pPr><w:r><w:br w:type="page"/></w:r></w:p>')
                for i, block in enumerate(blocks):
                    following = blocks[i+1] if i+1 < len(blocks) else None
                    if isinstance(block, Para):
                        keep = (block.style == "Figure" and getattr(following, "style", "") == "Caption"
                                or block.style == "Caption" and isinstance(following, list))
                        xml = self.paragraph(block, keep=keep)
                    else:
                        xml = self.table(block)
                        if isinstance(following, list) or following is None:
                            xml += "<w:p/>"
                    body.write(xml.encode())
            body.write(CLOSE.encode())
        relationships = [("styles", "styles", "styles.xml")]
        for name, (key, w, h) in self.media.items():
            # PNG already carries compressed data. Store once, without re-deflating.
            with self.image_file(name) as f, z.open(zipfile.ZipInfo("word/media/" + name), "w") as dest:
                copy_png(f, dest, name, w, h)
            relationships.append((key, "image", "media/" + name))
        z.writestr("word/_rels/document.xml.rels", rels(relationships))
        z.writestr("word/styles.xml", styles())
        z.writestr("_rels/.rels", rels([("doc", "officeDocument", "word/document.xml")]))
        z.writestr("[Content_Types].xml", CONTENT)


class Output:
    # Windows pipes can appear seekable. Hide seek/tell so zipfile tracks offsets
    # itself and never tries to patch local headers already sent to the caller.
    def __init__(self, stream):
        self.write = stream.write
        self.flush = stream.flush


def export(request, stream):
    if not isinstance(request, dict) or not isinstance(request.get("out"), str):
        raise ExportError("请指定识别结果目录")
    out = Path(request["out"])
    if not out.is_absolute() or ".." in out.parts or out.drive.startswith("\\\\"):
        raise ExportError("请使用本地识别结果目录的绝对路径")
    for parent in reversed(out.parents):
        check(parent, True)
    check(out, True)
    index = json.loads(read(out / "index.json"))
    if not isinstance(index, list) or not index:
        raise ExportError("页码索引为空或无效")
    pages = [entry.get("page") if isinstance(entry, dict) else None for entry in index]
    if not all(type(n) is int and 0 < n < 10**19 for n in pages) or len(set(pages)) != len(pages):
        raise ExportError("页码索引无效或重复")
    drafts = request.get("drafts", {})
    formats = request.get("draft_formats", {})
    if (not isinstance(drafts, dict) or not all(isinstance(v, str) for v in drafts.values())
            or not isinstance(formats, dict) or not all(v in ("md", "raw", "flow", "paragraph")
                                                        for v in formats.values())):
        raise ExportError("校订内容或格式无效")
    if (drafts.keys() | formats.keys()) - set(map(str, pages)):
        raise ExportError("有校订页不在识别结果中，请核对页码")
    with zipfile.ZipFile(Output(stream), "w", zipfile.ZIP_DEFLATED) as z:
        Document(out).write(z, pages, drafts, formats)


if __name__ == "__main__":
    try:
        export(json.loads(sys.stdin.buffer.read().decode("utf-8-sig")), sys.stdout.buffer)
        sys.stdout.buffer.flush()
    except Exception as error:
        if isinstance(error, ExportError):
            reason = str(error)
        elif isinstance(error, (json.JSONDecodeError, UnicodeError)):
            reason = "无法解析导出参数或页码索引，请检查 UTF-8 文件"
        elif isinstance(error, OSError):
            reason = "读写失败，请检查结果目录、文件权限和磁盘空间"
        else:
            reason = "请检查页面格式和文件大小"
        sys.stderr.buffer.write(f"Word 导出失败：{reason}\n".encode("utf-8"))
        sys.exit(1)
