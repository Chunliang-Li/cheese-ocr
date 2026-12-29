// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
// macOS implementation of the three PaddlePaddle DETR detectors, using the
// inference.yml / inference.json supplied with the original models. See:
// Chunliang-Li/cheese-ocr: app/ppsv3-tables/offline.py (layout overrides)
// PaddlePaddle/PaddleX release/3.8: paddlex/inference/models/object_detection/
// {predictor,processors}.py and pipelines/table_recognition/pipeline_v2.py.
// The PaddleX implementation and model configurations are Apache-2.0.
// This port uses Swift pixel resampling and an injected tensor runner.
import Foundation
import CoreGraphics

enum LayoutDetr {
    enum Model: String {
        case layout = "PP-DocLayout-L"
        case wired = "RT-DETR-L_wired_table_cell_det"
        case wireless = "RT-DETR-L_wireless_table_cell_det"

        var labels: [String] {
            if self != .layout { return ["cell"] }
            // PP-DocLayout-L has 23 classes. The plus-L dictionary is different.
            return ["paragraph_title", "image", "text", "number", "abstract",
                    "content", "figure_title", "formula", "table", "table_title",
                    "reference", "doc_title", "footnote", "header", "algorithm",
                    "footer", "seal", "chart_title", "chart", "formula_number",
                    "header_image", "footer_image", "aside_text"]
        }
    }

    struct Detection {
        let box: CGRect     // Top-left pixel coordinates in the supplied image.
        let label: String
        let score: Float
        let classID: Int
    }

    private struct Failure: LocalizedError {
        let errorDescription: String?
        init(_ message: String) { errorDescription = message }
    }

    static func detect(_ image: CGImage, model: Model, threshold: Float? = nil,
                       infer: ([String: FullTensor]) throws -> [FullTensor]) throws -> [Detection] {
        try Task.checkCancellation()
        let outputs = try infer(inputs(image))
        try Task.checkCancellation()
        return try decode(outputs, width: image.width, height: image.height,
                          model: model, threshold: threshold)
    }

    private static let edge = 640

    // The model specifies OpenCV INTER_CUBIC (A = -0.75), not aspect-fit or
    // letterboxing. Use half-pixel sampling and replicate the border pixels.
    private struct Tap {
        let index: SIMD4<Int>
        let weight: SIMD4<Int>
        init(_ dst: Int, size: Int, stride: Int) {
            let x = Float((Double(dst) + 0.5) * Double(size) / Double(edge) - 0.5)
            let base = Int(floor(x))
            let t = x - Float(base)
            let u = 1 - t
            let a: Float = -0.75
            let w0 = a * t * u * u
            let w1 = ((a + 2) * t - (a + 3)) * t * t + 1
            let w2 = ((a + 2) * u - (a + 3)) * u * u + 1
            let w3 = 1 - w0 - w1 - w2
            func location(_ pos: Int) -> Int { min(size - 1, max(0, pos)) * stride }
            func fixed(_ v: Float) -> Int { Int((2048 * v).rounded(.toNearestOrEven)) }
            index = SIMD4(location(base-1), location(base), location(base+1), location(base+2))
            weight = SIMD4(fixed(w0), fixed(w1), fixed(w2), fixed(w3))
        }
    }

    static func inputs(_ image: CGImage) throws -> [String: FullTensor] {
        let w = image.width, h = image.height
        guard w > 0, h > 0, w <= Int.max / 4 / h,
              let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                                  bytesPerRow: 4*w, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue |
                                              CGBitmapInfo.byteOrder32Big.rawValue),
              let pixels = ctx.data?.assumingMemoryBound(to: UInt8.self) else {
            throw Failure("无法准备版面检测的 RGB 图像。")
        }
        let area = CGRect(x: 0, y: 0, width: w, height: h)
        ctx.setFillColor(gray: 1, alpha: 1)
        ctx.fill(area)
        ctx.draw(image, in: area)
        let columns = (0..<edge).map { Tap($0, size: w, stride: 4) }
        let plane = edge*edge
        var data = [Float](repeating: 0, count: plane*3)
        // Resize as 8-bit RGB before scaling to [0, 1]. Quantization uses
        // eleven fractional bits on each axis and a single final rounding.
        @inline(__always) func channel(_ sum: Int) -> Float {
            Float(min(255, max(0, (sum + (1 << 21)) >> 22))) * (1 / Float(255))
        }
        try withExtendedLifetime(ctx) {
            for y in 0..<edge {
                if y % 32 == 0 { try Task.checkCancellation() }
                let v = Tap(y, size: h, stride: w*4)
                for x in 0..<edge {
                    let u = columns[x]
                    var r = 0, g = 0, b = 0
                    for j in 0..<4 {
                        let row = pixels.advanced(by: v.index[j])
                        for i in 0..<4 {
                            let p = row.advanced(by: u.index[i])
                            let c = u.weight[i] * v.weight[j]
                            r += Int(p[0]) * c
                            g += Int(p[1]) * c
                            b += Int(p[2]) * c
                        }
                    }
                    let k = y*edge+x
                    data[k] = channel(r)
                    data[plane+k] = channel(g)
                    data[2*plane+k] = channel(b)
                }
            }
        }
        let side = Float(edge)
        return [
            "image": FullTensor(shape: [1,3,edge,edge], data: data),
            "im_shape": FullTensor(shape: [1,2], data: [side,side]),
            "scale_factor": FullTensor(shape: [1,2], data: [side / Float(h), side / Float(w)])
        ]
    }

    // Paddle's exported graph has already converted xyxy to ORIGINAL pixels
    // using im_shape / scale_factor. Do not divide the values by 640 again.
    // Accept the original [N,6] plus integer count (converted to Float), or
    // its batch-one equivalent. Some converters omit the constant count.
    static func decode(_ outputs: [FullTensor], width: Int, height: Int,
                       model: Model, threshold: Float? = nil) throws -> [Detection] {
        let limit: Float = threshold ?? (model == .layout ? 0.5 : 0.3)
        guard width > 0, height > 0, (0...1).contains(limit) else {
            throw Failure("版面检测的图像尺寸或置信度阈值无效。")
        }
        guard (1...2).contains(outputs.count),
              let index = outputs.firstIndex(where: { t in
                  let s = t.shape
                  return (s.count == 2 || (s.count == 3 && s[0] == 1)) && s.last == 6
              }) else { throw Failure("\(model.rawValue) 未返回 [N, 6] 检测框。") }
        let tensor = outputs[index], data = tensor.data
        var count = tensor.shape[tensor.shape.count-2]
        guard count == data.count/6, data.count%6 == 0 else {
            throw Failure("\(model.rawValue) 检测框尺寸与数据长度不吻合。")
        }
        if outputs.count == 2 {
            let n = outputs[1-index]
            guard n.shape.allSatisfy({ $0 == 1 }), n.data.count == 1,
                  let valid = Int(exactly: n.data[0]), (0...count).contains(valid) else {
                throw Failure("\(model.rawValue) 的有效框数量无效。")
            }
            count = valid
        }

        let labels = model.labels
        let image = CGRect(x: 0, y: 0, width: width, height: height)
        var candidates = [Detection]()
        for k in 0..<count {
            let p = k*6
            let score = data[p+1]
            guard score > limit, score <= 1, let cls = Int(exactly: data[p]),
                  labels.indices.contains(cls), data[(p+2)...(p+5)].allSatisfy(\.isFinite),
                  data[p+4] > data[p+2], data[p+5] > data[p+3] else { continue }
            let x = CGFloat(data[p+2]), y = CGFloat(data[p+3])
            let raw = CGRect(x: x, y: y, width: CGFloat(data[p+4])-x, height: CGFloat(data[p+5])-y)
            let box = model == .layout ? raw : raw.intersection(image)
            guard !box.isEmpty else { continue }
            candidates.append(Detection(box: box, label: labels[cls], score: score, classID: cls))
        }
        var kept = [Detection]()
        for candidate in candidates.sorted(by: { $0.score > $1.score }) {
            if !kept.contains(where: { overlaps($0, candidate, layout: model == .layout) }) {
                kept.append(candidate)
            }
        }
        if model != .layout { return kept }
        let clipped = kept.compactMap { item -> Detection? in
            let rect = item.box.intersection(image)
            guard !rect.isEmpty else { return nil }
            return Detection(box: rect, label: item.label, score: item.score, classID: item.classID)
        }
        // Suppress a false full-page image detection only if the page has
        // other surviving regions. A genuinely photographic page is valid.
        let maxImageArea = image.width * image.height * (width > height ? 0.82 : 0.93)
        let filtered = clipped.filter { $0.label != "image" || $0.box.width * $0.box.height <= maxImageArea }
        return filtered.isEmpty ? clipped : filtered
    }

    private static func overlaps(_ a: Detection, _ b: Detection, layout: Bool) -> Bool {
        // PaddleX layout NMS includes both endpoints. The table pipeline uses
        // continuous box areas and a strict > 0.3 IoU test instead.
        let extra: CGFloat = layout ? 1 : 0
        let x = max(0, min(a.box.maxX,b.box.maxX) - max(a.box.minX,b.box.minX) + extra)
        let y = max(0, min(a.box.maxY,b.box.maxY) - max(a.box.minY,b.box.minY) + extra)
        func area(_ r: CGRect) -> CGFloat { (r.width+extra)*(r.height+extra) }
        let intersection = x*y
        let iou = intersection / (area(a.box) + area(b.box) - intersection)
        if layout { return iou >= (a.classID == b.classID ? 0.6 : 0.98) }
        return iou > 0.3
    }
}
