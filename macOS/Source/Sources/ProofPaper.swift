// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import SwiftUI
import AppKit

// A projection of the current draft. Never invent coordinates for inserted lines.
struct ProofProjection {
    struct Run: Identifiable {
        let id: Int
        let row: Int
        let text: String
        let rect: CGRect
        let compact: Bool
        let figure: CGImage?
    }
    let size: CGSize
    let runs: [Run]

    init?(page: FinishedPage, image: CGImage?) {
        guard let image, !page.text.isEmpty else { return nil }
        let bounds = CGRect(x: 0, y: 0, width: image.width, height: image.height)
        let plan = page.original.layout
        let sourceSize = CGSize(width: plan?.width ?? image.width, height: plan?.height ?? image.height)
        let scaleX = sourceSize.width > 0 ? CGFloat(image.width) / CGFloat(sourceSize.width) : 1
        let scaleY = sourceSize.height > 0 ? CGFloat(image.height) / CGFloat(sourceSize.height) : 1
        func imageRect(_ rect: CGRect) -> CGRect {
            CGRect(x: rect.minX * scaleX, y: rect.minY * scaleY,
                   width: rect.width * scaleX, height: rect.height * scaleY).intersection(bounds)
        }
        let lines = page.text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
        let boxes = page.original.boxes
        guard lines.count == boxes.count, lines.count == page.original.lines.count else { return nil }
        var result: [Run] = []
        var cellsByLine: [Int: [LayoutCell]] = [:]
        for block in plan?.blocks ?? [] where block.kind == "table" {
            guard let start = block.start, let height = block.rows, block.length == height,
                  let cells = block.cells, plan?.kind(at: start) == "table" else { continue }
            for cell in cells { cellsByLine[start + cell.row, default: []].append(cell) }
        }
        for (row, value) in lines.enumerated() {
            let text = String(value)
            if text.trimmingCharacters(in: .whitespaces).isEmpty { continue }
            let rect = imageRect(boxes[row])
            guard !rect.isEmpty, !rect.isNull else { return nil }
            if let cells = cellsByLine[row] {
                // Tabs belong to the editor. Place nonempty cells at their own x/y,
                // including the top-left owner of a merged cell.
                let parts = text.components(separatedBy: "\t")
                guard parts.count == page.original.lines[row].components(separatedBy: "\t").count else { return nil }
                for (col, part) in parts.enumerated() where !part.isEmpty {
                    guard let cell = cells.first(where: { $0.col == col }) else { return nil }
                    let box = imageRect(layoutRect(cell.box))
                    guard !box.isEmpty, !box.isNull else { return nil }
                    result.append(Run(id: result.count, row: row, text: part, rect: box, compact: true, figure: nil))
                }
            } else {
                let figure = plan?.kind(at: row) == "figure" ? image.cropping(to: rect.integral) : nil
                result.append(Run(id: result.count, row: row, text: text, rect: rect, compact: plan?.kind(at: row) == "figure", figure: figure))
            }
        }
        guard !result.isEmpty else { return nil }
        size = bounds.size
        runs = result
    }
}

// SwiftUI on macOS 13 has no binding for continuous scroll offsets. Observe the
// two enclosing clip views; never scroll the editor or another document window.
@MainActor final class PagePair {
    weak var original: NSScrollView?
    weak var layer: NSScrollView?
    private var syncing = false

    func sync(from source: NSScrollView) {
        guard !syncing, source === original || source === layer,
              let target = source === original ? layer : original,
              let a = source.documentView, let b = target.documentView else { return }
        let src = source.contentView, dst = target.contentView
        var next = dst.bounds
        next.origin.x = src.bounds.midX - a.frame.midX + b.frame.midX - next.width / 2
        next.origin.y = src.bounds.midY - a.frame.midY + b.frame.midY - next.height / 2
        let origin = dst.constrainBoundsRect(next).origin
        guard abs(origin.x - dst.bounds.minX) > 0.5 || abs(origin.y - dst.bounds.minY) > 0.5 else { return }
        syncing = true
        defer { syncing = false }
        dst.scroll(to: origin)
        target.reflectScrolledClipView(dst)
    }
}

private struct ScrollMarker: NSViewRepresentable {
    let pair: PagePair
    let layer: Bool
    final class Marker: NSView {
        weak var pair: PagePair?
        var isLayer = false
        weak var observed: NSScrollView?
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            NotificationCenter.default.removeObserver(self)
            if let old = observed {
                if pair?.layer === old { pair?.layer = nil }
                if pair?.original === old { pair?.original = nil }
            }
            observed = nil
            guard window != nil, let scroll = enclosingScrollView, let pair else { return }
            observed = scroll
            if isLayer { pair.layer = scroll } else { pair.original = scroll }
            scroll.contentView.postsBoundsChangedNotifications = true
            NotificationCenter.default.addObserver(self, selector: #selector(moved(_:)),
                name: NSView.boundsDidChangeNotification, object: scroll.contentView)
            DispatchQueue.main.async { [weak self] in
                if let pair = self?.pair, let left = pair.original { pair.sync(from: left) }
            }
        }
        @objc private func moved(_ note: Notification) {
            if let scroll = observed { pair?.sync(from: scroll) }
        }
    }
    func makeNSView(context: Context) -> Marker {
        let marker = Marker(frame: .zero)
        marker.pair = pair; marker.isLayer = layer
        return marker
    }
    func updateNSView(_ view: Marker, context: Context) {}
}

// Keep one page scale even after the divider has been moved off centre.
struct PageSurface<Content: View>: View {
    @ObservedObject var studio: Studio
    let size: CGSize
    let layer: Bool
    let content: (CGFloat) -> Content
    @State private var gestureBase: CGFloat?

    init(studio: Studio, size: CGSize, layer: Bool, @ViewBuilder content: @escaping (CGFloat) -> Content) {
        self.studio = studio
        self.size = size
        self.layer = layer
        self.content = content
    }

    var body: some View {
        GeometryReader { geo in
            let width = min(geo.size.width, studio.pageWidths[!layer] ?? geo.size.width)
            let fit = min(max(1, width - 32) / size.width, max(1, geo.size.height - 32) / size.height)
            let scale = fit * studio.pageZoom
            ScrollView([.vertical, .horizontal]) {
                content(scale)
                    .frame(width: size.width * scale, height: size.height * scale)
                    .padding(16)
                    .frame(minWidth: geo.size.width, minHeight: geo.size.height)
                    .background(ScrollMarker(pair: studio.pagePair, layer: layer))
            }
            .onAppear { studio.pageWidths[layer] = geo.size.width }
            .onChange(of: geo.size.width) { studio.pageWidths[layer] = $0 }
            .onDisappear { studio.pageWidths.removeValue(forKey: layer) }
            .simultaneousGesture(MagnificationGesture().onChanged { factor in
                let base = gestureBase ?? studio.pageZoom
                gestureBase = base
                studio.pageZoom = min(6, max(0.5, base * factor))
            }.onEnded { _ in gestureBase = nil })
        }
    }
}

struct ProofPaper: View {
    @ObservedObject var studio: Studio
    let page: ProofProjection
    var body: some View {
        PageSurface(studio: studio, size: page.size, layer: true) { scale in
            ZStack(alignment: .topLeading) {
                Color(nsColor: .textBackgroundColor)
                    .shadow(color: .black.opacity(0.15), radius: 4, y: 2)
                Canvas { context, _ in
                    for run in page.runs {
                        guard run.figure == nil else { continue }
                        let glyphs = context.resolve(Text(verbatim: run.text).font(.custom("TimesNewRomanPSMT", size: 32)))
                        let natural = glyphs.measure(in: CGSize(width: CGFloat.greatestFiniteMagnitude, height: 128))
                        guard natural.width > 0, natural.height > 0 else { continue }
                        let box = run.rect
                        let sx = box.width / natural.width
                        let sy = min(box.height / natural.height, sx * 1.5)
                        let compactScale = min(sx * 0.94, sy * 0.85, 1.25)
                        var ink = context
                        ink.translateBy(x: box.midX * scale, y: box.midY * scale)
                        ink.scaleBy(x: (run.compact ? compactScale : sx) * scale,
                                    y: (run.compact ? compactScale : sy) * scale)
                        ink.draw(glyphs, at: .zero, anchor: .center)
                    }
                }.allowsHitTesting(false).accessibilityHidden(true)
                ForEach(page.runs) { run in
                    if let figure = run.figure {
                        Image(decorative: figure, scale: 1)
                            .resizable().interpolation(.high)
                            .frame(width: run.rect.width * scale, height: run.rect.height * scale)
                            .clipped().allowsHitTesting(false).accessibilityHidden(true)
                            .offset(x: run.rect.minX * scale, y: run.rect.minY * scale)
                    }
                }
                ForEach(page.runs) { run in
                    Button { studio.editRow(run.row) } label: {
                        Rectangle().fill(Color.accentColor.opacity(studio.selectedRow == run.row ? 0.16 : 0.001))
                            .frame(width: run.rect.width * scale, height: run.rect.height * scale)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(Text("校订第 \(run.row + 1) 行：\(run.text)"))
                    .help("点击校订第 \(run.row + 1) 行")
                    .offset(x: run.rect.minX * scale, y: run.rect.minY * scale)
                }
            }
        }
        .background(Color(nsColor: .underPageBackgroundColor).opacity(0.52))
    }
}
