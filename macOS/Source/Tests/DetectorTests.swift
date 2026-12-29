import CoreGraphics
import Foundation

@main
struct DetectorTests {
    private struct Map {
        let width: Int
        let height: Int
        var prob: [Float]
        init(_ width: Int, _ height: Int) {
            self.width = width
            self.height = height
            prob = [Float](repeating: 0, count: width * height)
        }
        mutating func add(_ x: Int, _ y: Int, _ w: Int, _ h: Int, score: Float = 0.95, slope: Double = 0) {
            for i in 0..<w {
                let start = y + Int((slope * Double(i)).rounded())
                for j in start..<(start + h) { prob[j * width + x + i] = score }
            }
        }
        func detect(_ columns: Int = 1, scale: Int = 1) -> [Detector.Region] {
            Detector.regions(prob: prob, width: width, height: height,
                             original: CGSize(width: width * scale, height: height * scale),
                             columns: columns)
        }
        func image() -> CGImage {
            let bytes = prob.map { $0 > 0.5 ? UInt8(0) : 255 }
            return bytes.withUnsafeBytes { ptr in
                let data = CFDataCreate(nil, ptr.bindMemory(to: UInt8.self).baseAddress, ptr.count)!
                return CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 8,
                               bytesPerRow: width, space: CGColorSpaceCreateDeviceGray(),
                               bitmapInfo: CGBitmapInfo(rawValue: 0), provider: CGDataProvider(data: data)!,
                               decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
            }
        }
    }

    private static func verifyHorizontal(_ image: CGImage) {
        let w = image.width, h = image.height
        var bytes = [UInt8](repeating: 255, count: w * h)
        bytes.withUnsafeMutableBytes { ptr in
            let ctx = CGContext(data: ptr.baseAddress, width: w, height: h, bitsPerComponent: 8,
                                bytesPerRow: w, space: CGColorSpaceCreateDeviceGray(),
                                bitmapInfo: CGImageAlphaInfo.none.rawValue)!
            ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        }
        precondition(w >= 3 * h)
        for x in [w / 4, w / 2, w * 3 / 4] {
            let rows = (0..<h).filter { bytes[$0 * w + x] < 120 }
            precondition(rows.count >= 8)
            precondition(abs((rows.first! + rows.last!) / 2 - h / 2) <= 2)
        }
    }

    static func main() {
        var test = Map(300, 160)
        precondition(test.detect().isEmpty)
        precondition(Detector.boxes(prob: [], width: 2, height: 3, original: CGSize(width: 4, height: 6), columns: 1).isEmpty)
        test.add(50, 20, 100, 11)
        test.add(0, 60, 100, 11)
        test.add(10, 110, 20, 10, score: 0.43)
        test.add(100, 115, 100, 3)
        test.add(210, 110, 30, 30)
        test.add(211, 111, 28, 28, score: 0)
        let boxes = test.detect(scale: 2).map { $0.bounds }
        print("Filtered, expanded, clipped, scaled:", boxes)
        precondition(boxes.count == 2)
        precondition(boxes[0] == CGRect(x: 87, y: 27, width: 224, height: 46))
        precondition(boxes[1].minX == 0 && boxes[1].maxX == 211)
        test.prob[100] = .nan
        precondition(test.detect().isEmpty)

        var book = Map(600, 500)
        book.add(180, 30, 240, 22)
        for i in 0..<5 {
            book.add(30, 102 + i * 40, 227, 14)
            book.add(350, 99 + i * 40, 211, 14)
        }
        for columns in [0, 1, 2] {
            let result = book.detect(columns)
            precondition(result.count == 11 && result[0].bounds.midX > 290)
            precondition(result[1].bounds.midX < 200)
            if columns == 1 {
                precondition(result[2].bounds.midX > 400)
            } else {
                precondition(result[5].bounds.midX < 200 && result[6].bounds.midX > 400)
            }
        }

        for slope in [-0.18, 0, 0.15] {
            var skew = Map(480, 200)
            skew.add(50, 90, 370, 16, slope: slope)
            let regions = skew.detect()
            precondition(regions.count == 1)
            let image = regions[0].crop(from: skew.image())!
            print("Deskew:", slope, regions[0].bounds, image.width, image.height)
            verifyHorizontal(image)
        }
        var vertical = Map(220, 300)
        vertical.add(25, 25, 12, 250)
        let crop = vertical.detect()[0].crop(from: vertical.image())!
        verifyHorizontal(crop)

        var full = Map(1024, 1440)
        for row in 0..<50 { full.add(50, 20 + row * 27, 900, 11, slope: 0.02) }
        let start = Date()
        let result = full.detect(1, scale: 2)
        print("Page:", result.count, "lines,", Date().timeIntervalSince(start), "s")
        precondition(result.count == 50)
        print("Detector tests passed")
    }
}
