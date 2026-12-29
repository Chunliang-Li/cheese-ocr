import CoreGraphics
import Foundation

/// Local projection-based line finder for horizontal text. All returned rectangles
/// are in the original CGImage's pixel space with a top-left origin, ready to crop.
/// The mask is used only for locating text, never as input to the recognizer.
enum LineFinder {
    /// columns: 0 = conservative auto, 1 = one column, 2 = two columns.
    static func boxes(in image: CGImage, columns: Int) -> [CGRect] {
        guard let page = Page(image) else { return [] }
        let all = page.lines(x: 0..<page.w, y: 0..<page.h)
        let split = columns == 1 ? nil : page.gutter(all, forced: columns == 2)
        let rects = split.map { page.readingOrder(all, split: $0) } ?? all
        let sx = Double(image.width) / Double(page.w)
        let sy = Double(image.height) / Double(page.h)
        return rects.map { line in
            CGRect(x: Double(line.x.lowerBound) * sx, y: Double(line.y.lowerBound) * sy,
                   width: Double(line.x.count) * sx, height: Double(line.y.count) * sy)
                .integral.intersection(CGRect(x: 0, y: 0, width: image.width, height: image.height))
        }
    }

    private struct Line {
        let x: Range<Int>
        let y: Range<Int>
    }

    private struct Page {
        let w: Int
        let h: Int
        let ink: [UInt8]

        init?(_ image: CGImage) {
            let ratio = min(1, 2800.0 / Double(max(image.width, image.height)))
            let width = max(1, Int((Double(image.width) * ratio).rounded()))
            let height = max(1, Int((Double(image.height) * ratio).rounded()))
            guard width >= 3, height >= 3 else { return nil }
            w = width
            h = height
            var gray = [UInt8](repeating: 255, count: w * h)
            let ok = gray.withUnsafeMutableBytes { bytes -> Bool in
                guard let context = CGContext(data: bytes.baseAddress, width: width, height: height,
                                              bitsPerComponent: 8, bytesPerRow: width,
                                              space: CGColorSpaceCreateDeviceGray(),
                                              bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return false }
                context.interpolationQuality = .high
                context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
                return true
            }
            guard ok else { return nil }
            var histogram = [Int](repeating: 0, count: 256)
            for v in gray { histogram[Int(v)] += 1 }
            if histogram[0..<120].reduce(0, +) > gray.count / 2 {
                for i in gray.indices { gray[i] = 255 - gray[i] }
                histogram.reverse()
            }
            func percentile(_ fraction: Double) -> Int {
                var target = Int(Double(gray.count - 1) * fraction)
                for (index, count) in histogram.enumerated() {
                    target -= count
                    if target < 0 { return index }
                }
                return 255
            }
            // Sliding local mean handles yellow pages and shadows at book spines.
            let delta = min(32, max(14, (percentile(0.8) - percentile(0.005)) / 7))
            let radius = min(50, max(14, width / 40))
            var sums = [Int](repeating: 0, count: width)
            var mask = [UInt8](repeating: 0, count: gray.count)
            var colCounts = [Int](repeating: 0, count: width)
            for i in 0..<min(radius, height) {
                for x in 0..<width { sums[x] += Int(gray[i * width + x]) }
            }
            for y in 0..<height {
                let add = y + radius, subtract = y - radius - 1
                if add < height {
                    for x in 0..<width { sums[x] += Int(gray[add * width + x]) }
                }
                if subtract >= 0 {
                    for x in 0..<width { sums[x] -= Int(gray[subtract * width + x]) }
                }
                let ny = min(height, add + 1) - max(0, y - radius)
                var sum = sums.prefix(radius).reduce(0, +)
                var count = 0
                for x in 0..<width {
                    if x + radius < width { sum += sums[x + radius] }
                    if x > radius { sum -= sums[x - radius - 1] }
                    let nx = min(width, x + radius + 1) - max(0, x - radius)
                    let i = y * width + x
                    if (Int(gray[i]) + delta) * nx * ny < sum {
                        mask[i] = 1
                        count += 1
                        colCounts[x] += 1
                    }
                }
                if width > 80 && count * 10 > width * 9 {
                    for x in 0..<width { mask[y * width + x] = 0 }
                }
            }
            if height > 80 {
                for x in 0..<width where colCounts[x] * 10 > height * 9 {
                    for y in 0..<height { mask[y * width + x] = 0 }
                }
            }
            // Keep thin strokes, including diagonal ties, but ignore isolated
            // scanner speckles which would stretch short lines across the page.
            if width > 300 && height > 120 {
                for y in 1..<(height - 1) {
                    let base = y * width
                    for i in (base + 1)..<(base + width - 1) where mask[i] != 0 {
                        if mask[i - 1] == 0 && mask[i + 1] == 0 &&
                            mask[i - width - 1] == 0 && mask[i - width] == 0 && mask[i - width + 1] == 0 &&
                            mask[i + width - 1] == 0 && mask[i + width] == 0 && mask[i + width + 1] == 0 {
                            mask[i] = 0
                        }
                    }
                }
            }
            ink = mask
        }

        private func counts(x: Range<Int>, y: Range<Int>) -> [Int] {
            var values = [Int](repeating: 0, count: w)
            for row in y {
                let base = row * w
                for col in x { values[col] += Int(ink[base + col]) }
            }
            return values
        }

        func lines(x: Range<Int>, y: Range<Int>) -> [Line] {
            guard !x.isEmpty, !y.isEmpty else { return [] }
            var rows = [Int](repeating: 0, count: h)
            for row in y {
                let base = row * w
                var sum = 0
                for col in x { sum += Int(ink[base + col]) }
                rows[row] = sum
            }
            let peak = rows.max() ?? 0
            guard peak > 0 else { return [] }
            let threshold = max(1, min(8, x.count / 180 + 1, peak / 20 + 1))
            var bands = [Range<Int>]()
            var start: Int?
            for i in y.lowerBound...y.upperBound {
                if i < y.upperBound && rows[i] >= threshold {
                    if start == nil { start = i }
                } else if let first = start {
                    if rows[first..<i].reduce(0, +) >= max(4, threshold * 2) {
                        bands.append(first..<i)
                    }
                    start = nil
                }
            }
            guard !bands.isEmpty else { return [] }
            // Height-weighted median prevents isolated dots from defining the
            // line height. Attach tone marks and IPA accents to the nearer body.
            let heights = bands.map { min($0.count, 100) }.sorted()
            var half = heights.reduce(0, +) / 2
            var typical = 0
            for value in heights {
                half -= value
                typical = value
                if half <= 0 { break }
            }
            var joined = [Range<Int>]()
            for (i, b) in bands.enumerated() {
                if let previous = joined.last {
                    let gap = b.lowerBound - previous.upperBound
                    let nextGap = i + 1 < bands.count ? bands[i + 1].lowerBound - b.upperBound : Int.max
                    let small = b.count * 2 <= typical
                    let satellite = previous.count * 2 <= typical || (small && gap <= nextGap)
                    if gap <= max(1, typical / 18) || (satellite && gap <= max(2, typical / 3)) {
                        joined[joined.count - 1] = previous.lowerBound..<b.upperBound
                        continue
                    }
                }
                joined.append(b)
            }
            var result = [Line]()
            for (i, band) in joined.enumerated() {
                let prev = i > 0 ? (joined[i - 1].upperBound + band.lowerBound) / 2 : y.lowerBound
                let next = i + 1 < joined.count ? (band.upperBound + joined[i + 1].lowerBound) / 2 : y.upperBound
                let pad = max(2, min(band.count, 120) / 7)
                var top = band.lowerBound, bottom = band.upperBound
                // Thin ascenders, combining marks or lone superscripts can fall
                // below the row threshold. Include them before padding the crop.
                for j in max(prev, top - pad * 2)..<top where rows[j] > 0 { top = min(top, j) }
                for j in bottom..<min(next, bottom + pad * 2) where rows[j] > 0 { bottom = max(bottom, j + 1) }
                let span = top..<bottom
                let cols = counts(x: x, y: span)
                guard let left = x.first(where: { cols[$0] > 0 }),
                      let right = x.last(where: { cols[$0] > 0 }) else { continue }
                if span.count < max(2, typical / 7) && right - left < typical { continue }
                let horizontal = max(x.lowerBound, left - pad)..<min(x.upperBound, right + 1 + pad)
                let vertical = max(prev, top - pad)..<min(next, bottom + pad)
                result.append(Line(x: horizontal, y: vertical))
            }
            return result
        }

        /// Find a gutter by searching for a low-ink window near page center.
        /// A title spanning both columns is allowed to cross the gutter.
        func gutter(_ all: [Line], forced: Bool) -> Int? {
            guard w > 16, !all.isEmpty else { return nil }
            let margin = all.count >= 5 ? h / 7 : 0
            let cols = counts(x: 0..<w, y: margin..<(h - margin))
            let half = max(2, w / 80)
            let candidates = (w * 3 / 8)...(w * 5 / 8)
            var best = w / 2
            var score = Int.max
            for center in candidates {
                let sum = cols[(center - half)..<(center + half)].reduce(0, +)
                let cost = sum * w + abs(center - w / 2)
                if cost < score { best = center; score = cost }
            }
            if forced { return best }
            let left = cols[..<(best - half)].reduce(0, +)
            let right = cols[(best + half)...].reduce(0, +)
            let middle = cols[(best - half)..<(best + half)].reduce(0, +)
            guard min(left, right) > max(left, right) / 5,
                  middle * w * 4 < (left + right) * 2 * half else { return nil }
            for section in [0..<best, best..<w] {
                let body = lines(x: section, y: 0..<h)
                guard body.filter({ $0.x.count * 5 > w }).count >= 3 else { return nil }
            }
            return best
        }

        func readingOrder(_ all: [Line], split: Int) -> [Line] {
            let half = max(1, w / 80)
            var result = [Line]()
            var from = 0
            func appendColumns(until end: Int) {
                guard from < end else { return }
                result += lines(x: 0..<split, y: from..<end)
                result += lines(x: split..<w, y: from..<end)
            }
            for line in all where line.x.contains(split) && line.y.count < h / 4 {
                let center = (split - half)..<(split + half)
                let pixels = counts(x: center, y: line.y)[center].reduce(0, +)
                if pixels > max(2, half * line.y.count / 10) {
                    appendColumns(until: line.y.lowerBound)
                    result.append(line)
                    from = line.y.upperBound
                }
            }
            appendColumns(until: h)
            return result
        }
    }
}
