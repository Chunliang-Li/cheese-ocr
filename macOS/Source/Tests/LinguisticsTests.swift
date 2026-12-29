// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
import Foundation

@main
enum LinguisticsTests {
    static func main() {
        let examples: [(String, String)] = [
            ("[ma55 ma21 ma0]", "[ma⁵⁵ ma²¹ ma⁰]"),
            ("［pai：］ /a:/ /ˈwɜ:rd/", "［paiː］ /aː/ /ˈwɜːrd/"),
            ("t͡ɕʰiɑŋ55 ə：35 ɯ̃:51 n̩214", "t͡ɕʰiɑŋ⁵⁵ əː³⁵ ɯ̃ː⁵¹ n̩²¹⁴"),
            ("ɕi35kʰau55", "ɕi³⁵kʰau⁵⁵"),
            ("ɑ: tʂʰɤ˥˩", "ɑ: tʂʰɤ˥˩"), // ambiguous outside delimiters
            ("ə:", "əː"),
            ("（12）tɕʰi：55，pa⁵⁵？", "(12) tɕʰiː⁵⁵, pa⁵⁵?"),
            ("1．ŋa35", "1. ŋa³⁵"),
            ("🧀方言：[ĩ:35]；第 5 页", "🧀方言：[ĩː³⁵]；第 5 页")
        ]
        let untouched = [
            "", "   ", "n̩ ᵐb ã̀ ā ꜜŋ̊ t͜sʰ kʷa˥˩ ã̰ ǀ ɬ ɚː ɝˑ ʔ ɯ̯",
            "ɕi¹² ɤ₁₂ ma˧˥", "北京：2026 年 12 月 28 日 21:05。",
            "第（1）项，汉语 123？  3.1415", "（1）Title: itemA2",
            "联络：http://test.org/a1/2026  HTTPS://EXAMPLE.COM",
            "U+0259  1:15 v1.2.3  CO2 H2O [H2O] [1] [10:15] [A1]",
            "ə：表示央元音；ɯ: unrounded vowel", "ɤ:2025 ŋa1234 tɕʰi67 ɕi4⁵5", "x²，y³？",
            "a\u{301} a\u{308}\u{301} ³ /əː/ ē é e\u{301} 가 𠀀 "
        ]
        let tests = examples + untouched.map { ($0, $0) }
        for (line, expected) in tests {
            let refined = Linguistics.refine(line)
            precondition(refined.utf8.elementsEqual(expected.utf8), "\(line) => \(refined), expected \(expected)")
            precondition(Linguistics.refine(refined).utf8.elementsEqual(refined.utf8), "Non-idempotent: \(line)")
        }
        print("Linguistics tests passed: \(tests.count) UTF-8 and idempotence checks")
    }
}
