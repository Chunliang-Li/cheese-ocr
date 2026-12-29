// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2024-2025 PaddlePaddle Authors. All Rights Reserved.
// Adapted from PaddlePaddle/PaddleX, paddlex/inference/models/:
// image_classification/{predictor,processors}.py, common/vision/processors.py,
// table_structure_recognition/{predictor,processors}.py (Apache License 2.0).
// https://www.apache.org/licenses/LICENSE-2.0
// Mac changes: native Swift raster sampling, injected inference, strict parsing
// of the emitted HTML vocabulary into a bounded, non-overlapping logical grid.
import CoreGraphics
import Foundation

enum LayoutSlanet {
    typealias Run = ([String: FullTensor]) throws -> [FullTensor]

    struct Cell {
        let row: Int, col: Int, rs: Int, cs: Int
        // Pixel coordinates in the original table crop. RT-DETR can supply
        // geometry if the structure model does not return a usable polygon.
        let box: CGRect?
    }

    struct Grid {
        let rows: Int, cols: Int
        let cells: [Cell]
        let score: Float
        var wired: Bool = false
    }

    enum Failure: LocalizedError {
        case image, classifier, tensor, grammar, spans
        var errorDescription: String? {
            switch self {
            case .image: return "无法读取表格裁图。"
            case .classifier: return "表格分类模型未返回有线和无线两类概率。"
            case .tensor: return "SLANeXt 表格模型输出的形状或数值无效。"
            case .grammar: return "SLANeXt 未返回完整的表格结构。"
            case .spans: return "检测到表格单元格重叠、缺失或跨度越界。"
            }
        }
    }

    static func classify(_ image: CGImage, run: Run) throws -> (wired: Bool, score: Float) {
        try Task.checkCancellation()
        let result = try run(["x": input(image, classification: true)])
        try Task.checkCancellation()
        guard result.count == 1, result[0].shape == [1, 2] || result[0].shape == [2],
              result[0].data.count == 2 else { throw Failure.classifier }
        let p = result[0].data
        guard p.allSatisfy({ $0.isFinite && $0 >= 0 && $0 <= 1.0001 }),
              abs(p[0] + p[1] - 1) < 0.01 else { throw Failure.classifier }
        // PP-LCNet_x1_0_table_cls: [wired_table, wireless_table]. Topk
        // reverses the ascending order and chooses index 1 for equal scores.
        return (p[0] > p[1], max(p[0], p[1]))
    }

    static func structure(_ image: CGImage, wired: Bool, run: Run) throws -> Grid {
        // Both variants have identical pre-/postprocessing. The caller selects
        // the corresponding weights in run based on the classifier result.
        try Task.checkCancellation()
        let result = try run(["x": input(image, classification: false)])
        try Task.checkCancellation()
        return try decode(result, width: image.width, height: image.height, wired: wired)
    }

    private struct Sample {
        let a: Int, b: Int, fraction: Int

        // OpenCV's INTER_LINEAR uses half-pixel sampling and 11-bit weights.
        init(_ i: Int, from: Int, to: Int) {
            let point = Float((Double(i) + 0.5) * Double(from) / Double(to) - 0.5)
            let base = Int(floor(point))
            a = max(0, min(from - 1, base))
            b = max(0, min(from - 1, base + 1))
            fraction = Int(((point - Float(base)) * 2048).rounded(.toNearestOrEven))
        }
    }

    private static let normalization: [[Float]] = {
        let means = [0.485, 0.456, 0.406], deviations = [0.229, 0.224, 0.225]
        return (0..<3).map { channel in
            let alpha = Float((1.0 / 255.0) / deviations[channel])
            let beta = Float(-means[channel] / deviations[channel])
            return (0..<256).map { Float($0) * alpha + beta }
        }
    }()

    private static func input(_ image: CGImage, classification: Bool) throws -> FullTensor {
        let w = image.width, h = image.height
        guard w > 0, h > 0, w <= 32768, h <= 32768, w * h <= 32_000_000,
              let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                  bytesPerRow: 4*w, space: space,
                  bitmapInfo: CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedLast.rawValue),
              let bytes = context.data?.assumingMemoryBound(to: UInt8.self) else { throw Failure.image }
        defer { withExtendedLifetime(context) {} }
        let bounds = CGRect(x: 0, y: 0, width: w, height: h)
        context.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
        context.fill(bounds)
        context.interpolationQuality = .none
        context.draw(image, in: bounds)

        // Classification: RGB, short edge 256, central 224 square. Structure:
        // BGR, long edge 512, bottom/right zero padding AFTER normalization.
        let side = classification ? 224 : 512
        let ratio = classification ? 256.0 / Double(min(w, h)) : 512.0 / Double(max(w, h))
        let rw = max(1, Int((Double(w) * ratio).rounded(.toNearestOrEven)))
        let rh = max(1, Int((Double(h) * ratio).rounded(.toNearestOrEven)))
        let x0 = classification ? (rw - side) / 2 : 0
        let y0 = classification ? (rh - side) / 2 : 0
        let xs = (0..<min(side, rw)).map { Sample(x0+$0, from: w, to: rw) }
        let ys = (0..<min(side, rh)).map { Sample(y0+$0, from: h, to: rh) }
        let plane = side*side
        var data = [Float](repeating: 0, count: 3*plane)
        for c in 0..<3 {
            let component = classification ? c : 2-c
            let norm = normalization[c]
            for (y, v) in ys.enumerated() {
                let top = bytes.advanced(by: v.a*w*4 + component)
                let bottom = bytes.advanced(by: v.b*w*4 + component)
                let offset = c*plane + y*side
                for (x, u) in xs.enumerated() {
                    let a = Int(top[u.a*4]) * (2048-u.fraction) + Int(top[u.b*4]) * u.fraction
                    let b = Int(bottom[u.a*4]) * (2048-u.fraction) + Int(bottom[u.b*4]) * u.fraction
                    let mix = a * (2048-v.fraction) + b * v.fraction
                    data[offset+x] = norm[(mix + (1 << 21)) >> 22]
                }
            }
        }
        return FullTensor(shape: [1, 3, side, side], data: data)
    }

    // Identical in the two official inference.yml files. TableLabelDecode
    // removes <td>, appends the combined <td></td>, then wraps in sos/eos.
    // The numerical layout is tested against the actual model dictionaries.
    static let vocabulary: [String] = {
        var terms = ["sos", "<thead>", "</thead>", "<tbody>", "</tbody>",
                     "<tr>", "</tr>", "<td", ">", "</td>"]
        terms += (2...20).map { " colspan=\"\($0)\"" }
        terms += (2...20).map { " rowspan=\"\($0)\"" }
        terms += ["<td></td>", "eos"]
        return terms
    }()

    private struct Token {
        let id: Int
        let box: CGRect?
    }

    static func decode(_ outputs: [FullTensor], width: Int, height: Int, wired: Bool) throws -> Grid {
        let classes = vocabulary.count
        guard width > 0, height > 0, (1...2).contains(outputs.count),
              let scores = outputs.first(where: { $0.shape.last == classes }),
              scores.shape.count == 3, scores.shape[0] == 1,
              (1...501).contains(scores.shape[1]), scores.data.count == scores.shape[1]*classes
        else { throw Failure.tensor }
        let steps = scores.shape[1]
        let vertices = outputs.first(where: { $0.shape.last == 8 })
        if outputs.count == 2 {
            guard let vertices, vertices.shape == [1, steps, 8], vertices.data.count == steps*8
            else { throw Failure.tensor }
        }

        // Quadrilateral predictions are relative to the padded square, not
        // independently normalized to the crop's width and height.
        func cellBox(_ step: Int) -> CGRect? {
            guard let xy = vertices?.data else { return nil }
            let side = CGFloat(max(width, height))
            var minX = CGFloat(width), minY = CGFloat(height), maxX: CGFloat = 0, maxY: CGFloat = 0
            for k in stride(from: step*8, to: (step+1)*8, by: 2) {
                guard xy[k].isFinite, xy[k+1].isFinite else { return nil }
                let x = min(CGFloat(width), max(0, CGFloat(xy[k])*side))
                let y = min(CGFloat(height), max(0, CGFloat(xy[k+1])*side))
                minX = min(minX, x); minY = min(minY, y)
                maxX = max(maxX, x); maxY = max(maxY, y)
            }
            guard maxX-minX >= 1, maxY-minY >= 1 else { return nil }
            return CGRect(x: minX, y: minY, width: maxX-minX, height: maxY-minY)
        }

        var tokens: [Token] = []
        var sum: Double = 0
        for step in 0..<steps {
            var best = -Float.infinity, id = 0
            for k in 0..<classes {
                let p = scores.data[step*classes + k]
                guard p.isFinite, p >= 0, p <= 1.0001 else { throw Failure.tensor }
                if p > best { best = p; id = k }
            }
            if id == 49 && step > 0 { break }
            if id == 0 || id == 49 { continue }
            // Each step is an autoregressive HTML token, not a CTC label.
            // Consecutive equal tokens frequently represent neighboring cells.
            tokens.append(Token(id: id, box: id == 7 || id == 48 ? cellBox(step) : nil))
            sum += Double(best)
        }
        guard !tokens.isEmpty else { throw Failure.grammar }
        return try parse(tokens, score: Float(sum / Double(tokens.count)), wired: wired)
    }

    private static func parse(_ tokens: [Token], score: Float, wired: Bool) throws -> Grid {
        // Keep outstanding rowspans occupied as successive <tr> tokens arrive.
        // Limits agree with the native layout bridge.
        let maxRows = 512, maxCols = 128
        var occupiedUntil = [Int](repeating: 0, count: maxCols)
        var rows = 0, cols = 0, cells: [Cell] = []
        var i = 0
        while i < tokens.count {
            if (1...4).contains(tokens[i].id) { i += 1; continue } // section tags
            guard tokens[i].id == 5, rows < maxRows else { throw Failure.grammar }
            i += 1
            var col = 0
            while i < tokens.count && tokens[i].id != 6 {
                let start = tokens[i]
                i += 1
                var rs = 1, cs = 1
                if start.id == 7 {
                    while i < tokens.count && (10...47).contains(tokens[i].id) {
                        let attr = tokens[i].id
                        if attr < 29 {
                            guard cs == 1 else { throw Failure.grammar }
                            cs = attr - 8
                        } else {
                            guard rs == 1 else { throw Failure.grammar }
                            rs = attr - 27
                        }
                        i += 1
                    }
                    guard i+1 < tokens.count, tokens[i].id == 8, tokens[i+1].id == 9
                    else { throw Failure.grammar }
                    i += 2
                } else if start.id != 48 {
                    throw Failure.grammar
                }
                while col < maxCols && occupiedUntil[col] > rows { col += 1 }
                guard col+cs <= maxCols, rows+rs <= maxRows,
                      occupiedUntil[col..<(col+cs)].allSatisfy({ $0 <= rows })
                else { throw Failure.spans }
                for x in col..<(col+cs) { occupiedUntil[x] = rows+rs }
                cells.append(Cell(row: rows, col: col, rs: rs, cs: cs, box: start.box))
                col += cs
            }
            guard i < tokens.count, tokens[i].id == 6 else { throw Failure.grammar }
            i += 1
            if rows == 0 { cols = col }
            guard cols > 0, col <= cols, occupiedUntil.prefix(cols).allSatisfy({ $0 > rows })
            else { throw Failure.spans }
            rows += 1
        }
        guard rows > 0, rows*cols <= 8192, occupiedUntil.allSatisfy({ $0 <= rows })
        else { throw Failure.spans }
        return Grid(rows: rows, cols: cols, cells: cells, score: score, wired: wired)
    }
}
