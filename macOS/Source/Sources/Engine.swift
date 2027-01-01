// SPDX-License-Identifier: AGPL-3.0-only
// 2027-01-01: share the isolated cheeseocrV1.1 CPU reader between the GUI and CLI.
import Foundation
import CoreGraphics
import Darwin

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
    var warnings = [String]()
    var text: String { lines.joined(separator: "\n") }
}

private struct CPUResponse: Decodable {
    let error, model: String?
    let sessions: Int?
    let lines, warnings: [String]?
    let boxes, hints: [[Int]]?
}

// A single owner serializes all requests (Studio.Worker actor or the synchronous CLI).
// Only pixels and options cross the pipe, never file paths. No shell is involved.
private final class CPUProcess {
    private let child = Process()
    private let input = Pipe()
    private let output = Pipe()

    init(folder: URL) throws {
        let contents = folder.deletingLastPathComponent().deletingLastPathComponent()
        let url = contents.appendingPathComponent("Helpers/cheese-cpu")
        guard FileManager.default.isExecutableFile(atPath: url.path) else {
            throw OCRProblem("找不到 CPU 识别程序，请检查构建结果。")
        }
        child.executableURL = url
        child.currentDirectoryURL = contents
        child.standardInput = input
        child.standardOutput = output
        child.standardError = FileHandle.nullDevice
        child.environment = ["PATH":"/usr/bin:/bin:/usr/sbin:/sbin", "HOME":NSHomeDirectory(),
                             "TMPDIR":NSTemporaryDirectory(), "LANG":"en_US.UTF-8",
                             "PYTHONNOUSERSITE":"1", "PYTHONDONTWRITEBYTECODE":"1",
                             "OMP_NUM_THREADS":"1", "OPENBLAS_NUM_THREADS":"1"]
        try child.run()
        // A terminated helper must report an error rather than signal the GUI.
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        let hello = try response()
        guard hello.model == "cheeseocrV1.1", hello.sessions == 22 else {
            throw OCRProblem("模型名称或 CPU 会话数量不匹配。")
        }
    }

    deinit {
        try? input.fileHandleForWriting.close()
        try? output.fileHandleForReading.close()
        if child.isRunning { child.terminate() }
    }

    private func receive(_ size: Int) throws -> Data {
        var data = Data()
        let deadline = ProcessInfo.processInfo.systemUptime + 600
        let file = output.fileHandleForReading
        while data.count < size {
            if Task.isCancelled || ProcessInfo.processInfo.systemUptime >= deadline {
                if child.isRunning { child.terminate() }
                try Task.checkCancellation()
                throw OCRProblem("CPU 识别超时，请重试或降低 DPI。")
            }
            // Poll permits cancellation during long model loads and whole-page analysis.
            var fd = pollfd(fd: file.fileDescriptor, events: Int16(POLLIN), revents: 0)
            let ready = poll(&fd, 1, 200)
            if ready == 0 || (ready < 0 && errno == EINTR) { continue }
            guard ready > 0, let chunk = try file.read(upToCount: size - data.count), !chunk.isEmpty else {
                throw OCRProblem("CPU 子进程退出，请确认模型资源完整并重新启动。")
            }
            data.append(chunk)
        }
        return data
    }

    private func response() throws -> CPUResponse {
        let header = try receive(4)
        let n = header.reduce(0) { ($0 << 8) | Int($1) }
        guard n > 0 && n <= 32 * 1024 * 1024 else { throw OCRProblem("CPU 返回长度无效。") }
        let reply = try JSONDecoder().decode(CPUResponse.self, from: receive(n))
        if let message = reply.error { throw OCRProblem(message) }
        return reply
    }

    private func pixels(_ image: CGImage) throws -> Data {
        let w = image.width, h = image.height
        guard w > 0, h > 0, max(w,h) <= 8192, w*h <= 18_050_000 else {
            throw OCRProblem("图像尺寸超限，请降低 DPI。")
        }
        var data = Data(count: 4*w*h)
        try data.withUnsafeMutableBytes { (buf: UnsafeMutableRawBufferPointer) in
            let flags = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.noneSkipLast.rawValue
            guard let ctx = CGContext(data:buf.baseAddress, width:w, height:h, bitsPerComponent:8,
                                      bytesPerRow:w*4, space:CGColorSpaceCreateDeviceRGB(), bitmapInfo:flags) else {
                throw OCRProblem("无法准备识别像素。")
            }
            let frame = CGRect(x:0, y:0, width:w, height:h)
            ctx.setFillColor(gray:1, alpha:1)
            ctx.fill(frame)
            ctx.draw(image, in:frame)
        }
        return data
    }

    func run(_ op: String, images: [CGImage], orient: Bool) throws -> CPUResponse {
        guard child.isRunning, (1...8).contains(images.count) else { throw OCRProblem("CPU 未就绪。") }
        try Task.checkCancellation()
        let fields: [String:Any] = ["op":op, "orient":orient, "sizes":images.map { [$0.width,$0.height] }]
        let header = try JSONSerialization.data(withJSONObject:fields)
        var length = UInt32(header.count).bigEndian
        let file = input.fileHandleForWriting
        do {
            try file.write(contentsOf: withUnsafeBytes(of: &length) { Data($0) })
            try file.write(contentsOf:header)
            for image in images { try file.write(contentsOf:pixels(image)) }
            return try response()
        } catch {
            if child.isRunning { child.terminate() }
            throw error
        }
    }
}

final class Engine {
    private let cpu: CPUProcess
    init(folder: URL) throws { cpu = try CPUProcess(folder:folder) }

    private func read(_ images: [CGImage], orient: Bool) throws -> [String] {
        let reply = try cpu.run("lines", images:images, orient:orient)
        guard let values = reply.lines, values.count == images.count else {
            throw OCRProblem("CPU 返回行数不一致。")
        }
        return values
    }

    private func detail(_ rows: [[Int]], image: CGImage) throws -> LayoutInference {
        guard rows.count <= 16384 else { throw OCRProblem("版面结构过于复杂。") }
        var result = LayoutInference()
        result.models = ["cheeseocrV1.1", "lightweight-layout"]
        var cells = [Int:Int]()
        for row in rows where row.count == 10 && row[4] == 3 { cells[row[5], default:0] += 1 }
        for row in rows {
            guard row.count == 10, row.allSatisfy({ Int32(exactly:$0) != nil }),
                  [3,14,16,20,21].contains(row[4]), row[8] > 0, row[9] > 0 else {
                throw OCRProblem("版面提示格式无效。")
            }
            let rect = layoutBox(layoutRect(Array(row.prefix(4))),image)
            let h = CLHint(box:rect,kind:Int32(row[4]),group:Int32(row[5]),row:Int32(row[6]),
                           col:Int32(row[7]),rs:Int32(row[8]),cs:Int32(row[9]))
            result.hints.append(h)
            if row[4] == 20 || row[4] == 21 {
                let n = cells[row[5]] ?? 0
                result.tables.append(ModelTable(group:row[5],wired:row[4] == 20,classificationScore:nil,
                    detectedCells:n,rows:row[8],cols:row[9],predictedCells:n))
            }
        }
        return result
    }

    func recognize(_ image: CGImage, method: Method, orient: Bool = true,
                   keepMargins: Bool = false, useVision: Bool = false,
                   progress: (Int,Int) -> Void = {_,_ in}) throws -> Recognition {
        if method == .auto || method == .layout {
            progress(0,100)
            let reply = try cpu.run(method == .layout ? "layout" : "page",images:[image],orient:orient)
            guard let lines = reply.lines, let boxes = reply.boxes, lines.count == boxes.count,
                  boxes.allSatisfy({ $0.count == 4 }) else { throw OCRProblem("CPU 行框不匹配。") }
            let raw = Recognition(lines:lines,boxes:boxes.map(layoutRect),warnings:reply.warnings ?? [])
            if method == .auto { progress(100,100); return raw }
            let analysis = try detail(reply.hints ?? [], image:image)
            progress(80,100)
            var result = try LayoutEngine.process(image,raw:raw,keepMargins:keepMargins,useVision:useVision,
                provider:{ _ in analysis },progress:{ done,total in progress(80 + 20*done/max(1,total),100) }) { jobs in
                    try self.read(jobs,orient:false)
                }
            result.warnings = raw.warnings
            progress(100,100)
            return result
        }
        let full = CGRect(x:0,y:0,width:image.width,height:image.height)
        let boxes = method == .line ? [full] : LineFinder.boxes(in:image,columns:method == .two ? 2 : 1)
        var result = Recognition(lines:[],boxes:[])
        for start in stride(from:0,to:boxes.count,by:8) {
            let end = min(start+8,boxes.count)
            let crops = try boxes[start..<end].map { box -> CGImage in
                guard let part = image.cropping(to:box) else { throw OCRProblem("无法裁切文字行。") }
                return part
            }
            let lines = try read(crops,orient:orient && method != .line)
            for (box,line) in zip(boxes[start..<end],lines) where !line.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {
                result.lines.append(line)
                result.boxes.append(box)
            }
            progress(end,boxes.count)
        }
        return result
    }
}
