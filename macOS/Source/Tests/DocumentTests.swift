import Foundation
import CoreGraphics
import ImageIO
import PDFKit

// Compile this file with Sources/Documents.swift as a separate test executable.
@main struct DocumentTests {
    static func check(_ OK: Bool, _ message: String) {
        precondition(OK, message)
    }

    static func expectFailure<T>(_ block: () throws -> T) {
        do { _ = try block(); fatalError("Expected an error") }
        catch { check(!error.localizedDescription.isEmpty, "Missing error message") }
    }

    static func black(_ image: CGImage, x: Int, y: Int) -> Bool {
        let bytes = image.dataProvider!.data! as Data
        return bytes[image.bytesPerRow * y + 4 * x] < 128
    }

    static func main() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try fm.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: root) }

        check(try Documents.pages("  ", count: 3) == [1,2,3], "empty range")
        check(try Documents.pages("3， 1, 2–4、2", count: 4) == [3,1,2,4], "range order")
        for value in ["1-0","0","-1","2-1","1,,3","1-3-4","7","一","4-","999999999999999999999"] {
            expectFailure { try Documents.pages(value, count: 4) }
        }

        let src = root.appendingPathComponent("调值 测试.pdf")
        var box = CGRect(x: 0, y: 0, width: 240, height: 120)
        let pdf = CGContext(src as CFURL, mediaBox: &box, nil)!
        for _ in 0..<2 {
            pdf.beginPage(mediaBox: &box)
            pdf.setFillColor(gray: 0, alpha: 1)
            pdf.fill(CGRect(x: 12, y: 80, width: 160, height: 15))
            pdf.endPage()
        }
        pdf.closePDF()
        check(try Documents.pageCount(src) == 2, "PDF page count")
        let image = try Documents.render(src, page: 1, dpi: 144)
        check(image.width == 480 && image.height == 240, "DPI")
        check(black(image, x: 25, y: 51) && !black(image, x: 25, y: 80), "scale content with DPI")
        let capped = try Documents.render(src, page: 1, dpi: 8000)
        check(capped.width * capped.height < 18_050_000, "safety cap")
        expectFailure { try Documents.render(src, page: 0, dpi: 144) }
        expectFailure { try Documents.render(src, page: 3, dpi: 144) }
        expectFailure { try Documents.render(src, page: 1, dpi: 0) }

        let rotated = root.appendingPathComponent("rotated.pdf")
        let input = PDFDocument(url: src)!
        input.page(at: 0)!.rotation = 90
        input.page(at: 1)!.setBounds(CGRect(x: 10,y: 10,width: 100,height: 90), for: .cropBox)
        check(input.write(to: rotated), "rotate test document")
        let turn = try Documents.render(rotated, page: 1, dpi: 144)
        check(turn.width == 240 && turn.height == 480, "PDF rotation")
        check(black(turn, x: 170, y: 40) && !black(turn, x: 50, y: 40), "rotate PDF content")
        let crop = try Documents.render(rotated, page: 2, dpi: 72)
        check(crop.width == 100 && crop.height == 90, "PDF crop")

        check(black(crop, x: 3, y: 10) && !black(crop, x: 3, y: 25), "honour crop offset")
        let tif = root.appendingPathComponent("连续扫描.tiff")
        let t = CGImageDestinationCreateWithURL(tif as CFURL, "public.tiff" as CFString, 2, nil)!
        CGImageDestinationAddImage(t, image, nil)
        CGImageDestinationAddImage(t, turn, nil)
        check(CGImageDestinationFinalize(t), "TIFF fixture")
        check(try Documents.pageCount(tif) == 2, "TIFF frame count")
        check(try Documents.render(tif, page: 2, dpi: 72).width == 240, "TIFF second frame")
        let jpg = root.appendingPathComponent("rotation.jpg")
        let j = CGImageDestinationCreateWithURL(jpg as CFURL, "public.jpeg" as CFString, 1, nil)!
        CGImageDestinationAddImage(j, image, [kCGImagePropertyOrientation: 6] as CFDictionary)
        check(CGImageDestinationFinalize(j), "JPEG fixture")
        check(try Documents.render(jpg, page: 1, dpi: 200).width == 240, "EXIF rotation")

        let text = "方言语音\ntɕʰiɑŋ⁵⁵ əː n̩ ˧˥"
        let pages: [Documents.OutputPage] = [(src, 1, text), (tif, 2, "IPA 123")]
        expectFailure { try Documents.export(pages, to: src, dpi: 144) }
        expectFailure { try Documents.export([], to: src, dpi: 144) }
        let alias = root.appendingPathComponent("linked.pdf")
        try fm.linkItem(at: src, to: alias)
        expectFailure { try Documents.export(pages, to: alias, dpi: 144) }
        let txt = root.appendingPathComponent("结果.txt")
        let md = root.appendingPathComponent("结果.md")
        let out = root.appendingPathComponent("结果.pdf")
        try Documents.export(pages, to: txt, dpi: 144)
        check(try String(contentsOf: txt, encoding: .utf8) == text + "\n\nIPA 123", "lossless UTF-8 TXT")
        try Documents.export(pages, to: md, dpi: 144)
        check(try String(contentsOf: md, encoding: .utf8).contains("第 2 页"), "Markdown headings")
        let boxes = [[CGRect(x: 24, y: 50, width: 320, height: 30), CGRect(x: 24, y: 120, width: 400, height: 30)]]
        try Documents.export(pages, to: out, dpi: 144, boxes: boxes)
        try Documents.export(pages, to: out, dpi: 144, boxes: boxes)
        let search = PDFDocument(url: out)!
        check(search.pageCount == 2, "PDF page count")
        let result = search.string ?? ""
        print("PDF text:", result)
        for key in ["方言", "tɕʰiɑŋ⁵⁵", "əː", "n̩", "˧˥", "IPA 123"] {
            check(result.contains(key), "Missing searchable PDF text: \(key)")
        }
        let read = try Documents.render(out, page: 1, dpi: 144)
        check(read.width == image.width && read.height == image.height, "natural PDF size")
        let original = image.dataProvider!.data! as Data
        let saved = read.dataProvider!.data! as Data
        check(original == saved, "OCR text must not change visible pixels")
        let first = search.page(at: 0)!
        let highlight = search.findString("方言语音", withOptions: []).first!.bounds(for: first)
        print("selection", highlight)
        check(abs(highlight.midY - 87.5) < 4 && abs(highlight.midX - 92) < 4, "top-left OCR box to PDF coordinates")

        let before = try Data(contentsOf: out)
        expectFailure { try Documents.export([(src, 3, "")], to: out, dpi: 144) }
        check(try Data(contentsOf: out) == before, "failed export must not destroy existing PDF")
        print("Document tests passed")
    }
}
