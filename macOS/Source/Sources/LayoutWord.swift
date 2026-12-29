// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CoreGraphics
import ImageIO

/// An editable WordprocessingML document. Only the current page needs a raster;
/// the XML is streamed page by page and ImageIO writes each PNG directly to disk.
enum LayoutWord {
    static func export(_ pages: [(url: URL, page: Int, text: String)], to output: URL,
                       dpi: Int, layouts: [LayoutPlan?], pageDPI: [Int] = []) throws {
        guard !pages.isEmpty else { throw OCRProblem("请先识别至少一页。") }
        guard pages.count == layouts.count else { throw OCRProblem("版面信息与页数不一致。") }
        let sources = Set(pages.map(\.url))
        try checkDestination(output, sources: sources)
        let fm = FileManager.default
        let work = output.deletingLastPathComponent()
            .appendingPathComponent(".cheese-word-" + UUID().uuidString, isDirectory: true)
        try fm.createDirectory(at: work, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? fm.removeItem(at: work) }
        let parts = work.appendingPathComponent("parts", isDirectory: true)
        for directory in ["_rels", "word/_rels", "word/media"] {
            try fm.createDirectory(at: parts.appendingPathComponent(directory), withIntermediateDirectories: true)
        }
        func write(_ xml: String, _ path: String) throws {
            try Data(xml.utf8).write(to: parts.appendingPathComponent(path))
        }
        try write(contentTypes, "[Content_Types].xml")
        try write(relationshipsStart + relationship("rId1", "officeDocument", "word/document.xml")
                  + "</Relationships>", "_rels/.rels")
        try write(styles, "word/styles.xml")
        try write("", "word/document.xml")
        let document = try FileHandle(forWritingTo: parts.appendingPathComponent("word/document.xml"))
        var imageCount = 0
        var relationships = relationshipsStart + relationship("rIdStyles", "styles", "styles.xml")
        do {
            try document.write(contentsOf: Data(documentStart.utf8))
            for (i, input) in pages.enumerated() {
                try Task.checkCancellation()
                try autoreleasepool {
                    var raster: CGImage?
                    let resolution = pageDPI.indices.contains(i) ? pageDPI[i] : dpi
                    let xml = try page(input.text, layout: layouts[i]) { block, hasCaption in
                        try Task.checkCancellation()
                        guard let plan = layouts[i] else { throw OCRProblem("缺少插图坐标。") }
                        if raster == nil {
                            raster = try Documents.render(input.url, page: input.page, dpi: resolution)
                        }
                        guard let image = raster else { throw OCRProblem("无法读取插图所在的原页。") }
                        imageCount += 1
                        let target = "media/image\(imageCount).png"
                        relationships += relationship("rId\(imageCount)", "image", target)
                        let url = parts.appendingPathComponent("word/" + target)
                        return try autoreleasepool {
                            try figure(block, plan, image, url, id: imageCount, keepNext: hasCaption)
                        }
                    }
                    if i > 0 { try document.write(contentsOf: Data(pageBreak.utf8)) }
                    try document.write(contentsOf: Data(xml.utf8))
                }
            }
            try document.write(contentsOf: Data(documentEnd.utf8))
            try document.close()
        } catch {
            try? document.close()
            throw error
        }
        try write(relationships + "</Relationships>", "word/_rels/document.xml.rels")
        try Task.checkCancellation()

        // Only fixed package names enter zip. No shell, user path, wildcard
        // expansion or inherited ZIPOPT; the archive stays outside its inputs.
        let zip = Process()
        zip.executableURL = URL(fileURLWithPath: "/usr/bin/zip")
        zip.currentDirectoryURL = parts
        zip.environment = ["LC_ALL": "C", "COPYFILE_DISABLE": "1"]
        zip.arguments = ["-q", "-X", "-D", "-r", "../book.zip", "[Content_Types].xml", "_rels", "word"]
        zip.standardInput = FileHandle.nullDevice
        try zip.run()
        zip.waitUntilExit()
        guard zip.terminationReason == .exit, zip.terminationStatus == 0 else {
            throw OCRProblem("无法打包 Word 文档，请检查剩余磁盘空间。")
        }
        try Task.checkCancellation()
        try checkDestination(output, sources: sources)
        let archive = work.appendingPathComponent("book.zip")
        if fm.fileExists(atPath: output.path) {
            _ = try fm.replaceItemAt(output, withItemAt: archive)
        } else {
            try fm.moveItem(at: archive, to: output)
        }
    }

    private static func checkDestination(_ output: URL, sources: Set<URL>) throws {
        guard output.isFileURL, sources.allSatisfy({ $0.isFileURL }) else {
            throw OCRProblem("请使用本地文件。")
        }
        let destination = output.resolvingSymlinksInPath().standardizedFileURL
        var info: URLResourceValues?
        if FileManager.default.fileExists(atPath: output.path) {
            info = try output.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileResourceIdentifierKey])
            guard info?.isRegularFile == true, info?.isSymbolicLink != true else {
                throw OCRProblem("另存为 Word 时请勿选择文件夹或符号链接。")
            }
        }
        for url in sources {
            let source = url.resolvingSymlinksInPath().standardizedFileURL
            let id = try? source.resourceValues(forKeys: [.fileResourceIdentifierKey]).fileResourceIdentifier
            if source == destination || info?.fileResourceIdentifier?.isEqual(id) == true {
                throw OCRProblem("导出文件不能覆盖原文件。")
            }
        }
    }

    // The exported text, not the OCR cache, is authoritative. Check for holes,
    // overlaps and integer overflow before consuming even the first edited row.
    private static func aligned(_ blocks: [LayoutBlock], count: Int) -> Bool {
        var next = 0
        for b in blocks {
            guard b.start == next, let length = b.length, length > 0,
                  length <= count - next else { return false }
            next += length
        }
        return next == count
    }

    private static func page(_ text: String, layout: LayoutPlan?,
                             picture: (LayoutBlock, Bool) throws -> String) throws -> String {
        let lines = physicalLines(text)
        let blocks = layout?.blocks.filter { $0.hidden != true && ($0.length != 0 || $0.kind == "figure") } ?? []
        var xml = ""
        guard layout?.rowKinds?.count == lines.count, aligned(blocks, count: lines.count) else {
            return try fallback(text, blocks: blocks, picture: picture)
        }
        var index = 0
        var row = 0
        while index < blocks.count {
            let b = blocks[index]
            index += 1
            let first = row
            row += b.length ?? 0
            // Keep each physical line as an editable soft break in its paragraph.
            if b.kind == "text", let group = b.paragraph, group >= 0 {
                while index < blocks.count, blocks[index].kind == "text", blocks[index].paragraph == group {
                    row += blocks[index].length ?? 0
                    index += 1
                }
            }
            let part = lines[first..<row]
            let edited = part.joined(separator: "\n")
            switch b.kind {
            case "figure":
                let marker = edited == b.text && edited.hasPrefix("〔插图 ") && edited.hasSuffix("〕")
                let caption = index < blocks.count && blocks[index].kind == "caption"
                xml += try picture(b, caption || !marker)
                if !marker { xml += paragraph(edited, style: "Caption") }
            case "table":
                if let grid = table(b, part) { xml += grid }
                else { for line in part { xml += paragraph(line) } }
            default:
                xml += paragraph(edited, style: paragraphStyles[b.kind])
            }
        }
        return xml
    }

    private static func physicalLines(_ text: String) -> [String] {
        var result = [String]()
        var line = ""
        var swallowedLF = false
        for scalar in text.unicodeScalars {
            if scalar.value == 13 {
                result.append(line)
                line.removeAll(keepingCapacity: true)
                swallowedLF = true
            } else if scalar.value == 10 {
                if swallowedLF { swallowedLF = false }
                else { result.append(line); line.removeAll(keepingCapacity: true) }
            } else {
                swallowedLF = false
                line.unicodeScalars.append(scalar)
            }
        }
        result.append(line)
        return result
    }

    private static func occurrenceCount(_ needle: String, in haystack: String) -> Int {
        guard !needle.isEmpty else { return 0 }
        var count = 0
        var cursor = haystack.startIndex
        while cursor < haystack.endIndex, let range = haystack.range(of: needle, range: cursor..<haystack.endIndex) {
            count += 1
            cursor = range.upperBound
        }
        return count
    }

    private static func fallback(_ text: String, blocks: [LayoutBlock],
                                 picture: (LayoutBlock, Bool) throws -> String) throws -> String {
        // A changed line count invalidates row offsets. A unique, untouched
        // figure marker is still a stable local anchor, so replace it in place.
        // Duplicate or edited markers are retained and their images are added
        // after the complete text, preserving every user character.
        var candidates = [String: [(Int, LayoutBlock)]]()
        for (offset, block) in blocks.enumerated() where block.kind == "figure" {
            guard let marker = block.text, marker.hasPrefix("〔插图 "), marker.hasSuffix("〕"),
                  !marker.contains(where: \.isNewline) else { continue }
            candidates[marker, default: []].append((offset, block))
        }
        var replacements = [String: (Int, LayoutBlock)]()
        for (marker, owners) in candidates where owners.count == 1 && occurrenceCount(marker, in: text) == 1 {
            replacements[marker] = owners[0]
        }
        var result = ""
        var used = Set<Int>()
        var cursor = text.startIndex
        while cursor < text.endIndex {
            var found: (marker: String, owner: (Int, LayoutBlock), range: Range<String.Index>)?
            for (marker, owner) in replacements {
                guard let range = text.range(of: marker, range: cursor..<text.endIndex) else { continue }
                if found == nil || range.lowerBound < found!.range.lowerBound {
                    found = (marker, owner, range)
                }
            }
            guard let match = found else { break }
            if match.range.lowerBound > cursor {
                result += paragraph(String(text[cursor..<match.range.lowerBound]))
            }
            result += try picture(match.owner.1, false)
            used.insert(match.owner.0)
            cursor = match.range.upperBound
        }
        if cursor < text.endIndex {
            result += paragraph(String(text[cursor..<text.endIndex]))
        } else if result.isEmpty {
            result += paragraph(text)
        }
        for (offset, block) in blocks.enumerated() where block.kind == "figure" && !used.contains(offset) {
            result += try picture(block, false)
        }
        return result
    }

    // Escape scalars, not Characters: a combining mark can follow an XML
    // metacharacter. Never normalize IPA, trim spaces or expand tab stops.
    private static func paragraph(_ text: String, style: String? = nil) -> String {
        let start = "<w:t xml:space=\"preserve\">"
        var xml = "<w:p>"
        if let style { xml += "<w:pPr><w:pStyle w:val=\"\(style)\"/></w:pPr>" }
        xml += "<w:r>" + start
        var swallowedLF = false
        for s in text.unicodeScalars {
            if s.value == 10 && swallowedLF { swallowedLF = false; continue }
            if s.value != 13 { swallowedLF = false }
            switch s.value {
            case 9: xml += "</w:t><w:tab/>" + start
            case 10: xml += "</w:t><w:br/>" + start
            case 13: xml += "</w:t><w:br/>" + start; swallowedLF = true
            case 0...31, 0xfffe, 0xffff: xml += "�"
            case 38: xml += "&amp;"
            case 60: xml += "&lt;"
            case 62: xml += "&gt;"
            case 34: xml += "&quot;"
            case 39: xml += "&apos;"
            default: xml.unicodeScalars.append(s)
            }
        }
        return xml + "</w:t></w:r></w:p>"
    }

    /// Each logical slot is covered exactly once. An edit in a covered slot
    /// takes priority over the recognition-time merge: emit an unmerged grid.
    private static func owners(_ cells: [LayoutCell], _ fields: [String], rows: Int, cols: Int) -> [LayoutCell?]? {
        guard !cells.isEmpty, cells.count <= fields.count else { return nil }
        var grid = [LayoutCell?](repeating: nil, count: fields.count)
        for c in cells {
            guard c.row >= 0, c.col >= 0, c.rs > 0, c.cs > 0,
                  c.row <= rows - c.rs, c.col <= cols - c.cs else { return nil }
            for r in c.row..<(c.row + c.rs) {
                for k in c.col..<(c.col + c.cs) {
                    let i = r * cols + k
                    guard grid[i] == nil, (r == c.row && k == c.col) || fields[i].isEmpty else { return nil }
                    grid[i] = c
                }
            }
        }
        return grid.contains(where: { $0 == nil }) ? nil : grid
    }

    private static func table(_ block: LayoutBlock, _ lines: ArraySlice<String>) -> String? {
        // Word native tables are kept to 63 columns. Preserve wider or
        // re-tabbed tables as editable tab-separated text instead.
        guard let rows = block.rows, let cols = block.cols, rows == lines.count,
              (1...512).contains(rows), (1...63).contains(cols), rows * cols <= 8192 else { return nil }
        var fields = [String]()
        for line in lines {
            let parts = line.components(separatedBy: "\t")
            guard parts.count == cols else { return nil }
            fields.append(contentsOf: parts)
        }
        let grid = owners(block.cells ?? [], fields, rows: rows, cols: cols)
        let width = textWidth / cols
        var xml = "<w:tbl><w:tblPr><w:tblW w:w=\"\(width * cols)\" w:type=\"dxa\"/><w:tblBorders>"
        for edge in ["top", "left", "bottom", "right", "insideH", "insideV"] {
            xml += "<w:\(edge) w:val=\"single\" w:sz=\"4\" w:color=\"ADB8C0\"/>"
        }
        xml += "</w:tblBorders><w:tblLayout w:type=\"fixed\"/></w:tblPr><w:tblGrid>"
        xml += String(repeating: "<w:gridCol w:w=\"\(width)\"/>", count: cols) + "</w:tblGrid>"
        for r in 0..<rows {
            xml += "<w:tr>"
            for k in 0..<cols {
                let i = r * cols + k
                let cell: LayoutCell?
                if let owners = grid, owners.indices.contains(i) { cell = owners[i] } else { cell = nil }
                if let cell, cell.col != k { continue }
                let span = cell?.cs ?? 1
                xml += "<w:tc><w:tcPr><w:tcW w:w=\"\(span * width)\" w:type=\"dxa\"/>"
                if span > 1 { xml += "<w:gridSpan w:val=\"\(span)\"/>" }
                if let cell, cell.rs > 1 {
                    let merge = cell.row == r ? "restart" : "continue"
                    xml += "<w:vMerge w:val=\"\(merge)\"/>"
                }
                xml += "<w:vAlign w:val=\"center\"/></w:tcPr>"
                xml += paragraph(fields[i], style: "CellText") + "</w:tc>"
            }
            xml += "</w:tr>"
        }
        return xml + "</w:tbl>"
    }

    private static func figure(_ block: LayoutBlock, _ plan: LayoutPlan, _ image: CGImage,
                               _ url: URL, id: Int, keepNext: Bool) throws -> String {
        guard let w = plan.width, let h = plan.height, w > 0, h > 0,
              block.box.count == 4, block.box[2] > 0, block.box[3] > 0 else {
            throw OCRProblem("第 \(id) 幅插图坐标无效。")
        }
        let scale = CGAffineTransform(scaleX: CGFloat(image.width) / CGFloat(w),
                                      y: CGFloat(image.height) / CGFloat(h))
        let bounds = CGRect(x: 0, y: 0, width: image.width, height: image.height)
        let rect = layoutRect(block.box).applying(scale).integral.intersection(bounds)
        guard !rect.isNull, !rect.isEmpty, let crop = image.cropping(to: rect) else {
            throw OCRProblem("第 \(id) 幅插图超出原页范围。")
        }
        guard let encoder = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
            throw OCRProblem("无法创建 Word 插图。")
        }
        CGImageDestinationAddImage(encoder, crop, nil)
        guard CGImageDestinationFinalize(encoder) else { throw OCRProblem("Word 插图写入失败。") }

        // Match the source page fraction, fitting both dimensions inside the
        // printable area with room for a caption. 1 twip = 635 DrawingML EMUs.
        let ratio = min(11906.0 / Double(image.width), Double(textWidth) / Double(crop.width),
                        13200.0 / Double(crop.height)) * 635
        let cx = max(1, Int((Double(crop.width) * ratio).rounded()))
        let cy = max(1, Int((Double(crop.height) * ratio).rounded()))
        let keep = keepNext ? "<w:keepNext/>" : ""
        return """
        <w:p><w:pPr>\(keep)<w:spacing w:before="80" w:after="40" w:line="240" w:lineRule="auto"/>
        <w:jc w:val="center"/></w:pPr><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">
        <wp:extent cx="\(cx)" cy="\(cy)"/><wp:docPr id="\(id)" name="插图 \(id)"/>
        <wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
        <pic:pic><pic:nvPicPr><pic:cNvPr id="\(id)" name="image\(id).png"/><pic:cNvPicPr/></pic:nvPicPr>
        <pic:blipFill><a:blip r:embed="rId\(id)"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
        <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="\(cx)" cy="\(cy)"/></a:xfrm>
        <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>
        </a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>
        """
    }

    private static let textWidth = 11906 - 2 * 1134   // A4 with 2 cm margins, in twips
    private static let pageBreak = "<w:p><w:r><w:br w:type=\"page\"/></w:r></w:p>"
    private static let declaration = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
    private static let wordNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    private static let relNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    private static let relationshipsStart = declaration + "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">"
    private static func relationship(_ id: String, _ type: String, _ target: String) -> String {
        "<Relationship Id=\"\(id)\" Type=\"\(relNS)/\(type)\" Target=\"\(target)\"/>"
    }

    private static let contentTypes = declaration + """
    <Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
    <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
    <Default Extension="xml" ContentType="application/xml"/>
    <Default Extension="png" ContentType="image/png"/>
    <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
    <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
    </Types>
    """
    private static let documentStart = declaration + """
    <w:document xmlns:w="\(wordNS)" xmlns:r="\(relNS)"
        xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
        xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
        xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body>
    """
    private static let documentEnd = """
    <w:sectPr><w:pgSz w:w="11906" w:h="16838"/>
    <w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>
    </w:sectPr></w:body></w:document>
    """

    // The recognizer provides a footnote block, not a reference anchor. Keep
    // the original mark in reading order instead of inventing new numbering.
    private static let paragraphStyles = [
        "title": "Title", "heading": "Heading1", "caption": "Caption", "footnote": "FootnoteText",
        "header": "MarginText", "footer": "MarginText", "pageNumber": "MarginText",
        "list": "ListParagraph", "reference": "Bibliography", "review": "ReviewText", "formula": "Formula"
    ]
    private static let styles: String = {
        var xml = declaration + """
        <w:styles xmlns:w="\(wordNS)"><w:docDefaults><w:rPrDefault><w:rPr>
        <w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Songti SC"/>
        <w:sz w:val="22"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/>
        </w:rPr></w:rPrDefault></w:docDefaults>
        <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>
        <w:pPr><w:spacing w:after="80" w:line="288" w:lineRule="auto"/></w:pPr></w:style>
        """
        func style(_ id: String, _ name: String, _ size: Int, _ properties: String = "", _ run: String = "") {
            xml += """
            <w:style w:type="paragraph" w:styleId="\(id)"><w:name w:val="\(name)"/><w:basedOn w:val="Normal"/>
            <w:next w:val="Normal"/><w:pPr>\(properties)</w:pPr><w:rPr>\(run)<w:sz w:val="\(size)"/></w:rPr></w:style>
            """
        }
        let center = "<w:jc w:val=\"center\"/>"
        let hanging = "<w:ind w:left=\"440\" w:hanging=\"440\"/>"
        style("Title", "Title", 36, "<w:keepNext/>" + center, "<w:b/>")
        style("Heading1", "heading 1", 28, "<w:keepNext/><w:outlineLvl w:val=\"0\"/>", "<w:b/>")
        style("Caption", "caption", 20, "<w:keepLines/>" + center)
        style("CellText", "Cell Text", 20, "<w:spacing w:after=\"40\"/>")
        style("FootnoteText", "footnote text", 19)
        style("MarginText", "Margin Text", 18, center)
        style("ListParagraph", "List Paragraph", 22, hanging)
        style("Bibliography", "Bibliography", 21, hanging)
        style("ReviewText", "Review Text", 20, "", "<w:color w:val=\"864708\"/>")
        style("Formula", "Formula", 22, center)
        return xml + "</w:styles>"
    }()
}
