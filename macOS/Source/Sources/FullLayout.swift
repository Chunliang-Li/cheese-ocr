// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
// Mac layout pipeline for PP-DocLayout-L, PP-LCNet, RT-DETR-L and SLANeXt.
// Original preprocessing and label mappings are documented in the model YAMLs.
import Foundation
import CoreGraphics

final class FullLayout {
    private let folder: URL
    private var sessions = [String:FullSession]()
    private var verified = Set<String>()
    private static let classifier = "PP-LCNet_x1_0_table_cls"
    init(folder: URL) { self.folder = folder.appendingPathComponent("Layout") }

    // Bound memory to one page detector, one table classifier and the latest
    // cell/structure pair. The large pair is released after the last table.
    func analyse(_ image: CGImage, proposals: [LayoutBlock]) throws -> LayoutInference {
        var report = LayoutInference()
        defer {
            sessions = sessions.filter { $0.key == LayoutDetr.Model.layout.rawValue || $0.key == Self.classifier }
        }
        func run(_ key: String, _ tensors: [String:FullTensor]) throws -> [FullTensor] {
            try Task.checkCancellation()
            if sessions[key] == nil {
                if key.hasPrefix("SLANeXt_") { sessions = sessions.filter { !$0.key.hasPrefix("SLANeXt_") } }
                if key.hasPrefix("RT-DETR-") { sessions = sessions.filter { !$0.key.hasPrefix("RT-DETR-") } }
                sessions[key] = try FullSession(folder:folder, name:key, check:!verified.contains(key))
                verified.insert(key)
            }
            let outputs = try sessions[key]!.run(tensors)
            if !report.models.contains(key) { report.models.append(key) }
            return outputs
        }
        let regions = try LayoutDetr.detect(image, model:.layout) { try run(LayoutDetr.Model.layout.rawValue, $0) }
        let frame = CGRect(x:0,y:0,width:image.width,height:image.height)
        let kinds: [String:Int32] = [
            "paragraph_title":6, "footnote":7, "header":8, "footer":9, "number":10,
            "figure_title":11, "table_title":11, "chart_title":11, "reference":12,
            "formula":13, "image":14, "chart":14, "doc_title":15, "text":16, "abstract":16,
            "content":16, "aside_text":16
        ]
        var candidates = [CGRect]()
        func overlaps(_ a:CGRect, _ b:CGRect) -> Bool {
            let r = a.intersection(b)
            return !r.isNull && r.width*r.height > 0.5*min(a.width*a.height,b.width*b.height)
        }
        for (i, d) in regions.enumerated() {
            let rect = d.box.integral.intersection(frame)
            let box = layoutBox(rect,image)
            report.regions.append(ModelRegion(label:d.label, score:d.score, box:[Int(box.x),Int(box.y),Int(box.w),Int(box.h)]))
            if d.label == "table" {
                if !candidates.contains(where:{overlaps(rect,$0)}) { candidates.append(rect) }
            } else if let kind = kinds[d.label] {
                report.hints.append(CLHint(box:box, kind:kind, group:Int32(i+100000),row:0,col:0,rs:1,cs:1))
            }
        }
        let tables = proposals.filter { $0.kind == "table" }
        for t in tables {
            let rect = layoutRect(t.box)
            if !candidates.contains(where:{overlaps(rect,$0)}) { candidates.append(rect) }
        }
        for (index, region) in candidates.enumerated() {
            try Task.checkCancellation()
            let base = tables.first { overlaps(layoutRect($0.box),region) }
            let pad = min(18,max(4,round(min(region.width,region.height)*0.02)))
            let area = region.insetBy(dx:-pad,dy:-pad).intersection(frame).integral
            guard min(area.width,area.height) > 20, let crop = image.cropping(to:area) else { continue }
            let classification = try LayoutSlanet.classify(crop) { try run(Self.classifier,$0) }
            let wired = classification.wired
            let det: LayoutDetr.Model = wired ? .wired : .wireless
            let cellRects = try LayoutDetr.detect(crop,model:det) { try run(det.rawValue,$0) }
                .map { $0.box.offsetBy(dx:area.minX,dy:area.minY) }
            let structure = wired ? "SLANeXt_wired" : "SLANeXt_wireless"
            let group = -1-index
            var audit = ModelTable(group:group, wired:wired, classificationScore:classification.score,
                                   detectedCells:cellRects.count)
            do {
                let grid = try LayoutSlanet.structure(crop,wired:wired) { try run(structure,$0) }
                audit.structureScore = grid.score
                audit.rows = grid.rows
                audit.cols = grid.cols
                audit.predictedCells = grid.cells.count
                if let rects = Self.align(grid, detections:cellRects, base:base, region:area) {
                    let hull = rects.reduce(CGRect.null) { $0.union($1) }.union(region).intersection(frame)
                    report.hints.append(CLHint(box:layoutBox(hull,image),kind:wired ? 20:21,group:Int32(group),
                                               row:0,col:0,rs:Int32(grid.rows),cs:Int32(grid.cols)))
                    for (cell,rect) in zip(grid.cells,rects) {
                        report.hints.append(CLHint(box:layoutBox(rect,image),kind:3,group:Int32(group),
                                                  row:Int32(cell.row),col:Int32(cell.col),
                                                  rs:Int32(cell.rs),cs:Int32(cell.cs)))
                    }
                } else {
                    audit.warning = "模型格网与单元格位置不一致，保留原页面分析结果。"
                }
            } catch let error as LayoutSlanet.Failure {
                switch error {
                case .grammar, .spans: audit.warning = error.localizedDescription
                default: throw error
                }
            }
            report.tables.append(audit)
        }
        return report
    }

    // The structure decoder supplies the logical slots and all spans. RT-DETR
    // supplies the physical rectangles. Use visible ruling as precise crop edges
    // when it agrees with the predictions, so borders don't get read as glyphs.
    private static func align(_ grid:LayoutSlanet.Grid, detections:[CGRect], base:LayoutBlock?,
                              region:CGRect) -> [CGRect]? {
        guard grid.rows >= 2, grid.cols >= 2, grid.score > 0.48 else { return nil }
        let baseCells = base?.cells ?? []
        let matches = base?.rows == grid.rows && base?.cols == grid.cols &&
            baseCells.count == grid.cells.count && zip(baseCells,grid.cells).allSatisfy {
                $0.row == $1.row && $0.col == $1.col && $0.rs == $1.rs && $0.cs == $1.cs
            }
        let haveLines = matches && base?.ruled == true
        var remaining = detections.sorted { $0.minY < $1.minY }
        var ordered = [CGRect]()
        if remaining.count == grid.cells.count {
            for row in 0..<grid.rows {
                let count = grid.cells.filter { $0.row == row }.count
                let next = remaining.prefix(count).sorted { $0.midX < $1.midX }
                remaining.removeFirst(count)
                ordered.append(contentsOf: next)
            }
        }
        let exactCount = ordered.count == grid.cells.count
        if !exactCount && !matches { return nil }
        var rects = [CGRect]()
        for (index, slot) in grid.cells.enumerated() {
            let reference: CGRect? = matches ? layoutRect(baseCells[index].box) : nil
            var rect: CGRect
            if exactCount {
                rect = ordered[index]
                if let anchor = reference {
                    let overlap = anchor.intersection(rect)
                    if haveLines || overlap.isNull || overlap.width*overlap.height < 0.35*min(rect.width*rect.height,anchor.width*anchor.height) {
                        rect = anchor
                    }
                }
            } else if let anchor = reference {
                // A blank slot can be absent from the detected boxes. Match
                // the other cells by their centers, never shift the whole row.
                let nearby = detections.filter { anchor.contains(CGPoint(x:$0.midX,y:$0.midY)) }
                rect = !haveLines && nearby.count == 1 ? nearby[0] : anchor
            } else { return nil }
            guard rect.width > 3, rect.height > 3 else { return nil }
            if !haveLines {
                let pad = grid.wired ? min(6,max(2,floor(min(rect.width,rect.height)*0.07))) : 1
                if rect.width > 2*pad+3 && rect.height > 2*pad+3 { rect = rect.insetBy(dx:pad,dy:pad) }
            }
            rect = rect.integral.intersection(region)
            if rect.isEmpty { return nil }
            if let previous = grid.cells[..<index].lastIndex(where: { $0.row == slot.row }),
               rects[previous].midX >= rect.midX { return nil }
            if let above = grid.cells[..<index].lastIndex(where: { $0.col == slot.col }),
               rects[above].midY >= rect.midY { return nil }
            rects.append(rect)
        }
        return rects
    }
}
