import Foundation
import CoreGraphics
import CoreText
import ImageIO

// swiftc Sources/Documents.swift Tests/Fixtures.swift -o fixtures
// ./fixtures <output-directory>
// The illustrations are newly typeset samples, not excerpts from a published book.
@main struct Fixtures {
    enum Style { case title, heading, body, example }
    struct Row {
        let text: String
        let style: Style
        init(_ text: String, _ style: Style = .body) {
            self.text = text
            self.style = style
        }
    }

    static let first: [Row] = [
        Row("普通话的声调与标音", .title),
        Row("一、同一个音节的四种读法", .heading),
        Row("把“妈、麻、马、骂”依次念一遍。四个字的声母"),
        Row("和韵母相同，区别在于音高的变化。"),
        Row("妈 [ma⁵⁵]    麻 [ma³⁵]    马 [ma²¹⁴]    骂 [ma⁵¹]", .example),
        Row("用五度制记录调值，最高记作 5，最低记作 1。"),
        Row("阴平 [ma˥]    阳平 [ma˧˥]    上声 [ma˨˩˦]    去声 [ma˥˩]", .example),
        Row("二、送气和不送气", .heading),
        Row("读下面的字，把手掌放在嘴前，比较气流的强弱。"),
        Row("鸡 [tɕi⁵⁵]    七 [tɕʰi⁵⁵]    西 [ɕi⁵⁵]", .example),
        Row("“鸡”和“七”的声母都是舌面前塞擦音。"),
        Row("送气音右上角的小字母 [ʰ] 是送气的标记。"),
        Row("三、比较练习", .heading),
        Row("再读“八、趴”和“搭、他”。哪些声母送气？"),
        Row("八 [pa⁵⁵]    趴 [pʰa⁵⁵]    搭 [ta⁵⁵]    他 [tʰa⁵⁵]", .example)
    ]
    static let second: [Row] = [
        Row("方言调查中的语音记录", .title),
        Row("一、记音和记字", .heading),
        Row("调查者问：“这个东西，你们这儿怎么说？”"),
        Row("受访者说完，调查者先记下读音，再核对用字。"),
        Row("粤语书面材料中可以见到“佢、冇、嘅、喺”。"),
        Row("原话举例    佢今日冇嚟。", .example),
        Row("二、附标的位置", .heading),
        Row("元音上面的波浪号表示鼻化。比较下面两组音。"),
        Row("口元音 [a] [ɛ] [ɔ]    鼻化元音 [ã] [ɛ̃] [ɔ̃]", .example),
        Row("成音节辅音 [n̩] [m̩]    长元音 [iː] [uː] [ɑː]", .example),
        Row("三、编号和调值", .heading),
        Row("整理材料时，注意区分音节的序号和声调数字。"),
        Row("音节序号 σ₁、σ₂    元音编号 V₁、V₂", .example),
        Row("调值示例 [ŋa²¹] [tʰɔ³³] [tɕʰiɑŋ⁵⁵]", .example),
        Row("校对时，还要检查附标有没有落到相邻的字母上。")
    ]
    static let left: [Row] = [
        Row("一、声母辨音", .heading),
        Row("先读左栏的三组例字。"),
        Row("每组声母的发音部位相同。"),
        Row("第一组    八 [pa]    趴 [pʰa]", .example),
        Row("第二组    搭 [ta]    他 [tʰa]", .example),
        Row("第三组    鸡 [tɕi]    七 [tɕʰi]", .example),
        Row("比较两个音的送气情况。"),
        Row("把送气的字圈出来。")
    ]
    static let right: [Row] = [
        Row("二、声调辨音", .heading),
        Row("再读右栏的四个音节。"),
        Row("第一声    妈 [ma⁵⁵]", .example),
        Row("第二声    麻 [ma³⁵]", .example),
        Row("第三声    马 [ma²¹⁴]", .example),
        Row("第四声    骂 [ma⁵¹]", .example),
        Row("哪一个音节的声调是降调？"),
        Row("把它的调值记下来。")
    ]
    static let size = CGSize(width: 504, height: 648)
    static let dpi = 200

    // Use a serif face for the main text and a separate Latin font for IPA.
    static func line(_ row: Row, size: CGFloat) -> CTLine {
        let cn = (row.style == .title || row.style == .heading) ? "PingFangSC-Semibold" : "STSongti-SC-Regular"
        let base = CTFontCreateWithName(cn as CFString, size, nil)
        let ipa = CTFontCreateWithName("TimesNewRomanPSMT" as CFString, size * 1.08, nil)
        let key = NSAttributedString.Key(kCTFontAttributeName as String)
        let text = NSMutableAttributedString(string: row.text, attributes: [key: base])
        var offset = 0
        for c in row.text {
            let n = c.utf16.count
            let value = c.unicodeScalars.first!.value
            if value < 0x2000 || (0x2070...0x209f).contains(value) {
                text.addAttribute(key, value: ipa, range: NSRange(location: offset, length: n))
            }
            offset += n
        }
        return CTLineCreateWithAttributedString(text)
    }

    @discardableResult
    static func draw(_ row: Row, _ ctx: CGContext, x: CGFloat, y: CGFloat,
                     width: CGFloat, fontSize: CGFloat, center: Bool = false) -> CGRect {
        let line = line(row, size: fontSize)
        let advance = CGFloat(CTLineGetTypographicBounds(line, nil, nil, nil))
        let ratio = min(1, width / max(advance, 1))
        ctx.saveGState()
        ctx.translateBy(x: x + (center ? (width - advance * ratio) / 2 : 0), y: y)
        ctx.scaleBy(x: ratio, y: ratio)
        ctx.textMatrix = .identity
        ctx.textPosition = .zero
        ctx.setFillColor(gray: 0, alpha: 1)
        CTLineDraw(line, ctx)
        ctx.restoreGState()
        let bounds = CTLineGetBoundsWithOptions(line, .useGlyphPathBounds)
        return CGRect(x: x + bounds.minX * ratio, y: y + bounds.minY * ratio,
                      width: bounds.width * ratio, height: bounds.height * ratio)
    }

    static func writeText(_ rows: [Row], _ url: URL) throws {
        try rows.map(\.text).joined(separator: "\n").write(to: url, atomically: true, encoding: .utf8)
    }

    static func png(_ image: CGImage, _ url: URL) {
        let dst = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(dst, image, nil)
        precondition(CGImageDestinationFinalize(dst), "PNG write failed")
    }

    static func main() throws {
        guard CommandLine.arguments.count == 2 else {
            print("Usage: fixtures <output-directory>")
            exit(2)
        }
        let dir = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        func file(_ name: String) -> URL { dir.appendingPathComponent(name) }
        let source = file("language.pdf")
        var media = CGRect(origin: .zero, size: size)
        let ctx = CGContext(source as CFURL, mediaBox: &media, nil)!
        let single = first[9]
        var lineBox = CGRect.zero
        for page in [first, second] {
            ctx.beginPage(mediaBox: &media)
            var y: CGFloat = size.height - 62
            for row in page {
                let pt: CGFloat
                switch row.style {
                case .title: pt = 24
                case .heading: pt = 16; y -= 13
                case .body: pt = 15
                case .example: pt = 16
                }
                let indent: CGFloat = row.style == .example ? 16 : 0
                let frame = draw(row, ctx, x: 42 + indent, y: y, width: size.width - 84 - indent,
                                 fontSize: pt, center: row.style == .title)
                if row.text == single.text { lineBox = frame }
                y -= row.style == .title ? 42 : 34
            }
            ctx.endPage()
        }
        ctx.closePDF()
        try writeText(first + [Row("")] + second, file("language.txt"))
        try writeText(first, file("page-1.txt"))
        try writeText(second, file("page-2.txt"))
        let scan = try Documents.render(source, page: 1, dpi: dpi)
        png(scan, file("page-1.png"))

        let k = CGFloat(dpi) / 72
        let crop = CGRect(x: lineBox.minX * k, y: (size.height - lineBox.maxY) * k,
                          width: lineBox.width * k, height: lineBox.height * k).insetBy(dx: -10, dy: -8).integral
        let singleImage = scan.cropping(to: crop)!
        png(singleImage, file("line.png"))
        try writeText([single], file("line.txt"))

        let width = 580, height = 320, scale = 3
        let cols = CGContext(data: nil, width: width * scale, height: height * scale, bitsPerComponent: 8,
                             bytesPerRow: 0, space: CGColorSpaceCreateDeviceGray(),
                             bitmapInfo: CGImageAlphaInfo.none.rawValue)!
        cols.scaleBy(x: CGFloat(scale), y: CGFloat(scale))
        cols.setFillColor(gray: 1, alpha: 1)
        cols.fill(CGRect(x: 0, y: 0, width: width, height: height))
        for (column, rows) in [left, right].enumerated() {
            let x = CGFloat(34 + column * 282)
            for (i, row) in rows.enumerated() {
                let y = CGFloat(height - 44 - i * 34 - (i == 0 ? 0 : 7))
                draw(row, cols, x: x, y: y, width: 230, fontSize: i == 0 ? 18 : 15)
            }
        }
        png(cols.makeImage()!, file("columns.png"))
        try writeText(left + right, file("columns.txt"))
        print("Wrote two 15-line pages, a scan (\(scan.width)×\(scan.height)), \(single.text) (\(singleImage.width)×\(singleImage.height)) and two 8-line columns.")
    }
}
