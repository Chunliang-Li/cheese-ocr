// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
// Swift adaptation, 2026-12-28. Chunliang-Li/cheese-ocr, app/engine/typeset09.py
// (printed example numbers and punctuation). Unlike that optional formatter, this
// preserves spacing and folios outside examples. The contextual length/tone rules
// are Mac heuristics inspired by the README, not part of the CTC decoder.
// Always retain the original prediction. Never normalize or decompose it.
import Foundation

enum Linguistics {
    private typealias Scalar = Unicode.Scalar
    private static let superscript = Array("⁰¹²³⁴⁵".unicodeScalars)
    private static let toneSigns = Set("⁰¹²³⁴⁵⁶⁷⁸⁹˥˦˧˨˩".unicodeScalars)
    private static let vowels = Set("aeiouyæœøɐɑɒɔɘəɚɛɜɝɞɤɨɪɯɵɶʉʊʌʏɿʅᵻᵿ".unicodeScalars)
    private static let additionalIPA = Set("æœøðŋħβθχɡᵐᵑᵊᵝˈˌːˑʰʲʷˠˤ˞\u{361}\u{35C}\u{329}\u{32F}\u{325}\u{32C}".unicodeScalars)
    private static func isIPA(_ s: Scalar) -> Bool {
        (0x0250...0x02AF).contains(s.value) || additionalIPA.contains(s) || toneSigns.contains(s)
    }

    private static func isDigit(_ s: Scalar) -> Bool { (48...57).contains(s.value) }
    private static func isMark(_ s: Scalar) -> Bool {
        s.properties.generalCategory == .nonspacingMark
    }
    private static func isPart(_ s: Scalar) -> Bool {
        (65...90).contains(s.value) || (97...122).contains(s.value) ||
        (0xC0...0x02FF).contains(s.value) || isIPA(s) || isMark(s) ||
        isDigit(s) || s == ":" || s == "："
    }

    /// Restrict ambiguous ASCII forms to delimited transcriptions. A pair of
    /// slashes embedded in a URL or path must not create phonetic context.
    private static let transcriptions = try! NSRegularExpression(
        pattern: #"\[[^\[\]\r\n]+\]|［[^［］\r\n]+］|(?<![a-zA-Z0-9:/])/[^/\r\n]+/(?![a-zA-Z0-9/])"#)
    private static let onset = #"[a-zA-Z\u00c0-\u02ff]"#
    private static let formRules: [(String, String)] = [
        (#"^[（(]([0-9]{1,3})[）)] *"# + "(?=" + onset + ")", "($1) "),
        (#"^([0-9]{1,2})． *"# + "(?=" + onset + ")", "$1. "),
        ("(?<=[⁰¹²³⁴⁵⁶⁷⁸⁹˥˦˧˨˩])？", "?"),
        ("(?<=[⁰¹²³⁴⁵⁶⁷⁸⁹˥˦˧˨˩])， *(?=" + onset + ")", ", ")
    ]

    static func refine(_ line: String) -> String {
        var text = Array(line.unicodeScalars)
        guard !text.isEmpty else { return line }
        var delimited = [Bool](repeating: false, count: text.count)
        for match in transcriptions.matches(in: line, range: NSRange(line.startIndex..., in: line)) {
            guard let range = Range(match.range, in: line) else { continue }
            let start = line.unicodeScalars.distance(from: line.startIndex, to: range.lowerBound)
            let end = start + line[range].unicodeScalars.count
            for i in start..<end { delimited[i] = true }
        }
        var marked = false
        var i = 0
        while i < text.count {
            guard isPart(text[i]) else { i += 1; continue }
            let start = i
            while i < text.count && isPart(text[i]) { i += 1 }
            let token = text[start..<i]
            guard delimited[start] || token.contains(where: isIPA),
                  !token.contains(where: { (65...90).contains($0.value) }) else { continue }
            if delimited[start] || token.contains(where: { isIPA($0) && !toneSigns.contains($0) }) {
                marked = true
            }
            var j = start
            var nucleus = false
            while j < i {
                let s = text[j]
                if isDigit(s) {
                    let first = j
                    while j < i && isDigit(text[j]) { j += 1 }
                    let digits = text[first..<j]
                    // Up to three Chao pitch targets, or neutral tone 0.
                    guard nucleus, digits.count <= 3,
                          digits.allSatisfy({ (49...53).contains($0.value) }) || (digits.count == 1 && s == "0"),
                          j == i || (97...122).contains(text[j].value) || isIPA(text[j]),
                          !toneSigns.contains(text[first - 1]),
                          j == i || !toneSigns.contains(text[j]) else { continue }
                    if first >= start + 2 && (text[first - 1] == ":" || text[first - 1] == "：") {
                        text[first - 1] = "ː"
                    }
                    for k in first..<j { text[k] = superscript[Int(text[k].value - 48)] }
                    nucleus = false
                    continue
                }
                if vowels.contains(s) || s == "\u{329}" { nucleus = true }
                if (s == ":" || s == "：") && j > start {
                    var previous = j - 1
                    while previous > start && isMark(text[previous]) { previous -= 1 }
                    let nextIsSpeech = j + 1 < i && (isIPA(text[j+1]) || (97...122).contains(text[j+1].value))
                    if (vowels.contains(text[previous]) || text[j-1] == "\u{329}") &&
                        (nextIsSpeech || (j+1 == i && (delimited[start] || i == text.count))) {
                        text[j] = "ː"
                    }
                }
                j += 1
            }
        }
        let result = String(String.UnicodeScalarView(text))
        guard marked, text.lazy.filter({ toneSigns.contains($0) }).prefix(2).count == 2 else { return result }
        return formRules.reduce(result) { value, rule in
            value.replacingOccurrences(of: rule.0, with: rule.1, options: .regularExpression)
        }
    }
}
