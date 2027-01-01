// SPDX-License-Identifier: AGPL-3.0-only
import Foundation
import PDFKit

enum CLI {
    private static let help = """
    cheese-ocr v1.2.0 · cheeseocrV1.1 · macOS arm64
    用法  <可执行文件> --cli [选项] 图片或 PDF [更多输入文件…]

      --mode auto      整页识别，检测文字并复核标音（默认）
             layout    完整排版，输出 .docx 或 .md 可保留图表
             two       双栏文献，先左后右
             book      按行切分，适合单栏书页
             line      已裁好的单行音标，跳过检测和方向判断
             extract   直接提取 PDF 文字层，扫描页请改用 auto
      --keep-margins   版面识别时保留页眉、页脚和页码
      --vision         尝试系统版面增强（需 macOS 26 及相应 SDK 构建）
      --pages 1,3-5    每个文件的页码，从 1 开始，默认全部
      --dpi 200        PDF 渲染分辨率，默认 200，超大页会缩小
      --no-orient      不判断文字行是否倒置
      --refine         启用标音校订规则，默认保留模型原文
      -o, --output     合并写入 .txt、.md、.docx、.pdf 或 .json 文件
      -h, --help       显示帮助
      --               后续参数均视为文件名

    省略 -o 时在标准输出打印纯文本。JSON 中的行框 box 是 [x, y, 宽, 高]，
    以页面左上角为原点，单位为渲染后的像素。无法定位的行用空数组表示。

    示例  <可执行文件> --cli --pages 1,3-5 -o 识别结果.pdf 扫描件.pdf
          <可执行文件> --cli --mode line --refine 行图.png
    """

    private struct Options {
        var mode: Method = .auto
        var pages = ""
        var dpi = 200
        var orient = true
        var refine = false
        var keepMargins = false
        var useVision = false
        var output: URL?
        var inputs = [URL]()

        init?(_ args: [String]) throws {
            if args.isEmpty { return nil }
            var it = args.makeIterator()
            var filesOnly = false
            while let arg = it.next() {
                if filesOnly || !arg.hasPrefix("-") {
                    inputs.append(URL(fileURLWithPath: arg))
                    continue
                }
                switch arg {
                case "--": filesOnly = true
                case "-h", "--help": return nil
                case "--no-orient": orient = false
                case "--refine": refine = true
                case "--keep-margins": keepMargins = true
                case "--vision": useVision = true
                case "--mode":
                    let methods: [String: Method] = ["auto": .auto, "layout": .layout, "two": .two, "book": .book,
                                                     "line": .line, "extract": .extract]
                    guard let key = it.next(), let method = methods[key] else {
                        throw OCRProblem("--mode 需指定 auto、layout、two、book、line 或 extract。")
                    }
                    mode = method
                case "--pages":
                    guard let value = it.next() else { throw OCRProblem("--pages 后请填写页码。") }
                    pages = value
                case "--dpi":
                    guard let value = it.next(), let n = Int(value), n > 0 else {
                        throw OCRProblem("--dpi 后请填写正整数。")
                    }
                    dpi = n
                case "-o", "--output":
                    guard output == nil, let value = it.next(),
                          ["txt","md","markdown","docx","pdf","json"].contains((value as NSString).pathExtension.lowercased()) else {
                        throw OCRProblem("请用 -o 指定一个 TXT、Markdown、Word (.docx)、PDF 或 JSON 输出文件。")
                    }
                    output = URL(fileURLWithPath: value)
                default:
                    throw OCRProblem("未知选项“\(arg)”，可用 --help 查看用法。")
                }
            }
            guard !inputs.isEmpty else { throw OCRProblem("请指定至少一个图片或 PDF 文件。") }
        }
    }

    private struct Page {
        let file: URL
        let number: Int
        let width: Int
        let height: Int
        let result: Recognition
        let original: [String]?

        func json() -> [String: Any] {
            let rows = result.lines.indices.map { i -> [String: Any] in
                let box = result.boxes[i]
                let coords: [CGFloat] = box.isEmpty ? [] : [box.minX, box.minY, box.width, box.height]
                var row: [String: Any] = ["text": result.lines[i], "box": coords]
                if let original { row["raw"] = original[i] }
                return row
            }
            var item: [String: Any] = ["file": file.lastPathComponent, "page": number,
                    "width": width, "height": height, "text": result.text, "lines": rows]
            if !result.warnings.isEmpty { item["warnings"] = result.warnings }
            if let layout = result.layout, let data = try? JSONEncoder().encode(layout) {
                item["layout"] = try? JSONSerialization.jsonObject(with: data)
            }
            return item
        }
    }

    static func extract(_ url: URL, page: Int) throws -> Recognition {
        try extract(url, page: page, dpi: 200)
    }

    static func extract(_ url: URL, page: Int, dpi: Int) throws -> Recognition {
        try textLayer(url, page, dpi).result
    }

    /// PDFKit uses page coordinates, while the image engine uses pixels from the top left.
    /// Match the crop, rotation and downsampling in Documents.render without rasterizing.
    private static func textLayer(_ url: URL, _ number: Int, _ dpi: Int) throws -> Page {
        guard url.pathExtension.lowercased() == "pdf", let doc = PDFDocument(url: url) else {
            throw OCRProblem("提取原文需要 PDF 文件，图片请改用整页识别。")
        }
        guard !doc.isLocked, doc.allowsCopying else { throw OCRProblem("PDF 已锁定或不允许复制文字。") }
        guard number >= 1, number <= doc.pageCount, let sheet = doc.page(at: number-1),
              let ref = sheet.pageRef else { throw OCRProblem("无法读取指定的 PDF 页面。") }
        guard let text = sheet.string, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw OCRProblem("本页没有可提取的文字层，请改用整页识别。")
        }
        let crop = ref.getBoxRect(.cropBox).intersection(ref.getBoxRect(.mediaBox))
        let size = ref.rotationAngle % 180 == 0 ? crop.size : CGSize(width: crop.height, height: crop.width)
        let k = try Documents.scale(size, requested: CGFloat(dpi) / 72)
        let width = Int(ceil(size.width * k)), height = Int(ceil(size.height * k))
        let frame = CGRect(x: 0, y: 0, width: width, height: height)
        let transform = ref.getDrawingTransform(.cropBox, rect: CGRect(origin: .zero, size: size),
                                                rotate: 0, preserveAspectRatio: false)
        var result = Recognition(lines: [], boxes: [])
        for line in text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline) {
            result.lines.append(String(line))
            var box = CGRect.zero
            if !line.isEmpty {
                let range = NSRange(line.startIndex..<line.endIndex, in: text)
                if let selection = sheet.selection(for: range) {
                    let r = selection.bounds(for: sheet).applying(transform)
                    let clipped = CGRect(x: r.minX*k, y: CGFloat(height)-r.maxY*k,
                                         width: r.width*k, height: r.height*k).intersection(frame)
                    if !clipped.isEmpty { box = clipped }
                }
            }
            result.boxes.append(box)
        }
        return Page(file: url, number: number, width: width, height: height, result: result, original: nil)
    }

    private static func process(_ options: Options, models: URL) throws {
        let engine = options.mode == .extract ? nil : try Engine(folder: models)
        var pages = [Page]()
        for file in options.inputs {
            let numbers = try Documents.pages(options.pages, count: Documents.pageCount(file))
            for n in numbers {
                do {
                    let page = try autoreleasepool { () throws -> Page in
                        let item: Page
                        if let engine {
                            let image = try Documents.render(file, page: n, dpi: options.dpi)
                            let result = try engine.recognize(image, method: options.mode, orient: options.orient, keepMargins: options.keepMargins, useVision: options.useVision)
                            item = Page(file: file, number: n, width: image.width, height: image.height,
                                        result: result, original: nil)
                        } else {
                            item = try textLayer(file, n, options.dpi)
                        }
                        guard options.refine else { return item }
                        let edited = Recognition(lines: item.result.lines.map(Linguistics.refine), boxes: item.result.boxes, layout: item.result.layout, warnings: item.result.warnings)
                        return Page(file: file, number: n, width: item.width, height: item.height,
                                    result: edited, original: item.result.lines)
                    }
                    for note in page.result.warnings {
                        FileHandle.standardError.write(Data(("cheese-ocr：" + note + "\n").utf8))
                    }
                    pages.append(page)
                } catch {
                    throw OCRProblem("《\(file.lastPathComponent)》第 \(n) 页：\(error.localizedDescription)")
                }
            }
        }
        guard let output = options.output else {
            print(pages.map { $0.result.text }.joined(separator: "\n\n"))
            return
        }
        if output.pathExtension.lowercased() == "json" {
            if let id = try? output.resourceValues(forKeys: [.fileResourceIdentifierKey]).fileResourceIdentifier {
                for input in options.inputs {
                    let inputID = try? input.resourceValues(forKeys: [.fileResourceIdentifierKey]).fileResourceIdentifier
                    if id.isEqual(inputID) { throw OCRProblem("请勿用 JSON 覆盖输入文件。") }
                }
            }
            let data = try JSONSerialization.data(withJSONObject: ["pages": pages.map { $0.json() }],
                                                  options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
            try data.write(to: output, options: .atomic)
        } else {
            if output.pathExtension.lowercased() == "docx" {
                try LayoutWord.export(pages.map { ($0.file, $0.number, $0.result.text) },
                                      to: output, dpi: options.dpi, layouts: pages.map { $0.result.layout })
            } else if ["md", "markdown"].contains(output.pathExtension.lowercased()), options.mode == .layout {
                try LayoutMarkdown.export(pages.map { ($0.file, $0.number, $0.result.text) },
                                          to: output, dpi: options.dpi, layouts: pages.map { $0.result.layout })
            } else {
                try Documents.export(pages.map { ($0.file, $0.number, $0.result.text) },
                                 to: output, dpi: options.dpi, boxes: pages.map { $0.result.boxes })
            }
        }
    }

    static func run(_ args: [String], models: URL) -> Int32 {
        var status: Int32 = 2
        do {
            guard let options = try Options(args) else { print(help); return 0 }
            status = 1
            try process(options, models: models)
            return 0
        } catch {
            FileHandle.standardError.write(Data("cheese-ocr：\(error.localizedDescription)\n".utf8))
            return status
        }
    }
}
