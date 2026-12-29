// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CryptoKit
final class FullSession {
    private let handle: UnsafeMutableRawPointer
    let name: String

    init(folder: URL, name: String, check: Bool = true) throws {
        self.name = name
        let url = folder.appendingPathComponent(name+".onnx")
        if check {
            let manifest = try Data(contentsOf: folder.appendingPathComponent("checksums.json"))
            let expected = try JSONDecoder().decode([String:String].self, from: manifest)
            let f = try FileHandle(forReadingFrom: url)
            defer { try? f.close() }
            var digest = SHA256()
            while let chunk = try f.read(upToCount: 1024*1024), !chunk.isEmpty {
                try Task.checkCancellation()
                digest.update(data: chunk)
            }
            guard expected[name] == digest.finalize().map({String(format: "%02x", $0)}).joined() else {
                throw OCRProblem("模型 \(name) 校验失败，请重新解压完整应用。")
            }
        }
        let threads = Int32(min(4,max(1,ProcessInfo.processInfo.activeProcessorCount / 2)))
        var error = [CChar](repeating: 0, count: 2048)
        guard let value = cheese_layout_open(url.path, threads, &error) else {
            throw OCRProblem("无法加载 \(name)。\(String(cString:error))")
        }
        handle = value
    }
    deinit { cheese_layout_close(handle) }
    func run(_ inputs: [String:FullTensor]) throws -> [FullTensor] {
        try Task.checkCancellation()
        var names = [CChar](), dims = [Int64](), pixels = [Float]()
        pixels.reserveCapacity(inputs.values.reduce(0){ $0 + $1.data.count })
        for key in inputs.keys.sorted() {
            guard let t = inputs[key] else { continue }
            names += key.utf8CString
            dims.append(Int64(t.shape.count))
            dims += t.shape.map(Int64.init)
            pixels += t.data
        }
        var error = [CChar](repeating: 0, count: 2048)
        var count: Int32 = 0
        guard let output = cheese_layout_run(handle, names, Int32(names.count), pixels, Int64(pixels.count),
                        dims, Int32(dims.count), Int32(inputs.count), &count, &error) else {
            throw OCRProblem("\(name) 推理失败。\(String(cString:error))")
        }
        defer { cheese_layout_release(output) }
        try Task.checkCancellation()
        return try (0..<count).map { idx in
            var view = FullOutputView()
            guard cheese_layout_result(output,idx,&view) == 1 else { throw OCRProblem("无法读取 \(name) 输出。") }
            let rank = Int(view.rank)
            let shape = withUnsafeBytes(of: &view.dims) { a in a.bindMemory(to:Int64.self).prefix(rank).map(Int.init) }
            let values = Array(UnsafeBufferPointer(start:view.data,count:Int(view.size)))
            return FullTensor(shape:shape,data:values)
        }
    }
}
