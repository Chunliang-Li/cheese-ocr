 // 2026-12-29 distribution edit: type both optional test dimensions explicitly for Swift 6.4. No production code changes.
// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CoreGraphics
import ImageIO

struct OCRProblem: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

struct LayoutCell {
    let row, col, rs, cs: Int
    let box: [Int]
    let crop: [[Int]]
    let backup: [Int]
    var text: String?
}
struct LayoutBlock {
    var modelGroup: Int?
    let kind: String, index: Int, box: [Int]
    let paragraph, rows, cols: Int?
    let ruled: Bool?, sourceLines: [Int]?
    var cells: [LayoutCell]?
    var start, length: Int?, text: String?, hidden: Bool?
}
struct LayoutPlan {
    var blocks: [LayoutBlock]
    var modelsUsed: [String]? = nil, modelRegions: [String]? = nil, modelTables: [String]? = nil
    var sourceText: [String]? = nil, usedSystemHints: Bool? = nil
    var width: Int? = nil, height: Int? = nil, rowKinds: [String]? = nil
}

func layoutRect(_ values: [Int]) -> CGRect {
    guard values.count == 4 else { return .zero }
    return CGRect(x: values[0], y: values[1], width: values[2], height: values[3])
}

enum Documents {
    static func render(_ url: URL, page: Int, dpi: Int) throws -> CGImage {
        let w = 64, h = 48
        var pixels = [UInt8](repeating: 236, count: w * h * 4)
        for y in 8..<28 { for x in 8..<32 {
            let i = (y * w + x) * 4; pixels[i] = 30; pixels[i + 1] = 110; pixels[i + 2] = 220
        } }
        let data = Data(pixels) as CFData
        guard let provider = CGDataProvider(data: data), let image = CGImage(width: w, height: h,
            bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4,
            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipLast.rawValue),
            provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent) else {
            throw OCRProblem("无法建立合成页图像。")
        }
        return image
    }
}

@main struct WordMacLayoutWordTests {
    static func check(_ condition: Bool, _ message: String) { precondition(condition, message) }
    static func expectFailure(_ body: () throws -> Void) {
        do { try body(); fatalError("Expected failure") } catch { check(!error.localizedDescription.isEmpty, "error message") }
    }
    static func unzip(_ archive: URL, into directory: URL) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/unzip")
        process.arguments = ["-qq", "-o", archive.path, "-d", directory.path]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = Pipe()
        process.standardError = Pipe()
        try process.run(); process.waitUntilExit()
        check(process.terminationStatus == 0, "unzip failed")
    }
    static func imageBlock(_ index: Int, _ marker: String, _ box: [Int]) -> LayoutBlock {
        LayoutBlock(modelGroup: nil, kind: "figure", index: index, box: box, paragraph: nil, rows: nil, cols: nil, ruled: nil, sourceLines: nil, cells: nil, start: nil, length: 1, text: marker, hidden: false)
    }
    static func main() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("word-mac-" + UUID().uuidString)
        try fm.createDirectory(at: root, withIntermediateDirectories: false)
        defer { try? fm.removeItem(at: root) }
        let source = root.appendingPathComponent("合成源.png")
        try Data("source".utf8).write(to: source)
        let marker = "〔插图 1〕"
        let layout = LayoutPlan(blocks: [
            imageBlock(0, marker, [8, 8, 24, 20]),
            imageBlock(1, "〔插图 2〕", [34, 8, 24, 20]),
            imageBlock(2, "〔插图 3〕", [8, 30, 24, 14]),
        ], width: 64, height: 48, rowKinds: ["text"])
        let text = "新增首行\n保留<&>  空白\t\nn̥\n\(marker)\n图题\n〔修改图 3〕\n校订尾行"
        let output = root.appendingPathComponent("结果.docx")
        try LayoutWord.export([(url: source, page: 1, text: text), (url: source, page: 2, text: "第二页")],
                             to: output, dpi: 144, layouts: [layout, nil], pageDPI: [144, 144])
        let extracted = root.appendingPathComponent("unzipped", isDirectory: true)
        try fm.createDirectory(at: extracted, withIntermediateDirectories: false)
        try unzip(output, into: extracted)
        let document = try String(contentsOf: extracted.appendingPathComponent("word/document.xml"), encoding: .utf8)
        check(document.contains("新增首行") && document.contains("第二页"), "all pages retained")
        check(document.contains("保留&lt;&amp;&gt;  空白</w:t><w:tab/>"), "special characters and whitespace retained")
        check(document.unicodeScalars.contains(where: { $0.value == 0x0325 }), "combining mark retained")
        check(document.contains("图题") && document.contains("〔修改图 3〕"), "caption and edited marker retained")
        check(!document.contains(marker), "unique original marker replaced")
        check(document.components(separatedBy: "<wp:inline").count - 1 == 3, "each image embedded exactly once")
        check(fm.fileExists(atPath: extracted.appendingPathComponent("word/media/image1.png").path), "first image embedded")
        check(fm.fileExists(atPath: extracted.appendingPathComponent("word/media/image2.png").path), "second image embedded")
        check(fm.fileExists(atPath: extracted.appendingPathComponent("word/media/image3.png").path), "third image embedded")
        check(document.contains("w:br w:type=\"page\""), "page break retained")

        let before = Data("untouched".utf8)
        try before.write(to: output)
        let invalid = LayoutPlan(blocks: [imageBlock(0, marker, [1000, 1000, 20, 20])], width: 64, height: 48, rowKinds: ["text"])
        expectFailure { try LayoutWord.export([(url: source, page: 1, text: marker)], to: output, dpi: 144, layouts: [invalid]) }
        check(try Data(contentsOf: output) == before, "failed export leaves existing document untouched")
        expectFailure { try LayoutWord.export([(url: source, page: 1, text: "x")], to: source, dpi: 144, layouts: [nil]) }

        let tableLayout = LayoutPlan(blocks: [LayoutBlock(modelGroup: nil, kind: "table", index: 0, box: [0, 0, 64, 32], paragraph: nil, rows: 2, cols: 2, ruled: true, sourceLines: nil, cells: [
            LayoutCell(row: 0, col: 0, rs: 2, cs: 1, box: [0, 0, 32, 32], crop: [], backup: [], text: nil),
            LayoutCell(row: 0, col: 1, rs: 1, cs: 1, box: [32, 0, 32, 16], crop: [], backup: [], text: nil),
            LayoutCell(row: 1, col: 1, rs: 1, cs: 1, box: [32, 16, 32, 16], crop: [], backup: [], text: nil),
        ], start: 0, length: 2, text: nil, hidden: false)], width: 64, height: 48, rowKinds: ["table", "table"])
        let tableOutput = root.appendingPathComponent("表格.docx")
        try LayoutWord.export([(url: source, page: 1, text: "合并\tB\n\tC")], to: tableOutput, dpi: 144, layouts: [tableLayout])
        let tableDir = root.appendingPathComponent("table-unzipped", isDirectory: true)
        try fm.createDirectory(at: tableDir, withIntermediateDirectories: false)
        try unzip(tableOutput, into: tableDir)
        let tableXML = try String(contentsOf: tableDir.appendingPathComponent("word/document.xml"), encoding: .utf8)
        check(tableXML.contains("<w:tbl>") && tableXML.contains("w:vMerge w:val=\"restart\"") && tableXML.contains("w:vMerge w:val=\"continue\""), "merged editable table retained")
        print("Mac Word export synthetic tests passed")
    }
}
