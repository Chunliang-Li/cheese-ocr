// Copyright (c) 2024 PaddlePaddle Authors. All Rights Reserved.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//    http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//
// Adapted from Chunliang-Li/cheese-ocr, app/ppsv3-tables/static_front.py,
// based on PaddleX 3.8.0 text detection, sorting and cropping.
// Mac modifications: Swift connected components and minimum-area rectangles
// replace OpenCV and Pyclipper. Use analytical expansion, CoreGraphics deskew
// and optional two-column reading order. Results can differ at pixel boundaries.
import CoreGraphics
import Foundation

enum Detector {
    struct Region {
        /// Pixel coordinates relative to the upper-left corner of the input.
        let bounds: CGRect
        fileprivate let anchor: CGPoint
        private let center: CGPoint
        private let size: CGSize
        private let angle: CGFloat

        /// For the projection fallback, use the same cropping interface.
        init(rect: CGRect) {
            self.init(bounds: rect, anchor: rect.origin, center: CGPoint(x: rect.midX, y: rect.midY),
                      size: rect.size, angle: 0)
        }

        fileprivate init(bounds: CGRect, anchor: CGPoint, center: CGPoint, size: CGSize, angle: CGFloat) {
            self.bounds = bounds
            self.anchor = anchor
            self.center = center
            self.size = size
            self.angle = angle
        }

        /// Crop the local subimage first so deskewing a short line does not
        /// rasterize the full page. Tall strips are turned 90° counterclockwise.
        func crop(from image: CGImage) -> CGImage? {
            let page = CGRect(x: 0, y: 0, width: image.width, height: image.height)
            let roi = bounds.integral.intersection(page)
            guard !roi.isEmpty, let piece = image.cropping(to: roi),
                  size.width >= 1, size.height >= 1 else { return nil }
            let vertical = size.height >= 1.5 * size.width
            if abs(angle) < 0.00001 && !vertical { return piece }
            let w = Int((vertical ? size.height : size.width).rounded())
            let h = Int((vertical ? size.width : size.height).rounded())
            guard w > 0, h > 0, w <= 32768, h <= 32768, w * h <= 64_000_000,
                  let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                                      bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            else { return nil }
            ctx.setFillColor(gray: 1, alpha: 1)
            ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
            ctx.interpolationQuality = .high
            ctx.translateBy(x: CGFloat(w) / 2, y: CGFloat(h) / 2)
            ctx.rotate(by: angle + (vertical ? .pi / 2 : 0))
            ctx.draw(piece, in: CGRect(x: roi.minX - center.x, y: center.y - roi.maxY,
                                       width: roi.width, height: roi.height))
            return ctx.makeImage()
        }
    }

    static func boxes(prob: [Float], width: Int, height: Int, original: CGSize, columns: Int) -> [CGRect] {
        regions(prob: prob, width: width, height: height, original: original, columns: columns).map { $0.bounds }
    }

    /// Input is the single H×W probability plane of PP-OCRv6_small_det.
    /// columns: 1 = upstream order, 2 = two columns, 0 = conservative auto.
    static func regions(prob: [Float], width: Int, height: Int, original: CGSize, columns: Int) -> [Region] {
        guard width > 0, height > 0, width <= 32768, height <= 32768,
              prob.count == width * height, original.width >= 1, original.height >= 1,
              original.width.isFinite, original.height.isFinite else { return [] }
        let sx = original.width / CGFloat(width), sy = original.height / CGFloat(height)
        var mask = [UInt8](repeating: 0, count: prob.count)
        for i in prob.indices {
            guard prob[i].isFinite else { return [] }
            if prob[i] > 0.2 { mask[i] = 1 }
        }
        var queue = [Int]()
        var minX = [Int](repeating: width, count: height)
        var maxX = [Int](repeating: -1, count: height)
        var found = [Region]()
        var candidates = 0
        for start in mask.indices where mask[start] != 0 {
            // Only the left and right endpoints of a component on each
            // scanline can be vertices of its convex hull.
            queue.removeAll(keepingCapacity: true)
            queue.append(start)
            mask[start] = 0
            var head = 0
            let firstY = start / width
            var lastY = firstY
            while head < queue.count {
                let i = queue[head]
                head += 1
                let x = i % width, y = i / width
                minX[y] = min(minX[y], x)
                maxX[y] = max(maxX[y], x)
                lastY = max(lastY, y)
                let x0 = max(0, x - 1), x1 = min(width - 1, x + 1)
                for row in max(0, y - 1)...min(height - 1, y + 1) {
                    let base = row * width
                    for j in (base + x0)...(base + x1) where mask[j] != 0 {
                        mask[j] = 0
                        queue.append(j)
                    }
                }
            }
            var endpoints = [CGPoint]()
            for row in firstY...lastY {
                endpoints.append(CGPoint(x: minX[row], y: row))
                if minX[row] != maxX[row] { endpoints.append(CGPoint(x: maxX[row], y: row)) }
                minX[row] = width
                maxX[row] = -1
            }
            guard lastY - firstY >= 3 else { continue }
            candidates += 1
            if candidates > 3000 { break }
            guard let box = fit(endpoints), min(box.w, box.h) >= 3 - 1e-6,
                  score(box, prob, width, height) >= 0.45 else { continue }
            // The bounding rectangle of a rounded offset rectangle extends
            // by the offset distance on each of its four sides.
            let padding = 1.4 * box.w * box.h / (2 * (box.w + box.h))
            guard min(box.w, box.h) + 2 * padding >= 5 else { continue }
            let points = box.corners(pad: padding).map { p in
                CGPoint(x: min(original.width, max(0, (p.x * sx).rounded(.toNearestOrEven))),
                        y: min(original.height, max(0, (p.y * sy).rounded(.toNearestOrEven))))
            }
            guard let fitted = fit(points), fitted.w >= 1, fitted.h >= 1 else { continue }
            let frame = boundingRect(fitted.corners()).integral.intersection(CGRect(origin: .zero, size: original))
            guard !frame.isEmpty else { continue }
            let crop = Region(bounds: frame, anchor: points[0], center: fitted.center,
                              size: CGSize(width: fitted.w, height: fitted.h),
                              angle: atan2(fitted.u.y, fitted.u.x))
            found.append(crop)
        }
        return ordered(found, columns: columns, width: original.width)
    }

    private struct Box {
        let center: CGPoint
        let u: CGPoint   // Unit vector along the predominantly horizontal side.
        let w: CGFloat
        let h: CGFloat

        func corners(pad: CGFloat = 0) -> [CGPoint] {
            let a = w / 2 + pad, b = h / 2 + pad
            func point(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
                CGPoint(x: center.x + x * u.x - y * u.y, y: center.y + x * u.y + y * u.x)
            }
            return [point(-a,-b), point(a,-b), point(a,b), point(-a,b)]
        }
    }

    private static func boundingRect(_ points: [CGPoint]) -> CGRect {
        var x0 = points[0].x, x1 = x0, y0 = points[0].y, y1 = y0
        for p in points.dropFirst() {
            x0 = min(x0, p.x); x1 = max(x1, p.x)
            y0 = min(y0, p.y); y1 = max(y1, p.y)
        }
        return CGRect(x: x0, y: y0, width: x1 - x0, height: y1 - y0)
    }

    /// Convex hull by monotone chains. The tightest enclosing rectangle
    /// has an edge collinear with at least one edge of this hull.
    private static func fit(_ points: [CGPoint]) -> Box? {
        let sorted = points.sorted { $0.x == $1.x ? $0.y < $1.y : $0.x < $1.x }
        func chain(_ input: [CGPoint]) -> [CGPoint] {
            var result = [CGPoint]()
            for c in input {
                while result.count >= 2 {
                    let a = result[result.count - 2], b = result[result.count - 1]
                    if (b.x - a.x) * (c.y - a.y) > (b.y - a.y) * (c.x - a.x) { break }
                    result.removeLast()
                }
                result.append(c)
            }
            if !result.isEmpty { result.removeLast() }
            return result
        }
        let hull = chain(sorted) + chain(sorted.reversed())
        guard hull.count >= 3 else { return nil }
        var best: Box?
        var area = CGFloat.infinity
        for i in hull.indices {
            let p = hull[i], q = hull[(i + 1) % hull.count]
            var dx = q.x - p.x, dy = q.y - p.y
            if abs(dy) > abs(dx) { (dx, dy) = (dy, -dx) }
            let length = hypot(dx, dy)
            guard length > 0 else { continue }
            let factor = (dx < 0 ? -1 : 1) / length
            let ux = dx * factor, uy = dy * factor
            var l = CGFloat.infinity, r = -l, t = l, b = -l
            for v in hull {
                let x = v.x * ux + v.y * uy, y = v.y * ux - v.x * uy
                l = min(l, x); r = max(r, x)
                t = min(t, y); b = max(b, y)
            }
            let a = (r - l) * (b - t)
            if a < area {
                area = a
                let x = (l + r) / 2, y = (t + b) / 2
                let center = CGPoint(x: x * ux - y * uy, y: x * uy + y * ux)
                best = Box(center: center, u: CGPoint(x: ux, y: uy), w: r - l, h: b - t)
            }
        }
        return best
    }

    /// Mean probability over all pixel centers in the quadrilateral,
    /// including gaps and low-scoring pixels inside the component.
    private static func score(_ box: Box, _ prob: [Float], _ width: Int, _ height: Int) -> Double {
        let rect = boundingRect(box.corners())
        let x0 = max(0, Int(floor(rect.minX))), x1 = min(width - 1, Int(ceil(rect.maxX)))
        let y0 = max(0, Int(floor(rect.minY))), y1 = min(height - 1, Int(ceil(rect.maxY)))
        var sum = 0.0
        var count = 0
        let u = box.u
        for row in y0...y1 {
            let dy = CGFloat(row) - box.center.y
            for col in x0...x1 {
                let dx = CGFloat(col) - box.center.x
                if abs(dx * u.x + dy * u.y) <= box.w / 2 + 1e-6 &&
                    abs(dy * u.x - dx * u.y) <= box.h / 2 + 1e-6 {
                    sum += Double(prob[row * width + col])
                    count += 1
                }
            }
        }
        return count > 0 ? sum / Double(count) : 0
    }

    private static func ordered(_ regions: [Region], columns: Int, width: CGFloat) -> [Region] {
        var items = regions.sorted {
            $0.anchor.y == $1.anchor.y ? $0.anchor.x < $1.anchor.x : $0.anchor.y < $1.anchor.y
        }
        for i in items.indices {
            var j = i
            while j > 0 {
                let a = items[j - 1].anchor, b = items[j].anchor
                if abs(a.y - b.y) >= 10 || b.x >= a.x { break }
                items.swapAt(j - 1, j)
                j -= 1
            }
        }
        guard columns != 1, items.count >= (columns == 2 ? 2 : 6) else { return items }
        // Choose the central gutter crossing the fewest line boxes, allowing
        // for full-width chapter titles, page headings and footers.
        let margin = width / 200
        var split = width / 2, best = Int.max
        for i in 38...62 {
            let x = width * CGFloat(i) / 100
            let crossings = items.filter { $0.bounds.minX + margin < x && $0.bounds.maxX - margin > x }
            let cost = crossings.count * 100 + abs(i - 50)
            if cost < best { split = x; best = cost }
        }
        func spanning(_ r: Region) -> Bool {
            r.bounds.minX + margin < split && r.bounds.maxX - margin > split
        }
        if columns != 2 {
            let body = items.filter { !spanning($0) && $0.bounds.width > width * 0.18 }
            let left = body.filter { $0.bounds.midX < split }
            let right = body.filter { $0.bounds.midX >= split }
            guard left.count >= 3, right.count >= 3, best / 100 <= items.count / 4,
                  let l0 = left.first, let l1 = left.last, let r0 = right.first, let r1 = right.last,
                  max(l0.bounds.midY, r0.bounds.midY) < min(l1.bounds.midY, r1.bounds.midY)
            else { return items }
        }
        var result = [Region](), left = [Region](), right = [Region]()
        func flush() {
            result += left
            result += right
            left.removeAll(keepingCapacity: true)
            right.removeAll(keepingCapacity: true)
        }
        for r in items {
            if spanning(r) { flush(); result.append(r) }
            else if r.bounds.midX < split { left.append(r) }
            else { right.append(r) }
        }
        flush()
        return result
    }
}
