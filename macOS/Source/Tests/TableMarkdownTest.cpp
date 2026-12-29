// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
#include "../Sources/TableMarkdown.hpp"

#include <cassert>
#include <climits>
#include <iostream>

using cheese::Cell;
using cheese::markdownTable;
using Cells=std::vector<Cell>;
using Texts=std::vector<std::string>;

int main() {
    const Cells plain={{{},1,0},{{},0,0},{{},1,1},{{},0,1}}; // out of order
    const Texts words={"字形","读音","娘","n̩ t͡ɕʰiɑŋ⁵⁵ ɯ̃ː ˧˥ ǀ ǁ 𠀀"};
    assert(markdownTable(2,2,plain,words)==
        "| 字形 | 读音 |\n| --- | --- |\n| 娘 | n̩ t͡ɕʰiɑŋ⁵⁵ ɯ̃ː ˧˥ ǀ ǁ 𠀀 |");
    assert(markdownTable(1,1,{{{},0,0}},{""})=="|  |\n| --- |");
    assert(markdownTable(1,1,{{{},0,0}},{"http://a.b www.a.b a@b.c a: 5.5"})==
        "| http\\://a.b www\\.a.b a\\@b.c a: 5.5 |\n| --- |");
    const Texts syntax={"IPA\\|方言","<b>&\"'","[a]*_~$\x60","a\r\nb\nc\rd\t e "};
    assert(markdownTable(2,2,plain,syntax)==
        "| IPA\\\\\\|方言 | &lt;b&gt;&amp;&quot;&#39; |\n| --- | --- |\n"
        "| \\[a\\]\\*\\_\\~\\$\\\x60 | a<br>b<br>c<br>d&#9; e&#32; |");

    const Cells spans={{{},1,2},{{},0,2},{{},0,0,2,2},{{},2,0},{{},2,1,1,2}};
    Texts data={"音标", "", "韵母", "", "", "ãː", "调值", "⁵⁵", ""};
    assert(markdownTable(3,3,spans,data)==
        "<table>\n<tr><th rowspan=\"2\" colspan=\"2\">音标</th><th>韵母</th></tr>\n"
        "<tr><td>ãː</td></tr>\n<tr><td>调值</td><td colspan=\"2\">⁵⁵</td></tr>\n</table>");
    data[0]="</th><script>alert(1)</script>|\\[]*_\na&amp;";
    const auto escaped=markdownTable(3,3,spans,data);
    assert(escaped.find("<script>")==std::string::npos);
    assert(escaped.find("&lt;/th&gt;&lt;script&gt;alert(1)&lt;/script&gt;&#124;&#92;"
                        "&#91;&#93;&#42;&#95;<br>a&amp;amp;")!=std::string::npos);
    data[0]="音标";
    data[1]="新增|1"; data[3]="增\\2"; data[4]="增3"; data[8]="末列";
    assert(markdownTable(3,3,spans,data)==
        "| 音标 | 新增\\|1 | 韵母 |\n| --- | --- | --- |\n"
        "| 增\\\\2 | 增3 | ãː |\n| 调值 | ⁵⁵ | 末列 |");

    assert(markdownTable(0,2,{},{}).empty());
    assert(markdownTable(2,-1,plain,words).empty());
    assert(markdownTable(INT_MAX,INT_MAX,plain,words).empty());
    assert(markdownTable(2,2,{},words).empty());
    assert(markdownTable(2,2,plain,{}).empty());
    assert(markdownTable(2,2,plain,Texts(5)).empty());
    assert(markdownTable(2,2,plain,{std::string("a\0b",3),"","",""}).empty());
    Cells missing=plain;
    missing.pop_back();
    assert(markdownTable(2,2,missing,words).empty());
    for (auto bad:Cells{{{},0,1},{{},-1,0},{{},0,-1},{{},2,1},{{},0,2},
                        {{},0,0,0,1},{{},0,0,1,0},{{},0,0,1,-1},{{},0,0,-1,1},
                        {{},0,0,1,2},{{},1,0,2,1},{{},1,0,1,INT_MAX},{{},1,0,INT_MAX,1}}) {
        Cells broken=plain;
        broken[0]=bad;
        assert(markdownTable(2,2,broken,words).empty());
    }
    // Covered positions with edits cannot turn an invalid grid into a valid one.
    Cells overlapping=spans;
    overlapping.push_back({{},1,1});
    assert(markdownTable(3,3,overlapping,data).empty());
    std::cout<<"TableMarkdownTest: UTF-8, GFM pipe syntax, HTML spans, edits and invalid grids passed\n";
}
