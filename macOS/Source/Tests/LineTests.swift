import CoreGraphics
import CoreText
import Foundation

@main
struct LineTests {
    static func draw(_ w: Int = 1000, _ h: Int = 600, dark: Bool = false,
                     _ body: (CGContext) -> Void) -> CGImage {
        let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                            bytesPerRow: w, space: CGColorSpaceCreateDeviceGray(),
                            bitmapInfo: CGImageAlphaInfo.none.rawValue)!
        ctx.setFillColor(gray: dark ? 0.08 : 0.94, alpha: 1)
        ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
        ctx.setFillColor(gray: dark ? 0.95 : 0.09, alpha: 1)
        body(ctx)
        return ctx.makeImage()!
    }

    static func text(_ label: String, ctx: CGContext, x: Int, baseline: Int, size: CGFloat = 34) {
        let font = CTFontCreateWithName("PingFangSC-Regular" as CFString, size, nil)
        let attrs: [CFString: Any] = [kCTFontAttributeName: font,
                                      kCTForegroundColorFromContextAttributeName: true]
        let s = CFAttributedStringCreate(nil, label as CFString, attrs as CFDictionary)!
        ctx.textPosition = CGPoint(x: x, y: ctx.height - baseline)
        CTLineDraw(CTLineCreateWithAttributedString(s), ctx)
    }

    static func main() {
        for dark in [false, true] {
            let image = draw(dark: dark) { c in
                text("普通话和各地方言的音系", ctx: c, x: 100, baseline: 70)
                text("tʂʰaŋ⁵⁵   [sɿ˥˩]   ɛ̃   ŋ̍   ɐː", ctx: c, x: 50, baseline: 146)
                text("汉语语言学  Phonetics  123", ctx: c, x: 200, baseline: 217)
            }
            let result = LineFinder.boxes(in: image, columns: 0)
            print("Mixed, dark=\(dark):", result)
            precondition(result.count == 3)
            for (box, point) in zip(result, [CGPoint(x: 111, y: 56), CGPoint(x: 60, y: 136),
                                            CGPoint(x: 216, y: 205)]) {
                precondition(box.contains(point))
                let crop = image.cropping(to: box)!
                precondition(LineFinder.boxes(in: crop, columns: 1).count == 1)
            }
        }
        let page = draw { c in
            text("第一章  语音与方言", ctx: c, x: 350, baseline: 48)
            for i in 0..<7 {
                text("普通话和各地方言的音系", ctx: c, x: 30, baseline: 124 + i * 56)
                text("汉语方言词汇的历史演变", ctx: c, x: 555, baseline: 124 + i * 56)
            }
        }
        for n in [0, 1, 2] {
            let result = LineFinder.boxes(in: page, columns: n)
            print("Columns \(n):", result.count)
            precondition(result.count == (n == 1 ? 8 : 15))
            if n != 1 {
                precondition(result[0].minY < 50)
                precondition(result[7].minX < 100 && result[7].minY > 380)
                precondition(result[8].minX > 500 && result[8].minY < 120)
            }
        }
        let accents = draw(480, 160) { c in
            c.fill(CGRect(x: 50, y: 70, width: 45, height: 28))
            c.fill(CGRect(x: 58, y: 104, width: 9, height: 4))
            c.fill(CGRect(x: 80, y: 59, width: 5, height: 6))
            c.fill(CGRect(x: 400, y: 147, width: 1, height: 1))
        }
        let result = LineFinder.boxes(in: accents, columns: 1)
        print("Diacritics:", result)
        precondition(result.count == 1 && result[0].minY <= 52 && result[0].maxY >= 101)
        let blank = draw { _ in }
        precondition(LineFinder.boxes(in: blank, columns: 0).isEmpty)
        let scan = draw { ctx in
            for i in 0..<1000 {
                ctx.setFillColor(gray: 0.58 + CGFloat(i) * 0.0004, alpha: 1)
                ctx.fill(CGRect(x: i, y: 0, width: 1, height: 600))
            }
            ctx.setFillColor(gray: 0.12, alpha: 1)
            for i in 1...300 {
                ctx.fill(CGRect(x: 2 + 97 * i % 995, y: 2 + 13 * i % 595, width: 1, height: 1))
            }
            text("语音学", ctx: ctx, x: 90, baseline: 128)
            text("声调描写", ctx: ctx, x: 740, baseline: 290)
        }
        let scanned = LineFinder.boxes(in: scan, columns: 1)
        print("Shadows and isolated noise:", scanned)
        precondition(scanned.count == 2 && scanned[0].maxX < 210 && scanned[1].minX > 720)
        let book = draw(2400, 3450) { ctx in
            for i in 0..<60 {
                text("中国语言学史研究   ɐː³³   tɕʰ   ǃ   汉语方言的词汇和语法", ctx: ctx,
                     x: 70, baseline: 120 + i * 54, size: 36)
            }
        }
        let before = Date()
        let bookResult = LineFinder.boxes(in: book, columns: 0)
        print("High-resolution:", bookResult.count, "lines,", Date().timeIntervalSince(before), "s")
        precondition(bookResult.count == 60)
        precondition(bookResult.first!.minY < 92 && bookResult.last!.maxY > 3302)
        print("LineFinder tests passed")
    }
}
