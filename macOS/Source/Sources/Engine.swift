// Swift port of Chunliang-Li/cheese-ocr: cheese-ocr-V1/recognize.py (Apache-2.0)
// and static_front.py (Copyright 2024 PaddlePaddle Authors, Apache-2.0).
// Mac changes: Core Graphics pixels, native CPU bridge, bounded batches, optional
// dark inversion, geometric line detection and fallback for atypical scans.
import CoreGraphics
import CryptoKit
import Foundation

struct OCRProblem: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

enum Method: String, CaseIterable {
    case auto = "整页识别"
    case layout = "完整排版"
    case two = "双栏文献"
    case book = "按行切分"
    case line = "单行音标"
    case extract = "提取 PDF 原文"
}

struct Recognition {
    var lines: [String]
    var boxes: [CGRect]
    var layout: LayoutPlan? = nil
    var text: String { lines.joined(separator: "\n") }
}

private final class Model {
    let handle: UnsafeMutableRawPointer
    init(_ url: URL) throws {
        var error = [CChar](repeating: 0, count: 2048)
        let threads = Int32(max(1, min(6, ProcessInfo.processInfo.activeProcessorCount / 2)))
        guard let ptr = cheese_open(url.path, threads, &error) else {
            throw OCRProblem("无法载入 \(url.lastPathComponent) 。\(String(cString: error))")
        }
        handle = ptr
    }
    deinit { cheese_close(handle) }
    func run(_ data: [Float], batch: Int, h: Int, w: Int, scores: Int = 0) throws -> ([Float], [Int64]) {
        guard batch > 0, data.count == batch * h * w * 3 else { throw OCRProblem("输入尺寸不匹配。") }
        var error = [CChar](repeating: 0, count: 2048)
        var floats = [Float](repeating: 0, count: scores)
        let n = scores == 0 ? batch * w / 8 : 0
        var ids = [Int64](repeating: 0, count: n)
        let result = floats.withUnsafeMutableBufferPointer { fp in
            ids.withUnsafeMutableBufferPointer { ip in
                cheese_infer(handle, data, Int32(batch), Int32(h), Int32(w),
                             scores > 0 ? fp.baseAddress : nil, n > 0 ? ip.baseAddress : nil,
                             Int32(max(n, scores)), &error)
            }
        }
        guard result == 1, floats.allSatisfy(\.isFinite) else {
            throw OCRProblem("模型推理失败。\(String(cString: error))")
        }
        return (floats, ids)
    }
}

private func colorTensor(_ image: CGImage, width: Int, height: Int, bgr: Bool) throws -> [Float] {
    guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                              space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue),
          let p = ctx.data?.assumingMemoryBound(to: UInt8.self) else { throw OCRProblem("无法准备彩色图像。") }
    ctx.interpolationQuality = .medium
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
    let size = width * height
    var tensor = [Float](repeating: 0, count: size * 3)
    for channel in 0..<3 {
        let mean: Float = [0.485, 0.456, 0.406][channel]
        let std: Float = [0.229, 0.224, 0.225][channel]
        let offset = bgr ? 2 - channel : channel
        for i in 0..<size {
            tensor[channel * size + i] = Float(p[4*i + offset]) * ((1 / 255) / std) - mean / std
        }
    }
    withExtendedLifetime(ctx) {}
    return tensor
}

private struct Gray {
    let w: Int
    let h: Int
    var pixels: [UInt8]
    init(image: CGImage, rotate: Bool) throws {
        w = image.width
        h = image.height
        let rect = CGRect(x: 0, y: 0, width: w, height: h)
        guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue),
              let p = ctx.data?.assumingMemoryBound(to: UInt8.self) else { throw OCRProblem("无法准备灰度图。") }
        ctx.draw(image, in: rect)
        let n = w*h
        var v = [UInt8](repeating: 0, count: n)
        var dark = 0
        for i in 0..<n {
            let r = Int(p[4*i]), g = Int(p[4*i+1]), b = Int(p[4*i+2])
            let y = UInt8((4899*r + 9617*g + 1868*b + 8192) >> 14)
            v[rotate ? n-1-i : i] = y
            if y < 110 { dark += 1 }
        }
        withExtendedLifetime(ctx) {}
        if dark * 2 > n { for i in v.indices { v[i] = 255 - v[i] } }
        pixels = v
    }
    // Match the original's Otsu-based white gutter rule. Keep adjacent combining marks.
    func pieces() -> [Range<Int>] {
        guard w >= 5*h else { return [0..<w] }
        var hist = [Int](repeating: 0, count: 256)
        for p in pixels { hist[Int(p)] += 1 }
        let sum = hist.indices.reduce(0.0) { $0 + Double($1 * hist[$1]) }
        var n = 0, partial = 0, level = 0, best: Double = -1
        for i in hist.indices {
            n += hist[i]
            partial += hist[i]*i
            let remaining = pixels.count - n
            if n == 0 || remaining == 0 { continue }
            let d = Double(partial) / Double(n) - (sum - Double(partial)) / Double(remaining)
            let score = d*d*Double(n)*Double(remaining)
            if score > best { best = score; level = i }
        }
        let threshold = UInt8(min(202, max(70, level + 15)))
        var last = -1, start = 0
        var spans = [Range<Int>]()
        let pad = max(2, Int((0.13*Double(h)).rounded()))
        for x in 0..<w {
            var y = 0
            while y < h && pixels[y*w+x] >= threshold { y += 1 }
            if y == h { continue }
            if last >= 0 && Double(x-last) > 1.35 * Double(h) {
                spans.append(start..<min(w,last+pad+1))
                start = max(0,x-pad)
            }
            last = x
        }
        spans.append(start..<w)
        return spans
    }
    func tensor(_ part: Range<Int>, width: Int) -> [Float] {
        let trueW = min(width, max(1, (48*part.count + h-1)/h))
        var mono = [Float](repeating: 0, count: 48*width)
        for y in 0..<48 {
            let fy = max(0, min(Float(h-1), (Float(y)+0.5)*Float(h)/48-0.5))
            let y0 = Int(fy), y1 = min(y0+1,h-1)
            let dy = fy - Float(y0)
            for x in 0..<trueW {
                let fx = min(Float(part.count-1), max(0, (Float(x)+0.5)*Float(part.count)/Float(trueW)-0.5))
                let x0 = part.lowerBound + Int(fx), x1 = min(x0+1,part.upperBound-1)
                let dx = fx - Float(Int(fx))
                let top = Float(pixels[y0*w+x0])*(1-dx) + Float(pixels[y0*w+x1])*dx
                let bottom = Float(pixels[y1*w+x0])*(1-dx) + Float(pixels[y1*w+x1])*dx
                mono[y*width+x] = (top*(1-dy)+bottom*dy).rounded()/127.5 - 1
            }
        }
        return mono + mono + mono
    }
}

final class Engine {
    private let alphabet: [String]
    private let reader: Model
    private var detector: Model?
    private var classifier: Model?
    private let folder: URL
    private lazy var fullLayout = FullLayout(folder:folder)
    static let hashes = [
        "dict.txt":"1aa1987a5b76e7813f0a05f6aa80d2d2187faa3f6673566f9ba90ead872afcbe",
        "cheese-ocr-V1.onnx":"d7521002ac900bf93748db9e54d48207fbad7dd817bb0e2ba52882eb0e1e5411",
        "det.onnx":"e6260ca39b7e0738c2f1a8701aff40da1ebedae7c978af7aeb75263652ef4ceb",
        "cls.onnx":"ee3f047f54fc43c8fe586996fb9d5cb84f9771101b7ba4eccbfa86304c03e720"
    ]
    init(folder: URL) throws {
        self.folder = folder
        for (name, expected) in Self.hashes {
            let data = try Data(contentsOf: folder.appendingPathComponent(name), options: .mappedIfSafe)
            let sha = SHA256.hash(data: data).map { String(format:"%02x", $0) }.joined()
            guard sha == expected else { throw OCRProblem("模型组件 \(name) 校验失败，请重新解压应用。") }
        }
        let dictionary = try Data(contentsOf: folder.appendingPathComponent("dict.txt"))
        var entries = dictionary.split(separator: 10).map { bytes in
            String(decoding: bytes.prefix(while: { $0 != 13 }), as: UTF8.self)
        }
        guard entries.count == 19648 else { throw OCRProblem("字表与模型不匹配。") }
        if entries[0].hasPrefix("\u{feff}") { entries[0].removeFirst() }
        alphabet = [""] + entries + [" "]
        reader = try Model(folder.appendingPathComponent("cheese-ocr-V1.onnx"))
    }
    private func regions(_ image: CGImage, _ method: Method) throws -> [Detector.Region] {
        let w = image.width, h = image.height
        if method == .line { return [Detector.Region(rect: CGRect(x: 0,y: 0,width: w,height: h))] }
        let columns = method == .two ? 2 : method == .book ? 1 : 0
        if method != .book {
            if detector == nil { detector = try Model(folder.appendingPathComponent("det.onnx")) }
            let ratio = min(1, 1440.0 / Double(max(w, h)))
            func dim(_ s: Int) -> Int { max(32, Int((floor(Double(s)*ratio) / 32).rounded(.toNearestOrEven))*32) }
            let dw = dim(w), dh = dim(h)
            let input = try colorTensor(image, width: dw, height: dh, bgr: true)
            let prob = try detector!.run(input, batch: 1, h: dh, w: dw, scores: dw*dh).0
            let regions = Detector.regions(prob: prob, width: dw, height: dh,
                                           original: CGSize(width: w,height: h), columns: columns)
            if !regions.isEmpty { return regions }
        }
        return LineFinder.boxes(in: image, columns: columns).map { Detector.Region(rect: $0) }
    }
    private func angles(_ images: [CGImage]) throws -> [Bool] {
        if classifier == nil { classifier = try Model(folder.appendingPathComponent("cls.onnx")) }
        var input = [Float]()
        for image in images {
            input += try colorTensor(image, width: 160, height: 80, bgr: false)
        }
        let scores = try classifier!.run(input, batch: images.count, h: 80, w: 160, scores: images.count*2).0
        return images.indices.map { scores[$0*2+1] >= scores[$0*2] }
    }
    private func decode(_ ids: ArraySlice<Int64>) throws -> String {
        var value = ""
        var last: Int64 = -1
        for token in ids {
            guard token >= 0, token < alphabet.count else { throw OCRProblem("模型返回了无效字符编号。") }
            if token != 0 && token != last { value += alphabet[Int(token)] }
            last = token
        }
        return value
    }
    private func read(_ images: [CGImage], orient: Bool) throws -> [String] {
        let rotations = orient ? try angles(images) : Array(repeating: false, count: images.count)
        let gray = try images.enumerated().map { try Gray(image: $0.element, rotate: rotations[$0.offset]) }
        var output = [[String]](repeating: [], count: images.count)
        var groups: [Int:[(Int,Int,Range<Int>)]] = [:]
        for (index, im) in gray.enumerated() {
            for (piece, span) in im.pieces().enumerated() {
                let target = min(1920, 320 * max(1,(48*span.count + 320*im.h - 1) / (320*im.h)))
                groups[target, default: []].append((index, piece, span))
                output[index].append("")
            }
        }
        for width in groups.keys.sorted() {
            let group = groups[width]!
            let limit = max(1, 7680 / width)
            for start in stride(from: 0, to: group.count, by: limit) {
                try Task.checkCancellation()
                let batch = group[start..<min(group.count, start+limit)]
                var data = [Float]()
                data.reserveCapacity(batch.count * 3 * 48 * width)
                for (i,_,span) in batch { data += gray[i].tensor(span, width: width) }
                let ids = try reader.run(data, batch: batch.count, h: 48, w: width).1
                for (k, unit) in batch.enumerated() {
                    output[unit.0][unit.1] = try decode(ids[(k*width/8)..<((k+1)*width/8)])
                }
            }
        }
        return output.map { $0.joined(separator: " ") }
    }
    func recognize(_ image: CGImage, method: Method, orient: Bool = true,
                   keepMargins: Bool = false, useVision: Bool = false, progress: (Int,Int) -> Void = {_,_ in}) throws -> Recognition {
        if method == .layout {
            let raw = try recognize(image, method: .auto, orient: orient) { n, total in
                progress(65*n/max(1, total), 100)
            }
            progress(65, 100)
            let result = try LayoutEngine.process(image, raw: raw, keepMargins: keepMargins, useVision: useVision,
                                                  provider: { try self.fullLayout.analyse(image, proposals:$0) },
                                                  progress: { n, total in progress(85 + 15*n/max(1, total), 100) }) { images in
                try self.read(images, orient: false)
            }
            progress(100, 100)
            return result
        }
        let list = try regions(image, method)
        var result = Recognition(lines: [], boxes: [])
        progress(0, list.count)
        var next = 0
        while next < list.count {
            try Task.checkCancellation()
            try autoreleasepool {
                var images = [CGImage](), boxes = [CGRect]()
                var pixels = 0
                while next < list.count && images.count < 8 && pixels < 2_000_000 {
                    let region = list[next]
                    next += 1
                    guard let crop = region.crop(from: image), min(crop.width, crop.height) >= 2 else { continue }
                    images.append(crop)
                    boxes.append(region.bounds)
                    pixels += crop.width * crop.height
                }
                guard !images.isEmpty else { return }
                let lines = try read(images, orient: orient && method != .line)
                for (line, box) in zip(lines, boxes) where !line.trimmingCharacters(in: .whitespaces).isEmpty {
                    result.lines.append(line)
                    result.boxes.append(box)
                }
            }
            progress(next, list.count)
        }
        return result
    }
}
