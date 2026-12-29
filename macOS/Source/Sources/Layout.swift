// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CoreGraphics

func layoutBox(_ rect: CGRect, _ image: CGImage) -> CLBox {
    let frame = CGRect(x: 0, y: 0, width: image.width, height: image.height)
    let r = rect.integral.intersection(frame)
    if r.isNull || r.isEmpty { return CLBox() }
    return CLBox(x: Int32(r.minX), y: Int32(r.minY), w: Int32(r.width), h: Int32(r.height))
}

func layoutRect(_ values: [Int]) -> CGRect {
    guard values.count == 4 else { return .zero }
    return CGRect(x: values[0], y: values[1], width: values[2], height: values[3])
}

func layoutBytes(_ values: [String]) -> [UInt8] {
    var bytes = [UInt8]()
    for value in values {
        bytes.append(contentsOf: value.replacingOccurrences(of: "\0", with: "�").utf8)
        bytes.append(0)
    }
    return bytes
}

struct LayoutCell: Codable {
    let row, col, rs, cs: Int
    let box: [Int]
    let crop: [[Int]]
    let backup: [Int]
    var text: String?
}

struct ModelRegion: Codable {
    let label: String
    let score: Float
    let box: [Int]
}
struct ModelTable: Codable {
    let group: Int
    let wired: Bool
    let classificationScore: Float
    let detectedCells: Int
    var structureScore: Float?
    var rows, cols, predictedCells: Int?
    var applied: Bool?
    var warning: String?
}
struct LayoutInference {
    var models = [String]()
    var regions = [ModelRegion]()
    var tables = [ModelTable]()
    var hints = [CLHint]()
}
typealias LayoutProvider = ([LayoutBlock]) throws -> LayoutInference

struct LayoutBlock: Codable {
    var modelGroup: Int?
    let kind: String
    let index: Int
    let box: [Int]
    let paragraph, rows, cols: Int?
    let ruled: Bool?
    let sourceLines: [Int]?
    var cells: [LayoutCell]?
    var start, length: Int?
    var text: String?
    var hidden: Bool?
}

struct LayoutPlan: Codable {
    var blocks: [LayoutBlock]
    var modelsUsed: [String]?
    var modelRegions: [ModelRegion]?
    var modelTables: [ModelTable]?
    var sourceText: [String]?
    var usedSystemHints: Bool?
    var width, height: Int?
    var rowKinds: [String]?
    var summary: String {
        let tables = blocks.filter { $0.kind == "table" }.count
        let figures = blocks.filter { $0.kind == "figure" }.count
        let review = blocks.filter { $0.kind == "review" }.count
        let unresolved = modelTables?.filter { $0.applied != true }.count ?? 0
        if unresolved > 0 { return "\(tables) 表 · \(figures) 图 · \(unresolved) 处表格需核对" }
        return (modelsUsed != nil ? "完整排版 · " : (usedSystemHints == true ? "Vision · " : "版面 · ")) + "\(tables) 表 · \(figures) 图" + (review > 0 ? " · \(review) 待校对" : "")
    }
    func kind(at i: Int) -> String {
        guard let kinds = rowKinds, kinds.indices.contains(i) else { return "text" }
        return kinds[i]
    }
    func name(at i: Int) -> String {
        let names = ["title":"标题", "heading":"小标题", "caption":"图表题注", "figure":"插图",
                     "table":"表格", "footnote":"脚注", "header":"页眉", "footer":"页脚",
                     "pageNumber":"页码", "list":"列表或例句", "reference":"参考文献", "review":"待校对原文", "formula":"公式"]
        return names[kind(at: i)] ?? "正文"
    }
}

enum LayoutEngine {
    static func analyse(_ image: CGImage, _ raw: Recognition, useVision: Bool = false, provider: LayoutProvider? = nil) throws -> LayoutPlan {
        let w = image.width, h = image.height
        guard w > 0, h > 0, w <= 8192, h <= 8192, w*h <= 18_050_000 else {
            throw OCRProblem("版面识别的页面过大，请降低 DPI 后重试。")
        }
        guard raw.lines.count == raw.boxes.count, raw.lines.count <= 8192 else {
            throw OCRProblem("文字行与坐标无法对应，请尝试整页识别。")
        }
        var gray = [UInt8](repeating: 255, count: w*h)
        try gray.withUnsafeMutableBytes { (buffer: UnsafeMutableRawBufferPointer) in
            guard let ctx = CGContext(data: buffer.baseAddress, width: w, height: h, bitsPerComponent: 8,
                                      bytesPerRow: w, space: CGColorSpaceCreateDeviceGray(),
                                      bitmapInfo: CGImageAlphaInfo.none.rawValue) else {
                throw OCRProblem("无法读取灰度图。")
            }
            ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        }
        // Normalize dark scans for geometry only. OCR still uses the original image.
        let step = max(1, gray.count / 3000)
        var dark = 0, sampled = 0
        for k in stride(from: 0, to: gray.count, by: step) {
            sampled += 1
            if gray[k] < 100 { dark += 1 }
        }
        if dark * 4 > sampled * 3 {
            for i in gray.indices { gray[i] = 255 - gray[i] }
        }
        try Task.checkCancellation()
        let hints = useVision ? try layoutHints(image) : []
        let boxes = raw.boxes.map { layoutBox($0, image) }
        let bytes = layoutBytes(raw.lines)
        func resolve(_ context: [CLHint]) throws -> LayoutPlan {
            guard bytes.count <= 32_000_000, context.count <= 16384,
                  let ptr = cl_analyse(gray, Int32(w), Int32(h), boxes, Int32(boxes.count),
                                       bytes, Int32(bytes.count), context, Int32(context.count)) else {
                throw OCRProblem("版面分析失败。可以改用整页识别保留原文。")
            }
            defer { cl_release(ptr) }
            return try JSONDecoder().decode(LayoutPlan.self, from: Data(bytes: ptr, count: strlen(ptr)))
        }
        var plan = try resolve(hints)
        if let provider {
            var detail = try provider(plan.blocks)
            plan = try resolve(detail.hints + Array(hints.prefix(max(0,16384-detail.hints.count))))
            let used = Set(plan.blocks.compactMap { $0.modelGroup })
            for i in detail.tables.indices {
                detail.tables[i].applied = used.contains(detail.tables[i].group)
            }
            plan.modelsUsed = detail.models
            plan.modelRegions = detail.regions
            plan.modelTables = detail.tables
        }
        plan.width = w
        plan.height = h
        plan.sourceText = raw.lines
        plan.usedSystemHints = !hints.isEmpty
        return plan
    }

    static func process(_ image: CGImage, raw: Recognition, keepMargins: Bool, useVision: Bool = false,
                        provider: LayoutProvider? = nil, progress: (Int, Int) -> Void,
                        readBatch: ([CGImage]) throws -> [String]) throws -> Recognition {
        var plan = try analyse(image, raw, useVision: useVision, provider: provider)
        var lines = [String](), boxes = [CGRect](), kinds = [String]()
        var figures = 0
        func add(_ text: String, _ rect: CGRect, _ kind: String) {
            lines.append(text)
            boxes.append(rect)
            kinds.append(kind)
        }
        let total = plan.blocks.reduce(0) { $0 + ($1.cells?.count ?? 0) }
        var completed = 0
        var assembled = [LayoutBlock]()
        for k in plan.blocks.indices {
            var review = [Int]()
            try Task.checkCancellation()
            var b = plan.blocks[k]
            let rect = layoutRect(b.box)
            let first = lines.count
            b.start = first
            b.hidden = false
            if b.kind == "figure" {
                figures += 1
                add("〔插图 \(figures)〕", rect, "figure")
            } else if b.kind == "table", var cells = b.cells, let nr = b.rows, let nc = b.cols {
                var gathered = Array(repeating: [String](), count: cells.count)
                var jobs = [CGImage](), owners = [Int]()
                var missed = Set<Int>()
                func flush() throws {
                    if jobs.isEmpty { return }
                    try Task.checkCancellation()
                    let results = try readBatch(jobs)
                    guard results.count == owners.count else { throw OCRProblem("表格识别返回的单元格数量不匹配。") }
                    for (idx, s) in results.enumerated() {
                        if !s.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                            gathered[owners[idx]].append(s)
                        } else { missed.insert(owners[idx]) }
                    }
                    jobs.removeAll(keepingCapacity: true)
                    owners.removeAll(keepingCapacity: true)
                }
                for (i, cell) in cells.enumerated() {
                    for crop in cell.crop {
                        if let part = image.cropping(to: layoutRect(crop)) {
                            jobs.append(part)
                            owners.append(i)
                            if jobs.count == 8 { try flush() }
                        } else { missed.insert(i) }
                    }
                    completed += 1
                    if completed % 8 == 0 { progress(completed, total) }
                }
                try flush()
                progress(completed, total)
                var grid = Array(repeating: Array(repeating: "", count: nc), count: nr)
                var rowRects = Array(repeating: CGRect.null, count: nr)
                var assigned = Set<Int>()
                for i in cells.indices {
                    let cell = cells[i]
                    let region = layoutRect(cell.box)
                    let step = region.height / CGFloat(cell.rs)
                    for r in 0..<cell.rs {
                        let strip = CGRect(x: region.minX, y: region.minY + step*CGFloat(r),
                                           width: region.width, height: step)
                        rowRects[cell.row + r] = rowRects[cell.row + r].union(strip)
                    }
                    // A complete source row may touch several cells. Do not insert
                    // the entire row into an empty cell in the middle of a table.
                    if gathered[i].isEmpty {
                        for id in cell.backup where raw.lines.indices.contains(id) && !assigned.contains(id) {
                            let line = raw.boxes[id]
                            if line.intersection(region).width >= line.width * 0.65 {
                                gathered[i].append(raw.lines[id])
                                assigned.insert(id)
                            }
                        }
                    }
                    let value = gathered[i].joined(separator: " ")
                        .replacingOccurrences(of: "\t", with: " ")
                        .replacingOccurrences(of: "\n", with: " ")
                        .replacingOccurrences(of: "\r", with: " ")
                    grid[cell.row][cell.col] = value
                    cells[i].text = value
                }
                b.cells = cells
                let src = b.sourceLines ?? []
                if grid.joined().allSatisfy({ $0.isEmpty }) && !src.isEmpty {
                    for id in src where raw.lines.indices.contains(id) {
                        add(raw.lines[id], raw.boxes[id], "text")
                    }
                } else {
                    // An entire detected line can span several columns. If only
                    // part of it was recovered, expose the original separately.
                    for id in src where raw.lines.indices.contains(id) && !assigned.contains(id) {
                        let line = raw.boxes[id]
                        let original = raw.lines[id].filter { !$0.isWhitespace }
                        if original.isEmpty { continue }
                        var value = ""
                        var uncertain = false
                        for j in cells.indices {
                            let region = layoutRect(cells[j].box)
                            let overlap = line.intersection(region)
                            if overlap.isNull || overlap.height < min(line.height, region.height)*0.4 { continue }
                            value += cells[j].text ?? ""
                            if missed.contains(j) { uncertain = true }
                        }
                        let got = value.filter { !$0.isWhitespace }
                        if !got.contains(original) && (uncertain || got.isEmpty || got.count*3 < original.count*2) {
                            review.append(id)
                        }
                    }
                    for r in grid.indices {
                        add(grid[r].joined(separator: "\t"), rowRects[r].isNull ? rect : rowRects[r], "table")
                    }
                }
            } else if raw.lines.indices.contains(b.index) {
                let original = raw.lines[b.index]
                b.text = original
                if !keepMargins && ["header", "footer", "pageNumber"].contains(b.kind) {
                    b.hidden = true
                } else {
                    add(original, raw.boxes[b.index], b.kind)
                }
            }
            b.length = lines.count - first
            if lines.count > first { b.text = lines[first...].joined(separator: "\n") }
            assembled.append(b)
            for id in review {
                let r = layoutBox(raw.boxes[id], image)
                let source = "〔待校对原行〕" + raw.lines[id]
                let block = LayoutBlock(kind: "review", index: id,
                                        box: [Int(r.x), Int(r.y), Int(r.w), Int(r.h)],
                                        paragraph: nil, rows: nil, cols: nil, ruled: nil,
                                        sourceLines: nil, cells: nil, start: lines.count,
                                        length: 1, text: source, hidden: false)
                assembled.append(block)
                add(source, raw.boxes[id], "review")
            }
        }
        plan.blocks = assembled
        plan.rowKinds = kinds
        return Recognition(lines: lines, boxes: boxes, layout: plan)
    }
}
