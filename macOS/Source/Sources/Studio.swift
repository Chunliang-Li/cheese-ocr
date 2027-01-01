// SPDX-License-Identifier: AGPL-3.0-only
import AppKit
import SwiftUI
import UniformTypeIdentifiers

let resources = Bundle.main.resourceURL ?? Bundle.main.bundleURL
let modelsURL = resources.appendingPathComponent("Models")

struct FinishedPage {
    let original: Recognition
    let dpi: Int
    var text: String
    var dirty = false
    var hasMatchingLines: Bool {
        original.boxes.count == original.lines.count &&
            text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline).count == original.lines.count
    }
}
struct Job: Identifiable {
    let id = UUID()
    let url: URL
    let count: Int
    var selection = ""
    var page = 1
    var results = [Int:FinishedPage]()
    var error: String?
    var label: String { url.lastPathComponent }
    var hasChanges: Bool { results.values.contains(where: \.dirty) }
    var pageList: [Int] { (try? Documents.pages(selection, count: count)) ?? [] }
    var done: [Int] { pageList.filter { results[$0] != nil } }
    var pending: [Int] { pageList.filter { results[$0] == nil } }
    var current: FinishedPage? { results[page] }
}

private struct EngineUnavailable: LocalizedError {
    let detail: String
    var errorDescription: String? { detail }
}

private actor Worker {
    private var engine: Engine?
    func process(url: URL, page: Int, dpi: Int, method: Method, orient: Bool, keepMargins: Bool, useVision: Bool,
                 progress: @escaping @Sendable (Int, Int) -> Void) throws -> Recognition {
        try Task.checkCancellation()
        if method == .extract { return try CLI.extract(url, page: page, dpi: dpi) }
        if engine == nil {
            do { engine = try Engine(folder: modelsURL) }
            catch is CancellationError { throw CancellationError() }
            catch { throw EngineUnavailable(detail:error.localizedDescription) }
        }
        do {
            return try autoreleasepool {
                let image = try Documents.render(url, page: page, dpi: dpi)
                return try engine!.recognize(image, method: method, orient: orient, keepMargins: keepMargins, useVision: useVision, progress: progress)
            }
        } catch {
            // A cancelled or failed pipe cannot be reused for another page.
            engine = nil
            throw error
        }
    }
    func release() { engine = nil }
}

enum AuthorPanel: String, Identifiable {
    case credits, follow
    var id: String { rawValue }
}

@MainActor final class Studio: ObservableObject {
    static let shared = Studio()
    @Published var jobs = [Job]()
    @Published var selected: UUID?
    @Published var method = Method.auto
    @Published var dpi = 200
    @Published var orient = true
    @Published var refine = false
    @Published var keepMargins = false
    @Published var useVision = false
    @Published var busy = false
    @Published var exporting = false
    @Published var paused = false
    @Published var fraction = 0.0
    @Published var message = "就绪"
    @Published var issue: String?
    @Published var loading = false
    @Published var preview: CGImage?
    @Published var selectedRow: Int?
    @Published var focusToken = 0
    @Published var unicode = ""
    @Published var capturing = false
    @Published var showBoxes = true
    @Published var authorPanel: AuthorPanel?
    @Published var showLineLayer = true
    @Published var pageZoom: CGFloat = 1
    @Published var pageWidths: [Bool: CGFloat] = [:]
    let pagePair = PagePair()
    func editRow(_ row: Int) {
        showLineLayer = false
        selectedRow = row
        focusToken += 1
    }
    @Published var fontSize: CGFloat = 18
    private var runner: Task<Void,Never>?
    private let worker = Worker()
    private var renderTask: Task<Void,Never>?
    private let temp = FileManager.default.temporaryDirectory.appendingPathComponent("CheeseMac-" + UUID().uuidString)
    var locked: Bool { busy || exporting || capturing }
    var index: Int? { jobs.firstIndex { $0.id == selected } }
    var current: Job? { index.map { jobs[$0] } }
    var changes: Bool { jobs.contains(where: \.hasChanges) }
    var canExport: Bool { !locked && !(current?.done.isEmpty ?? true) }

    func select(_ id: UUID, page: Int? = nil) {
        guard let i = jobs.firstIndex(where: { $0.id == id }) else { return }
        if selected != id { pageZoom = 1 }
        selected = id
        jobs[i].page = min(jobs[i].count, max(1, page ?? jobs[i].page))
        refresh()
    }
    func refresh() {
        renderTask?.cancel()
        selectedRow = nil
        unicode = ""
        preview = nil
        loading = false
        guard let job = current else { return }
        loading = true
        let density = job.current?.dpi ?? dpi
        renderTask = Task {
            let result = await Task.detached(priority: .userInitiated) {
                Result { try Documents.render(job.url, page: job.page, dpi: density) }
            }.value
            guard !Task.isCancelled, self.selected == job.id, self.current?.page == job.page else { return }
            self.loading = false
            switch result {
            case .success(let image): self.preview = image
            case .failure(let error): self.issue = error.localizedDescription
            }
        }
    }
    func open() {
        let panel = NSOpenPanel()
        panel.title = "添加图片或 PDF"
        panel.allowedContentTypes = [.image, .pdf]
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        if panel.runModal() == .OK { add(panel.urls) }
    }
    func add(_ urls: [URL], run: Bool = false) {
        let fm = FileManager.default
        var files = [URL]()
        for item in urls where item.isFileURL {
            if (try? item.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true {
                if let enumerator = fm.enumerator(at: item, includingPropertiesForKeys: [.isRegularFileKey],
                                                  options: [.skipsHiddenFiles,.skipsPackageDescendants]) {
                    var inner = [URL]()
                    for case let file as URL in enumerator {
                        if let type = UTType(filenameExtension: file.pathExtension),
                           (type.conforms(to: .image) || type == .pdf),
                           (try? file.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true {
                            inner.append(file)
                            if inner.count + files.count >= 5000 { break }
                        }
                    }
                    files += inner.sorted { $0.path.localizedStandardCompare($1.path) == .orderedAscending }
                }
            } else { files.append(item) }
        }
        guard !files.isEmpty else { issue = "没有可导入的本地图片或 PDF。"; return }
        var first: UUID?
        var errors = [String]()
        var known = Dictionary(uniqueKeysWithValues: jobs.map { ($0.url.standardizedFileURL, $0.id) })
        for url in files.prefix(5000) {
            if let id = known[url.standardizedFileURL] { first = first ?? id; continue }
            do {
                let job = Job(url: url, count: try Documents.pageCount(url))
                known[url.standardizedFileURL] = job.id
                jobs.append(job)
                first = first ?? job.id
            } catch { errors.append(error.localizedDescription) }
        }
        if !busy, let first {
            select(first)
            message = "已载入 \(jobs.count) 个文件"
            if run { start(only: first) }
        }
        if !errors.isEmpty { issue = errors.prefix(4).joined(separator:"\n") }
    }
    func demo(layout: Bool) {
        guard !locked else { return }
        method = layout ? .layout : .auto
        let url = resources.appendingPathComponent(layout ? "LayoutSample.png" : "普通话与方言.pdf")
        if let job = jobs.first(where: { $0.url == url }) {
            select(job.id)
            start(only: job.id, redo: true)
        } else {
            add([url], run: true)
        }
    }
    func move(_ step: Int) {
        guard let j = current else { return }
        select(j.id, page: j.page+step)
    }
    func setRange(_ s: String) {
        guard let i = index else { return }
        jobs[i].selection = s
        jobs[i].error = nil
    }
    func confirm(_ title: String, _ detail: String, _ button: String) -> Bool {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.addButton(withTitle: "取消")
        alert.addButton(withTitle: button)
        return alert.runModal() == .alertSecondButtonReturn
    }
    func remove(_ id: UUID) {
        guard !locked, let i = jobs.firstIndex(where: { $0.id == id }) else { return }
        if jobs[i].hasChanges && !confirm("移除文件？", "尚未导出的校订会丢失。原文件不会改动。", "移除") { return }
        jobs.remove(at: i)
        if id == selected {
            selected = jobs.isEmpty ? nil : jobs[min(i,jobs.count-1)].id
            refresh()
        }
        message = "已移出队列"
    }
    func clear() {
        guard !locked else { return }
        guard !changes || confirm("清空队列？","尚未导出的校订会丢失。原文件不会改动。","清空") else { return }
        selected = nil; jobs.removeAll(); refresh(); message = "就绪"
        Task { await worker.release() }
    }
    func edit(_ text: String, job: UUID, page: Int) {
        guard let i = jobs.firstIndex(where: { $0.id == job }),
              var result = jobs[i].results[page], !result.text.utf8.elementsEqual(text.utf8) else { return }
        result.text = text
        result.dirty = true
        jobs[i].results[page] = result
    }
    func resetText(refined: Bool) {
        guard let job = current, let result = job.current else { return }
        if result.dirty && !confirm("替换当前页文字？", "当前页尚未导出的修改将被替换。", "替换") { return }
        let text = refined ? result.original.lines.map(Linguistics.refine).joined(separator: "\n") : result.original.text
        edit(text, job: job.id, page: job.page)
    }

    func start(only: UUID? = nil, redo: Bool = false, rerunRange: Bool = false) {
        guard !locked, !jobs.isEmpty else { return }
        let mode = method, resolution = dpi, rotate = orient, format = refine, margins = keepMargins, vision = useVision
        var plans: [(UUID,URL,Int)] = []
        do {
            for job in jobs where only == nil || only == job.id {
                let numbers = redo ? [job.page] : try Documents.pages(job.selection, count: job.count)
                for page in numbers where redo || rerunRange || job.results[page] == nil { plans.append((job.id,job.url,page)) }
            }
        } catch { issue = error.localizedDescription; return }
        if plans.isEmpty {
            if let job = current, !redo {
                if job.current != nil { start(only: job.id, redo: true) }
                else if let first = job.done.first { select(job.id, page: first) }
            }
            return
        }
        if redo, current?.current?.dirty == true && !confirm("重新识别当前页？","成功后将替换这一页的校订。","重新识别") { return }
        if rerunRange, let j = current, j.done.contains(where: { j.results[$0]?.dirty == true }),
           !confirm("重新识别所选页码？","所选范围内已校订的页面会在成功识别后被替换。","重新识别") { return }
        busy = true; paused = false; fraction = 0
        let total = plans.count
        runner = Task {
            var errors = [String]()
            var warnings = [String]()
            var count = 0, blanks = 0
            var firstSuccess: (UUID,Int)?
            let start = Date()
            defer {
                let cancelled = Task.isCancelled
                self.busy = false; self.paused = false; self.runner = nil; self.fraction = 0
                let duration = String(format: "%.1f", -start.timeIntervalSinceNow)
                self.message = (cancelled ? "已停止，保留 \(count) 页" : "完成 \(count) 页 · \(duration) 秒")
                    + (blanks > 0 ? " · \(blanks) 页未检出文字" : "")
                    + (errors.isEmpty ? "" : " · \(errors.count) 页失败")
                if !errors.isEmpty || !warnings.isEmpty { self.issue = (errors + warnings).prefix(5).joined(separator:"\n") }
                if !cancelled, let (id,number) = firstSuccess { self.select(id, page: number) }
            }
            for (offset, plan) in plans.enumerated() {
                while self.paused && !Task.isCancelled {
                    self.message = "已暂停，完成 \(count) 页"
                    try? await Task.sleep(nanoseconds: 200_000_000)
                }
                if Task.isCancelled { break }
                let (id,url,number) = plan
                guard let i = self.jobs.firstIndex(where: { $0.id == id }) else { continue }
                self.jobs[i].error = nil
                self.select(id, page: number)
                self.fraction = Double(offset)/Double(total)
                self.message = "正在处理 \(offset+1)/\(total) · 第 \(number) 页"
                do {
                    let recognition = try await worker.process(url: url, page: number, dpi: resolution, method: mode, orient: rotate, keepMargins: margins, useVision: vision) { done, lines in
                        Task { @MainActor [weak self] in
                            guard let self, self.busy, !self.paused, lines > 0 else { return }
                            self.fraction = (Double(offset) + Double(done)/Double(lines))/Double(total)
                            self.message = (mode == .layout || mode == .auto)
                                ? "第 \(offset+1)/\(total) 页 · 正在识别 \(done)%"
                                : "第 \(offset+1)/\(total) 页 · 已读 \(done)/\(lines) 行"
                        }
                    }
                    try Task.checkCancellation()
                    for note in recognition.warnings where warnings.count < 5 {
                        warnings.append("第 \(number) 页：\(note)")
                    }
                    let text = format && mode != .extract ? recognition.lines.map(Linguistics.refine).joined(separator: "\n") : recognition.text
                    let previousDPI = self.jobs[i].results[number]?.dpi ?? self.dpi
                    self.jobs[i].results[number] = FinishedPage(original: recognition, dpi: resolution, text: text)
                    if previousDPI != resolution, self.selected == id, self.current?.page == number {
                        // A rerun may use a different PDF raster size from the previous result.
                        self.refresh()
                    }
                    if text.isEmpty { blanks += 1 }
                    count += 1
                    if firstSuccess == nil { firstSuccess = (id,number) }
                 } catch is CancellationError { break }
                catch let error as EngineUnavailable {
                    self.jobs[i].error = error.localizedDescription
                    errors.append(error.localizedDescription)
                    break
                }
                catch {
                    self.jobs[i].error = error.localizedDescription
                    errors.append("\(url.lastPathComponent) 第 \(number) 页：\(error.localizedDescription)")
                }
            }
        }
    }
    func stop() { runner?.cancel(); message = "正在停止…" }
    func paste() {
        guard !locked else { return }
        let pb = NSPasteboard.general
        if let urls = pb.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly:true]) as? [URL],
           !urls.isEmpty { add(urls, run:true); return }
        guard let image = NSImage(pasteboard: pb), let data = image.tiffRepresentation,
              let png = NSBitmapImageRep(data:data)?.representation(using: .png, properties:[:]) else {
            issue = "请先复制图片，或按 ⇧⌃⌘4 框选一块屏幕到剪贴板。"; return
        }
        do {
            let path = try temporaryImage("剪贴板")
            try png.write(to:path, options:.atomic)
            if method == .extract { method = .auto }
            add([path], run:true)
        } catch { issue = error.localizedDescription }
    }
    private func temporaryImage(_ name: String) throws -> URL {
        try FileManager.default.createDirectory(at: temp, withIntermediateDirectories: true, attributes: [.posixPermissions:0o700])
        return temp.appendingPathComponent(name + "-" + UUID().uuidString.prefix(6) + ".png")
    }
    func capture() {
        guard !locked else { return }
        do {
            let path = try temporaryImage("截图")
            let process = Process()
            process.executableURL = URL(fileURLWithPath:"/usr/sbin/screencapture")
            process.arguments = ["-i","-x","-s",path.path]
            let window = NSApp.keyWindow
            capturing = true
            window?.orderOut(nil)
            process.terminationHandler = { p in
                Task { @MainActor in
                    NSApp.activate(ignoringOtherApps: true)
                    window?.makeKeyAndOrderFront(nil)
                    self.capturing = false
                    if p.terminationStatus == 0 && FileManager.default.fileExists(atPath:path.path) {
                        if self.method == .extract { self.method = .auto }
                        self.add([path], run:true)
                    } else {
                        self.message = "截图已取消或不可用，可按 ⇧⌃⌘4 框选后粘贴图片"
                    }
                }
            }
            do { try process.run() }
            catch { window?.makeKeyAndOrderFront(nil); capturing = false; throw error }
        } catch { issue = error.localizedDescription }
    }
    func cleanup() { try? FileManager.default.removeItem(at: temp) }
    func copy(all: Bool) {
        guard let j = current else { return }
        let text = all ? j.done.compactMap { j.results[$0]?.text }.joined(separator:"\n\n") : (j.current?.text ?? "")
        guard !text.isEmpty else { return }
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString(text, forType:.string)
        message = "已复制 \(text.count) 个字符"
    }

    func export(_ format: String, all: Bool = false, one: Bool = false) {
        guard !locked, let j = current else { return }
        let selectedJobs = all ? jobs : [j]
        let pages = selectedJobs.flatMap { file in
            (one ? [file.page] : file.done).compactMap { n -> (Job,Int,FinishedPage)? in
                guard let result = file.results[n] else { return nil }
                return (file,n,result)
            }
        }
        guard !pages.isEmpty else { issue = "没有已识别的页面。"; return }
        let isWord = format == "docx"
        let panel = NSSavePanel()
        panel.allowedContentTypes = [UTType(filenameExtension: format) ?? (isWord ? .data : .plainText)]
        panel.nameFieldStringValue = (all ? "合并识别结果" : j.url.deletingPathExtension().lastPathComponent + (one ? "-第\(j.page)页" : "-识别")) + "." + format
        panel.message = "将导出 \(pages.count) 页，包含当前校订。"
        if isWord {
            panel.message = "导出 \(pages.count) 页为 Word 文档，保留当前校订并嵌入排版识别出的插图。"
        } else if format == "md" && pages.contains(where: { $0.2.original.layout != nil }) {
            panel.message = "导出 \(pages.count) 页并保留版面结构。插图另存到旁边的独立文件夹。"
        }
        guard panel.runModal() == .OK, let to = panel.url else { return }
        guard isWord == (to.pathExtension.lowercased() == "docx") else {
            issue = "文件扩展名与导出格式不符。Word 文档请使用 .docx。"; return
        }
        let target = to.standardizedFileURL.resolvingSymlinksInPath()
        if jobs.contains(where: { $0.url.standardizedFileURL.resolvingSymlinksInPath() == target }) {
            issue = "不能覆盖队列里的原件，请另选文件名。"; return
        }
        let outputs = pages.map { (url: $0.0.url, page: $0.1, text: $0.2.text) }
        let layoutPages = pages.map { $0.2.original.layout }
        let resolution = pages[0].2.dpi
        let densities = pages.map { $0.2.dpi }
        let boxes = pages.map { $0.2.original.boxes }
        exporting = true; message = "正在导出 \(pages.count) 页…"
        Task {
            do {
                try await Task.detached(priority:.userInitiated) {
                    if isWord {
                        try LayoutWord.export(outputs, to: to, dpi: resolution, layouts: layoutPages, pageDPI: densities)
                    } else if ["md", "markdown"].contains(to.pathExtension.lowercased()), layoutPages.contains(where: { $0 != nil }) {
                        try LayoutMarkdown.export(outputs, to: to, dpi: resolution, layouts: layoutPages, pageDPI: densities)
                    } else {
                        try Documents.export(outputs, to: to, dpi: resolution, boxes: boxes, pageDPI: densities)
                    }
                }.value
                for (job,n,record) in pages {
                    if let i = self.jobs.firstIndex(where: { $0.id == job.id }),
                       self.jobs[i].results[n]?.text.utf8.elementsEqual(record.text.utf8) == true {
                        self.jobs[i].results[n]?.dirty = false
                    }
                }
                self.message = "已保存 \(to.lastPathComponent) · \(pages.count) 页"
            } catch { self.issue = error.localizedDescription; self.message = "导出失败" }
            self.exporting = false
        }
    }
}
