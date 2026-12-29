// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
// Compile this test with FullTensor.swift and LayoutSlanet.swift only.
// Optional argument: PaddleModels folder, to check the shipped vocabularies.
import Foundation
import CoreGraphics

@main
enum SlanetTests {
    private static func expectFailure<T>(_ evaluate: @autoclosure () throws -> T) {
        do {
            _ = try evaluate()
            fatalError("Expected malformed output to be rejected")
        } catch is LayoutSlanet.Failure {
            return
        } catch {
            fatalError("Unexpected error: \(error)")
        }
    }

    private static func near(_ x: Float, _ y: Float) {
        precondition(abs(x-y) < 0.00001, "\(x) != \(y)")
    }

    // Wide crop: center is red on top and blue on the bottom. Both far
    // edges are green and should disappear from the classifier center crop.
    private static func sample() -> CGImage {
        var bytes = [UInt8]()
        for y in 0..<32 {
            for x in 0..<96 {
                if x < 20 || x >= 76 { bytes += [0,255,0,255] }
                else { bytes += y < 16 ? [255,0,0,255] : [0,0,255,255] }
            }
        }
        return CGImage(width: 96, height: 32, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: 384,
                       space: CGColorSpace(name: CGColorSpace.sRGB)!,
                       bitmapInfo: CGBitmapInfo(rawValue: CGBitmapInfo.byteOrder32Big.rawValue |
                            CGImageAlphaInfo.premultipliedLast.rawValue),
                       provider: CGDataProvider(data: Data(bytes) as CFData)!,
                       decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
    }

    private static func distributions(_ ids: [Int]) -> FullTensor {
        var data = [Float](repeating: 0, count: ids.count*50)
        for (i,id) in ids.enumerated() {
            data[i*50+id] = 0.875
            data[i*50+(id+1)%50] = 0.125
        }
        return FullTensor(shape: [1,ids.count,50], data: data)
    }

    private static func grid(_ ids: [Int]) throws -> LayoutSlanet.Grid {
        try LayoutSlanet.decode([distributions(ids)], width: 96, height: 32, wired: false)
    }

    private static func verifyVocabulary(_ root: URL) throws {
        for model in ["SLANeXt_wired", "SLANeXt_wireless"] {
            let source = try String(contentsOf: root.appendingPathComponent(model + "/inference.yml"),
                                    encoding: .utf8)
            let terms = source.components(separatedBy: "character_dict:")[1].components(separatedBy: "\n")
                .filter { $0.hasPrefix("  - ") }
                .map { String($0.dropFirst(4)).trimmingCharacters(in: CharacterSet(charactersIn: "'\r")) }
                .filter { $0 != "<td>" }
            precondition(["sos"] + terms + ["<td></td>", "eos"] == LayoutSlanet.vocabulary)
            precondition(source.contains("img_mode: BGR") && source.contains("max_len: 512"))
        }
        let classifier = try String(contentsOf: root.appendingPathComponent("PP-LCNet_x1_0_table_cls/inference.yml"),
                                    encoding: .utf8)
        precondition(classifier.contains("- wired_table\n    - wireless_table"))
        precondition(classifier.contains("resize_short: 256") && classifier.contains("size: 224"))
        print("Checked all 50 classes against wired and wireless YAML files and classifier labels.")
    }

    static func main() throws {
        if CommandLine.arguments.count == 2 {
            try verifyVocabulary(URL(fileURLWithPath: CommandLine.arguments[1]))
        }
        let image = sample()
        let result = try LayoutSlanet.classify(image) { inputs in
            let x = inputs["x"]!
            precondition(inputs.count == 1 && x.shape == [1,3,224,224] && x.data.count == 3*224*224)
            near(x.data[0], (1-0.485)/0.229)
            near(x.data[224*224], -0.456/0.224)
            near(x.data[2*224*224], -0.406/0.225)
            near(x.data.last!, (1-0.406)/0.225)
            return [FullTensor(shape: [1,2], data: [0.9,0.1])]
        }
        precondition(result.wired && result.score == 0.9)
        let wireless = try LayoutSlanet.classify(image) { _ in [FullTensor(shape: [1,2], data: [0.2,0.8])] }
        precondition(!wireless.wired && wireless.score == 0.8)
        expectFailure(try LayoutSlanet.classify(image) { _ in [FullTensor(shape:[1,2], data:[.nan,0])] })

        // <thead><tr><td rowspan="2" colspan="2"></td><td></td></tr></thead>
        // <tbody><tr><td></td></tr><tr><td></td><td></td><td></td></tr></tbody>
        let ids = [0,1,5,7,29,10,8,9,48,6,2,3,5,48,6,5,48,48,48,6,4,49,7]
        let parsed = try LayoutSlanet.structure(image, wired: true) { values in
            let x = values["x"]!
            let area = 512*512
            precondition(values.count == 1 && x.shape == [1,3,512,512] && x.data.count == 3*area)
            near(x.data[256], -0.485/0.229) // red becomes channel 2 in BGR
            near(x.data[2*area+256], (1-0.406)/0.225)
            near(x.data[area], (1-0.456)/0.224)
            near(x.data[170*512+256], (1-0.485)/0.229)
            for ch in 0...2 { near(x.data[ch*area+171*512+256], 0) }
            var vertices = [Float](repeating: 0, count: ids.count*8)
            vertices.replaceSubrange(24..<32, with: [0,0,0.5,0,0.5,0.25,0,0.25])
            vertices.replaceSubrange(64..<72, with: [0.5,0,1,0,1,0.125,0.5,0.125])
            vertices.replaceSubrange(104..<112, with: [0.5,0.125,1.03,0.125,1,0.45,0.5,0.45])
            return [distributions(ids),FullTensor(shape:[1,ids.count,8],data:vertices)]
        }
        precondition(parsed.rows == 3 && parsed.cols == 3 && parsed.wired && parsed.cells.count == 6)
        near(parsed.score, 0.875)
        let first = parsed.cells[0]
        precondition(first.row == 0 && first.col == 0 && first.rs == 2 && first.cs == 2)
        precondition(first.box == CGRect(x:0,y:0,width:48,height:24))
        precondition(parsed.cells[1].box == CGRect(x:48,y:0,width:48,height:12))
        precondition(parsed.cells[2].row == 1 && parsed.cells[2].col == 2)
        precondition(parsed.cells[2].box == CGRect(x:48,y:12,width:48,height:20))
        precondition(parsed.cells.suffix(3).map(\.col) == [0,1,2] && parsed.cells.last?.box == nil)
        let span = try grid([5,7,10,29,8,9,6,5,6,49])
        precondition(span.rows == 2 && span.cols == 2 && span.cells.count == 1 && !span.wired)
        let wide = try grid([5,7,28,8,9,6,49])
        precondition(wide.cols == 20)
        let tall = try grid([5,7,47,8,9,6] + Array(repeating: [5,6],count:19).flatMap { $0 } + [49])
        precondition(tall.rows == 20 && tall.cols == 1)

        for bad in [[0,49], [5,6], [5,48,49], [5,7,10,8,6], [5,7,10,11,8,9,6],
                    [5,48,6,5,48,48,6], [5,7,29,8,9,6], [5,48,48,6,5,48,6],
                    [5,48,7,29,8,9,6,5,7,10,8,9,6], [48,48,49]] {
            expectFailure(try grid(bad))
        }
        expectFailure(try grid([5] + [Int](repeating:48,count:129) + [6,49]))
        expectFailure(try grid([Int](repeating:0,count:502)))
        var invalid = distributions([5,48,6,49])
        invalid.data[3] = .infinity
        expectFailure(try LayoutSlanet.decode([invalid], width: 100, height: 100, wired: true))
        invalid.shape = [1,Int.max,50]
        expectFailure(try LayoutSlanet.decode([invalid], width: 100, height: 100, wired: true))
        expectFailure(try LayoutSlanet.decode([distributions([5,48,6,49]), FullTensor(shape:[1,1,8],data:[])],
                                             width: 100, height: 100, wired: true))
        print("SlanetTests passed: injected classification, RGB/BGR, crop, padding, polygons, spans and invalid grids.")
    }
}
