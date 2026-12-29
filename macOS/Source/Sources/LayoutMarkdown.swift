// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CoreGraphics
import ImageIO

enum LayoutMarkdown {
    static func table(_ block: LayoutBlock, lines: [String]) -> String? {
        guard let cells = block.cells, let rows = block.rows, let cols = block.cols,
              rows == lines.count else { return nil }
        var texts: [String] = []
        for line in lines {
            let parts = line.components(separatedBy: "\t")
            guard parts.count == cols else { return nil }
            texts.append(contentsOf: parts)
        }
        let spans = cells.map {
            CLHint(box: CLBox(), kind: 3, group: 0, row: Int32($0.row), col: Int32($0.col),
                   rs: Int32($0.rs), cs: Int32($0.cs))
        }
        let bytes = layoutBytes(texts)
        guard bytes.count < 32_000_000,
              let ptr = cl_markdown(Int32(rows), Int32(cols), spans, Int32(spans.count),
                                    bytes, Int32(bytes.count)) else { return nil }
        defer { cl_release(ptr) }
        return String(cString: ptr)
    }

    static func escape(_ s: String) -> String {
        var result = ""
        for ch in s {
            switch ch {
            case "&": result += "&amp;"
            case "<": result += "&lt;"
            case ">": result += "&gt;"
            case "\\", "*", "_", "[", "]", "#", "|", "~": result += "\\" + String(ch)
            default:
                if ch.asciiValue == 96 { result += "\\" }
                result.append(ch)
            }
        }
        return result
    }

    static func verbatim(_ text: String) -> String {
        // Preserve all edits, including tabs and blank lines, after a user
        // changes the number of lines or fields and the boxes no longer align.
        let body = text.replacingOccurrences(of: "&", with: "&amp;")
                       .replacingOccurrences(of: "<", with: "&lt;")
                       .replacingOccurrences(of: ">", with: "&gt;")
        return "<pre>" + body + "</pre>"
    }

    static func page(_ plan: LayoutPlan, text: String,
                     figure: (LayoutBlock) throws -> String) throws -> String {
        let lines = text.components(separatedBy: "\n")
        guard lines.count == plan.rowKinds?.count else {
            var fallback = [verbatim(text)]
            for block in plan.blocks where block.kind == "figure" {
                fallback.append(try figure(block))
            }
            return fallback.joined(separator: "\n\n")
        }
        var sections = [String]()
        var previousParagraph: Int?
        var lastKind = ""
        for b in plan.blocks {
            guard let start = b.start, let length = b.length, length > 0 else { continue }
            guard start >= 0, start+length <= lines.count else { return verbatim(text) }
            let part = Array(lines[start..<(start+length)])
            let edited = part.joined(separator: "\n")
            let s = escape(edited)
            switch b.kind {
            case "table":
                sections.append(table(b, lines: part) ?? verbatim(edited))
            case "figure":
                sections.append(try figure(b))
                if edited != b.text && !s.isEmpty { sections.append(s) }
            case "title": sections.append("# " + s)
            case "heading": sections.append("## " + s)
            case "caption": sections.append("*" + s + "*")
            case "review", "footnote", "header", "footer", "pageNumber": sections.append("> " + s)
            case "list":
                let item = edited.hasPrefix("- ") || edited.hasPrefix("• ") ? String(edited.dropFirst(2)) : edited
                sections.append("- " + escape(item))
            case "formula": sections.append(verbatim(edited))
            default:
                if let group = b.paragraph, group >= 0, group == previousParagraph,
                   lastKind == b.kind, !sections.isEmpty {
                    sections[sections.count-1] += "  \n" + s
                } else if b.kind == "text", lastKind == "text", (b.paragraph ?? -1) < 0, !sections.isEmpty {
                    sections[sections.count-1] += "  \n" + s
                } else {
                    sections.append(s)
                }
            }
            previousParagraph = b.paragraph
            lastKind = b.kind
        }
        return sections.joined(separator: "\n\n")
    }

    static func export(_ pages: [(url: URL, page: Int, text: String)], to output: URL,
                       dpi: Int, layouts: [LayoutPlan?], pageDPI: [Int] = []) throws {
        guard layouts.count == pages.count else { throw OCRProblem("版面信息与页数不一致。") }
        let destination = output.resolvingSymlinksInPath().standardizedFileURL
        let destinationID = try? destination.resourceValues(forKeys: [.fileResourceIdentifierKey]).fileResourceIdentifier
        for url in Set(pages.map(\.url)) {
            let sourceID = try? url.resourceValues(forKeys: [.fileResourceIdentifierKey]).fileResourceIdentifier
            if url.resolvingSymlinksInPath().standardizedFileURL == destination || destinationID?.isEqual(sourceID) == true {
                throw OCRProblem("导出文件不能覆盖原文件。")
            }
        }
        let manager = FileManager.default
        let assets = output.deletingLastPathComponent()
            .appendingPathComponent("cheese-images-" + String(UUID().uuidString.prefix(12)), isDirectory: true)
        var created = false, saved = false
        defer { if created && !saved { try? manager.removeItem(at: assets) } }
        var md = ""
        for (i, input) in pages.enumerated() {
            try Task.checkCancellation()
            if i > 0 { md += "\n\n---\n\n" }
            guard let plan = layouts[i] else { md += verbatim(input.text); continue }
            var rendered: CGImage?
            let renderedMD = try page(plan, text: input.text) { block in
                if rendered == nil { rendered = try Documents.render(input.url, page: input.page, dpi: pageDPI.indices.contains(i) ? pageDPI[i] : dpi) }
                guard let image = rendered, let w = plan.width, let h = plan.height, w > 0, h > 0 else {
                    throw OCRProblem("无法载入插图所在的原页。")
                }
                let transform = CGAffineTransform(scaleX: CGFloat(image.width)/CGFloat(w),
                                                  y: CGFloat(image.height)/CGFloat(h))
                let region = layoutRect(block.box).applying(transform).integral
                guard let picture = image.cropping(to: region) else { throw OCRProblem("无法裁剪插图。") }
                if !created {
                    try manager.createDirectory(at: assets, withIntermediateDirectories: false)
                    created = true
                }
                let name = "p\(i+1)-fig\(block.index+1).png"
                let url = assets.appendingPathComponent(name)
                guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil)
                    else { throw OCRProblem("无法写入插图。") }
                CGImageDestinationAddImage(dest, picture, nil)
                guard CGImageDestinationFinalize(dest) else { throw OCRProblem("插图写入失败。") }
                return "![插图 \(block.index+1)](\(assets.lastPathComponent)/\(name))"
            }
            md += renderedMD
        }
        try (md + "\n").write(to: output, atomically: true, encoding: .utf8)
        saved = true
    }
}
