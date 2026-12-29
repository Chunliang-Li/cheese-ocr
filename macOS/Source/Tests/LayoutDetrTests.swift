// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation
import CoreGraphics

@main struct LayoutDetrTests {
    static func expectFailure<T>(_ call: () throws -> T) {
        do { _ = try call(); fatalError("Expected a validation error") }
        catch { precondition(!error.localizedDescription.isEmpty) }
    }

    static func makeImage(_ bytes: [UInt8], width: Int) -> CGImage {
        precondition(bytes.count % (width*4) == 0)
        let provider = CGDataProvider(data: Data(bytes) as CFData)!
        return CGImage(width: width, height: bytes.count/(width*4), bitsPerComponent: 8,
                       bitsPerPixel: 32, bytesPerRow: width*4, space: CGColorSpaceCreateDeviceRGB(),
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue |
                                                CGBitmapInfo.byteOrder32Big.rawValue),
                       provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
    }

    static func checkPreprocessing() throws {
        // Top left red, top right green, bottom left blue, bottom right transparent.
        let tile = makeImage([255,0,0,255, 255,0,0,255, 0,255,0,255, 0,255,0,255,
                              0,0,255,255, 0,0,255,255, 0,0,0,0, 0,0,0,0], width: 4)
        var calls = 0
        let detected = try LayoutDetr.detect(tile, model: .wired) { inputs in
            calls += 1
            precondition(inputs.count == 3)
            precondition(inputs["im_shape"]?.shape == [1,2] && inputs["im_shape"]?.data == [640,640])
            precondition(inputs["scale_factor"]?.shape == [1,2] && inputs["scale_factor"]?.data == [320,160])
            let rgb = inputs["image"]!
            let plane = 640*640
            precondition(rgb.shape == [1,3,640,640] && rgb.data.count == 3*plane)
            precondition(rgb.data.allSatisfy { $0 >= 0 && $0 <= 1 })
            func pixel(_ x: Int, _ y: Int) -> [Float] { (0..<3).map { rgb.data[$0*plane+y*640+x] } }
            precondition(pixel(0,0) == [1,0,0])
            precondition(pixel(639,0) == [0,1,0])
            precondition(pixel(0,639) == [0,0,1])
            precondition(pixel(639,639) == [1,1,1])
            return [FullTensor(shape: [1], data: [1]),
                    FullTensor(shape: [1,2,6], data: [0,0.37,1,0,3,2, 0,0.95,1,1,2,2])]
        }
        precondition(calls == 1 && detected.count == 1)
        precondition(detected[0].box == CGRect(x: 1, y: 0, width: 2, height: 2))
        precondition(detected[0].label == "cell" && detected[0].score == 0.37)
        // Each half of the 2x1 step is replicated at its outside border. At
        // x = 239 the cubic step yields 57/255; bilinear would give 63/255.
        let step = makeImage([0,0,0,255, 255,255,255,255], width: 2)
        let input = try LayoutDetr.inputs(step)["image"]!
        let sample = Int((255*input.data[239]).rounded())
        precondition(sample == 57, "unexpected cubic sample \(sample)")
    }

    static func checkLayout() throws {
        let boxes = FullTensor(shape: [9,6], data: [
            1, 0.99, -20,-30,1250,1700,  // page-sized image region, suppressed
            2, 0.90, 100,140,840,900,    // text
            2, 0.80, 102,146,840,901,    // same-class duplicate
            8, 0.78, 100,140,840,900,    // different label but near-identical
            7, 0.73, 356,440,677,520,    // formula within text must survive
            11,0.72,-2,18,1220,110,      // out-of-bounds title
            8, 0.50, 300,1000,900,1120,  // threshold is strict
            -1,1,0,0,5,5,                // sentinel
            23,1,0,0,6,6                 // out of vocabulary
        ])
        let results = try LayoutDetr.decode([boxes, FullTensor(shape: [1], data: [9])],
                                            width: 1200, height: 1600, model: .layout)
        precondition(results.map(\.label) == ["text", "formula", "doc_title"])
        precondition(results[0].box == CGRect(x: 100,y: 140,width: 740,height: 760))
        precondition(results[2].box == CGRect(x: 0,y: 18,width: 1200,height: 92))
        let single = FullTensor(shape: [1,6], data: [1,0.6,0,0,1200,1600])
        let singleResult = try LayoutDetr.decode([single], width: 1200, height: 1600, model: .layout)
        precondition(singleResult.first?.label == "image")
        let labels = LayoutDetr.Model.layout.labels
        precondition(labels.count == 23 && labels[8] == "table" && labels[22] == "aside_text")
    }

    static func checkTable() throws {
        let boxes = FullTensor(shape: [5,6], data: [
            0,0.36,0,0,31,25,    // overlaps the stronger box
            0,0.40,2,0,31,25,
            0,0.31,31,0,65,25,
            0,0.30,66,0,90,25,    // threshold is strict
            1,0.95,42,28,62,49    // non-cell class
        ])
        for mode: LayoutDetr.Model in [.wired,.wireless] {
            let result = try LayoutDetr.decode([boxes], width: 100,height: 50, model: mode)
            precondition(result.map(\.score) == [0.4,0.31])
            precondition(result.allSatisfy { $0.label == "cell" && $0.classID == 0 })
            let filtered = try LayoutDetr.decode([boxes], width: 100,height: 50, model: mode,threshold: 0.35)
            precondition(filtered.count == 1)
        }
    }

    static func checkMalformed() throws {
        let box = FullTensor(shape: [1,6], data: [2,0.92,2,3,90,98])
        func read(_ outputs: [FullTensor]) throws -> [LayoutDetr.Detection] {
            try LayoutDetr.decode(outputs,width: 100,height: 100,model: .layout)
        }
        expectFailure { try read([]) }
        expectFailure { try read([FullTensor(shape: [2,6], data: box.data)]) }
        expectFailure { try read([FullTensor(shape: [1,5], data: box.data)]) }
        expectFailure { try read([box,FullTensor(shape: [1], data: [2])]) }
        expectFailure { try read([box,FullTensor(shape: [1], data: [Float.nan])]) }
        let empty = try read([FullTensor(shape: [0,6], data: [])])
        precondition(empty.isEmpty)
        let invalid = try read([FullTensor(shape: [4,6], data: [
            0,0.9, 2,4,2,6, 0,.nan,1,2,3,4, 0,0.7,-1,0,.infinity,9, 0,0.6,-10,-10,-1,-1])])
        precondition(invalid.isEmpty)
    }

    static func main() throws {
        try checkPreprocessing()
        try checkLayout()
        try checkTable()
        try checkMalformed()
        print("LayoutDetr tests passed (preprocessing and detector decoding with mock output tensors)")
    }
}
