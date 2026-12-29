// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CoreGraphics
import ImageIO

// Standalone harness. No model or user files are loaded.
struct OCRProblem: Error { let message: String; init(_ message: String) { self.message = message } }
struct Recognition {
    var lines: [String]
    var boxes: [CGRect]
    var layout: LayoutPlan? = nil
}
enum Documents {
    static func render(_ url: URL, page: Int, dpi: Int) throws -> CGImage {
        throw OCRProblem("Unexpected file access")
    }
}

@main struct LayoutTests {
    static func main() throws {
        let w = 720, h = 900
        var pixels = [UInt8](repeating: 255, count: w*h)
        func mark(_ x: Int, _ y: Int, _ width: Int, _ height: Int) {
            for j in y..<(y+height) { for i in x..<(x+width) { pixels[j*w+i] = 24 } }
        }
        for x in [60, 330, 600] { mark(x, 171, 2, 182) }
        for y in [171, 261, 351] { mark(60, y, 542, 2) }
        for y in [200, 290] { for x in [100, 400] {
            for i in 0..<4 { mark(x + i*12, y, 7, 20) }
        } }
        let provider = CGDataProvider(data: Data(pixels) as CFData)!
        let image = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 8, bytesPerRow: w,
                            space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGBitmapInfo(rawValue: 0),
                            provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
        let raw = Recognition(lines: ["声母 韵母", "tɕʰiɑŋ⁵⁵", "38"],
                              boxes: [CGRect(x: 90, y: 195, width: 410, height: 28),
                                      CGRect(x: 90, y: 285, width: 410, height: 28),
                                      CGRect(x: 345, y: 860, width: 23, height: 14)])
        func run(_ incomplete: Bool, keep: Bool = false) throws -> Recognition {
            try LayoutEngine.process(image, raw: raw, keepMargins: keep, progress: { _,_ in }) { jobs in
                precondition(jobs.count == 4)
                return ["声母", "韵母", incomplete ? "" : "tɕʰ", incomplete ? "" : "iɑŋ⁵⁵"]
            }
        }
        let result = try run(false)
        precondition(result.lines == ["声母\t韵母", "tɕʰ\tiɑŋ⁵⁵"])
        let retained = try run(false, keep: true)
        precondition(retained.lines.last == "38")
        let incomplete = try run(true)
        precondition(incomplete.lines.contains("〔待校对原行〕tɕʰiɑŋ⁵⁵"))
        var plan = result.layout!
        _ = try JSONDecoder().decode(LayoutPlan.self, from: JSONEncoder().encode(plan))
        let output = try LayoutMarkdown.page(plan, text: "声母\t韵母\ntɕ\tɛ̃") { _ in "unexpected" }
        precondition(output.contains("| tɕ | ɛ̃ |"))
        let edited = try LayoutMarkdown.page(plan, text: "声母和韵母\ntɕ\tɛ̃") { _ in "unexpected" }
        precondition(edited.contains("<pre>声母和韵母"))
        plan.blocks.append(LayoutBlock(kind: "figure", index: 0, box: [0,0,50,50], paragraph: nil,
                                       rows: nil, cols: nil, ruled: nil, sourceLines: nil, cells: nil,
                                       start: 2, length: 1, text: "〔插图 1〕", hidden: false))
        plan.rowKinds?.append("figure")
        let fallback = try LayoutMarkdown.page(plan, text: "手动改过\n增加\n一行\n<ok>") { _ in "![图](fig.png)" }
        precondition(fallback.contains("&lt;ok&gt;") && fallback.contains("![图](fig.png)"))
        struct SampleLine: Decodable {
            let box: [Int]
            let text: String
        }
        let file = URL(fileURLWithPath: "Tests/LayoutSample.png")
        let source = CGImageSourceCreateWithURL(file as CFURL, nil)!
        let scan = CGImageSourceCreateImageAtIndex(source, 0, nil)!
        let lineData = try Data(contentsOf: URL(fileURLWithPath: "Tests/LayoutSample.json"))
        let sample = try JSONDecoder().decode([SampleLine].self, from: lineData)
        let detected = Recognition(lines: sample.map { $0.text }, boxes: sample.map { layoutRect($0.box) })
        let analyzed = try LayoutEngine.analyse(scan, detected)
        let blocks = analyzed.blocks
        precondition(blocks.count == 18 && blocks[0].kind == "header" && blocks[1].kind == "title")
        precondition(blocks[2].index == 2 && blocks[7].index == 3)
        precondition(blocks[13].rows == 5 && blocks[13].cols == 4)
        precondition(blocks[13].cells?.allSatisfy { $0.crop.count == 1 } == true)
        precondition(blocks[14].kind == "figure" && blocks[15].kind == "caption")
        precondition(blocks[16].kind == "footnote" && blocks[17].kind == "pageNumber")
        print("Swift layout tests passed")
    }
}
