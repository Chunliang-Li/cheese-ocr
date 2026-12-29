// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CoreGraphics

#if CHEESE_VISION
import Vision

// Synchronous clients are the background worker and the CLI. Never wait on the
// main thread. A slow or cancelled system request cannot stall a batch forever.
private final class HintResult: @unchecked Sendable {
    private let lock = NSLock()
    private var storage = [CLHint]()
    let ready = DispatchSemaphore(value: 0)
    func commit(_ hints: [CLHint]) {
        lock.lock()
        storage = hints
        lock.unlock()
        ready.signal()
    }
    func value() -> [CLHint] {
        lock.lock()
        defer { lock.unlock() }
        return storage
    }
}

@available(macOS 26.0, *)
private func appleLayout(_ image: CGImage) async throws -> [CLHint] {
    let request = RecognizeDocumentsRequest()
    let observations = try await request.perform(on: image)
    guard let doc = observations.first?.document else { return [] }
    let w = CGFloat(image.width), h = CGFloat(image.height)
    var hints: [CLHint] = []
    func append(_ path: CGPath, _ kind: Int32, _ group: Int = 0,
                _ r: Int = 0, _ c: Int = 0, _ rs: Int = 1, _ cs: Int = 1) {
        let rect = path.boundingBoxOfPath
        guard !rect.isNull, !rect.isInfinite, !rect.isEmpty, hints.count < 16384 else { return }
        let top = CGRect(x: rect.minX*w, y: (1-rect.maxY)*h, width: rect.width*w, height: rect.height*h)
        hints.append(CLHint(box: layoutBox(top, image), kind: kind, group: Int32(clamping: group),
                            row: Int32(clamping: r), col: Int32(clamping: c),
                            rs: Int32(clamping: rs), cs: Int32(clamping: cs)))
    }
    if let title = doc.title { append(title.boundingRegion.normalizedPath, 1) }
    for (group, table) in doc.tables.enumerated() {
        let rows = table.rows
        var rowCount = 0, colCount = 0
        for row in rows {
            for cell in row {
                let r = cell.rowRange, c = cell.columnRange
                guard r.lowerBound >= 0, c.lowerBound >= 0, r.lowerBound + r.count <= 512, c.lowerBound + c.count <= 128 else { continue }
                rowCount = max(rowCount, r.lowerBound+r.count)
                colCount = max(colCount, c.lowerBound+c.count)
                append(cell.content.boundingRegion.normalizedPath, 3, group,
                       r.lowerBound, c.lowerBound, r.count, c.count)
            }
        }
        append(table.boundingRegion.normalizedPath, 2, group, 0, 0, rowCount, colCount)
    }
    for (group, paragraph) in doc.paragraphs.enumerated() {
        append(paragraph.boundingRegion.normalizedPath, 4, group)
    }
    for (group, list) in doc.lists.enumerated() {
        append(list.boundingRegion.normalizedPath, 5, group)
    }
    return hints
}
#endif

func layoutHints(_ image: CGImage) throws -> [CLHint] {
    #if CHEESE_VISION
    if #available(macOS 26.0, *) {
        let result = HintResult()
        let task = Task.detached(priority: .userInitiated) {
            let hints = (try? await appleLayout(image)) ?? []
            result.commit(hints)
        }
        defer { task.cancel() }
        for _ in 0..<200 {
            try Task.checkCancellation()
            if result.ready.wait(timeout: .now() + .milliseconds(100)) == .success {
                return result.value()
            }
        }
    }
    #endif
    return []
}
