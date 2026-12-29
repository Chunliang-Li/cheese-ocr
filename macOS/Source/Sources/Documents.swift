import Foundation
import CoreGraphics
import CoreText
import ImageIO

/// Public page numbers are one-based. All image coordinates use an upright, top-left origin.
enum Documents {
    private struct Problem: LocalizedError {
        let message: String
        init(_ message: String) { self.message = message }
        var errorDescription: String? { message }
    }

    static func pages(_ selection: String, count: Int) throws -> [Int] {
        guard count > 0 else { throw Problem("文件中没有可以识别的页面。") }
        let s = selection.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty { return Array(1...count) }
        let values = s.components(separatedBy: CharacterSet(charactersIn: ",，、;；"))
        var seen = Set<Int>()
        var result = [Int]()
        for value in values {
            let parts = value.components(separatedBy: CharacterSet(charactersIn: "-–—－"))
                .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            guard (1...2).contains(parts.count),
                  let first = Int(parts[0]), let last = Int(parts[parts.count - 1]) else {
                throw Problem("页码格式有误，请输入如 1,3-5 的页码，或留空识别全部。")
            }
            guard first >= 1, last <= count, first <= last else {
                throw Problem("页码“\(value)”无效。请在 1 至 \(count) 页内填写，范围从小到大。")
            }
            for page in first...last where seen.insert(page).inserted { result.append(page) }
        }
        return result
    }

    private static func pdf(_ url: URL) throws -> CGPDFDocument {
        guard let file = CGPDFDocument(url as CFURL) else {
            throw Problem("无法读取《\(url.lastPathComponent)》，请检查文件及访问权限。")
        }
        guard file.isUnlocked else { throw Problem("PDF 已加密，请先解锁后再导入。") }
        guard file.numberOfPages > 0 else { throw Problem("PDF 中没有页面。") }
        return file
    }

    private static func images(_ url: URL) throws -> CGImageSource {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil), CGImageSourceGetCount(source) > 0 else {
            throw Problem("无法打开《\(url.lastPathComponent)》，请检查图片格式和文件是否完整。")
        }
        return source
    }

    static func pageCount(_ url: URL) throws -> Int {
        if url.pathExtension.lowercased() == "pdf" { return try pdf(url).numberOfPages }
        return try CGImageSourceGetCount(images(url))
    }

    // Limit full-colour working buffers to about 72 MiB each on smaller machines.
    static func scale(_ size: CGSize, requested: CGFloat) throws -> CGFloat {
        let w = size.width, h = size.height
        guard w.isFinite, h.isFinite, w > 0, h > 0, max(w, h) <= 10_000_000 else {
            throw Problem("页面尺寸无效或超出可处理范围。")
        }
        return min(requested, 8192 / max(w, h), sqrt(18_000_000 / (w * h)))
    }

    private static func canvas(_ width: Int, _ height: Int) throws -> CGContext {
        guard width > 0, height > 0, width <= 8192, height <= 8192,
              width * height <= 18_050_000,
              let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                                  bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
            throw Problem("无法分配页面图像，请尝试降低 PDF 分辨率。")
        }
        ctx.setFillColor(gray: 1, alpha: 1)
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        return ctx
    }

    private static func raster(_ url: URL, page: Int, dpi: Int) throws -> (image: CGImage, points: CGSize) {
        guard page >= 1 else { throw Problem("页码从 1 开始。") }
        guard dpi > 0 else { throw Problem("分辨率必须大于零。") }
        let ctx: CGContext
        let points: CGSize
        if url.pathExtension.lowercased() == "pdf" {
            let doc = try pdf(url)
            guard page <= doc.numberOfPages, let sheet = doc.page(at: page) else {
                throw Problem("PDF 中没有第 \(page) 页。")
            }
            let area = sheet.getBoxRect(.cropBox).intersection(sheet.getBoxRect(.mediaBox))
            points = sheet.rotationAngle % 180 == 0 ? area.size : CGSize(width: area.height, height: area.width)
            let ratio = try scale(points, requested: CGFloat(dpi) / 72)
            let w = max(1, Int(ceil(points.width * ratio)))
            let h = max(1, Int(ceil(points.height * ratio)))
            ctx = try canvas(w, h)
            // Explicitly scale the PDF coordinate space. Quartz's aspect-fit mode
            // may center the page at 72 dpi when asked for a larger destination.
            ctx.scaleBy(x: ratio, y: ratio)
            let rect = CGRect(origin: .zero, size: points)
            ctx.concatenate(sheet.getDrawingTransform(.cropBox, rect: rect, rotate: 0, preserveAspectRatio: false))
            ctx.drawPDFPage(sheet)
        } else {
            let source = try images(url)
            guard page <= CGImageSourceGetCount(source),
                  let props = CGImageSourceCopyPropertiesAtIndex(source, page - 1, nil) as? [CFString: Any],
                  let width = props[kCGImagePropertyPixelWidth] as? NSNumber,
                  let height = props[kCGImagePropertyPixelHeight] as? NSNumber else {
                throw Problem("无法读取第 \(page) 帧的图像信息。")
            }
            let native = CGSize(width: width.doubleValue, height: height.doubleValue)
            let ratio = try scale(native, requested: 1)
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: max(1, Int(max(native.width, native.height) * ratio))
            ]
            guard let image = CGImageSourceCreateThumbnailAtIndex(source, page - 1, options as CFDictionary) else {
                throw Problem("图片解码失败，请尝试另存为 PNG 后再导入。")
            }
            ctx = try canvas(image.width, image.height)
            ctx.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
            points = CGSize(width: CGFloat(image.width) * 72 / CGFloat(dpi),
                            height: CGFloat(image.height) * 72 / CGFloat(dpi))
        }
        guard let image = ctx.makeImage() else { throw Problem("无法生成页面图像。") }
        return (image, points)
    }

    static func render(_ url: URL, page: Int, dpi: Int) throws -> CGImage {
        try raster(url, page: page, dpi: dpi).image
    }

    typealias OutputPage = (url: URL, page: Int, text: String)

    static func export(_ pages: [OutputPage], to destination: URL, dpi: Int, boxes: [[CGRect]] = [], pageDPI: [Int] = []) throws {
        guard !pages.isEmpty else { throw Problem("请先识别至少一页。") }
        let target = destination.standardizedFileURL.resolvingSymlinksInPath()
        // APFS normally treats different filename capitalizations as the same item.
        let targetID = try? target.resourceValues(forKeys: [.fileResourceIdentifierKey]).fileResourceIdentifier
        for url in Set(pages.map(\.url)) {
            let source = url.standardizedFileURL.resolvingSymlinksInPath()
            let sourceID = try? source.resourceValues(forKeys: [.fileResourceIdentifierKey]).fileResourceIdentifier
            if target == source || targetID?.isEqual(sourceID) == true {
                throw Problem("导出文件与原文件同名，请换一个保存位置或文件名。")
            }
        }
        switch destination.pathExtension.lowercased() {
        case "txt":
            try pages.map(\.text).joined(separator: "\n\n").write(to: destination, atomically: true, encoding: .utf8)
        case "md", "markdown":
            let text = pages.map { item in
                let name = item.url.lastPathComponent.replacingOccurrences(of: "\n", with: " ")
                return "## \(name) · 第 \(item.page) 页\n\n\(item.text)"
            }.joined(separator: "\n\n")
            try text.write(to: destination, atomically: true, encoding: .utf8)
        case "pdf":
            try exportPDF(pages, destination, dpi, boxes, pageDPI)
        default:
            throw Problem("导出格式应为 TXT、Markdown 或 PDF。")
        }
    }

    private static func exportPDF(_ pages: [OutputPage], _ destination: URL,
                                  _ dpi: Int, _ boxes: [[CGRect]], _ pageDPI: [Int]) throws {
        let tmp = destination.deletingLastPathComponent().appendingPathComponent(".\(UUID().uuidString).pdf")
        let manager = FileManager.default
        defer { try? manager.removeItem(at: tmp) }
        guard let ctx = CGContext(tmp as CFURL, mediaBox: nil, nil) else {
            throw Problem("无法创建 PDF，请检查目标文件夹的写入权限。")
        }
        do {
            defer { ctx.closePDF() }
            for (index, item) in pages.enumerated() {
                // Release each decoded page before opening the next one.
                try autoreleasepool {
                    let (image, points) = try raster(item.url, page: item.page, dpi: pageDPI.indices.contains(index) ? pageDPI[index] : dpi)
                    var area = CGRect(origin: .zero, size: points)
                    ctx.beginPage(mediaBox: &area)
                    // Draw behind an opaque raster so the visible page never changes.
                    textLayer(ctx, item.text, image: image, area: area,
                              boxes: index < boxes.count ? boxes[index] : [])
                    ctx.draw(image, in: area)
                    ctx.endPage()
                }
            }
        }
        guard let check = CGPDFDocument(tmp as CFURL), check.numberOfPages == pages.count else {
            throw Problem("PDF 写入不完整，请检查磁盘可用空间。")
        }
        if manager.fileExists(atPath: destination.path) {
            _ = try manager.replaceItemAt(destination, withItemAt: tmp)
        } else {
            try manager.moveItem(at: tmp, to: destination)
        }
    }

    private static func textLayer(_ ctx: CGContext, _ text: String, image: CGImage,
                                  area: CGRect, boxes: [CGRect]) {
        let lines = text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
        let precise = boxes.count == lines.count
        let width = CGFloat(image.width), height = CGFloat(image.height)
        let step = height / CGFloat(max(1, lines.count))
        let font = CTFontCreateWithName("Helvetica" as CFString, 32, nil)
        let attributes = [NSAttributedString.Key(kCTFontAttributeName as String): font]
        for (i, content) in lines.enumerated() where !content.isEmpty {
            var box = CGRect(x: width * 0.04, y: step * (CGFloat(i) + 0.1), width: width * 0.92, height: step * 0.8)
            if precise {
                let clipped = boxes[i].intersection(CGRect(x: 0, y: 0, width: width, height: height))
                if !clipped.isEmpty { box = clipped }
            }
            let attr = NSAttributedString(string: String(content), attributes: attributes)
            let line = CTLineCreateWithAttributedString(attr)
            var ascent: CGFloat = 0, descent: CGFloat = 0
            let advance = CGFloat(CTLineGetTypographicBounds(line, &ascent, &descent, nil))
            guard advance > 0, ascent + descent > 0 else { continue }
            let sx = box.width / advance
            let sy = min(box.height / (ascent + descent), sx * 1.5)
            ctx.saveGState()
            ctx.scaleBy(x: area.width / width, y: area.height / height)
            ctx.translateBy(x: box.minX, y: height - box.midY - sy * (ascent - descent) / 2)
            ctx.scaleBy(x: sx, y: sy)
            ctx.textMatrix = .identity
            ctx.textPosition = .zero
            ctx.setTextDrawingMode(.invisible)
            CTLineDraw(line, ctx)
            ctx.restoreGState()
        }
    }
}
