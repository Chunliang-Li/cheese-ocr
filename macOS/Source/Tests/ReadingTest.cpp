// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
#include "../Sources/Reading.hpp"
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <random>
using namespace cheese;

static Block row(Rect box, int id, std::string label="", Kind kind=Kind::text) {
    return {box,kind,id,label};
}

static void verify(std::vector<Block> input, std::vector<Kind> kinds, int w=1200, int h=1600) {
    assert(kinds.size()==input.size());
    std::mt19937 random(501);
    for (int repeat=0;repeat<6;++repeat) {
        auto blocks=input;
        std::shuffle(blocks.begin(),blocks.end(),random);
        Page p{w,h,nullptr,{}};
        for (auto& b:blocks) if (!reading::media(b.kind)) p.lines.push_back(b.box);
        auto order=orderBlocks(p,blocks);
        assert(order.size()==blocks.size());
        for (int i=0;i<int(order.size());++i) {
            const auto& b=blocks.at(order[i]);
            if (b.source!=i || b.kind!=kinds[i]) {
                std::cerr<<"Expected block "<<i<<" of kind "<<int(kinds[i])
                         <<", got "<<b.source<<" ("<<b.text<<") of kind "<<int(b.kind)<<'\n';
                for (int j:order) std::cerr<<blocks[j].source<<' ';
                std::cerr<<'\n';
                std::abort();
            }
            assert(b.text==input[i].text);
        }
    }
}
int main() {
    using K=Kind;
    verify({},{});
    verify({row({40,30,1100,32},0,"第十三章　方言",K::title)}, {K::title});
    verify({
        row({82,28,195,17},0,"语言学论丛"),
        row({1110,28,43,19},1,"— 38 —"),
        row({245,130,710,48},2,"吴语的连读变调"),
        row({80,240,230,28},3,"一、调查点"),
        row({80,292,465,26},4,"第一处调查点在上海。"),
        row({80,337,462,26},5,"该处保留了两类入声。"),
        row({80,386,370,26},6,"（１）[tɕʰiɑŋ⁵⁵]"),
        row({642,237,389,30},7,"二、记音方法"),
        row({643,288,457,26},8,"送气音 [pʰ] 与 [tʰ]。"),
        row({643,340,472,26},9,"成音节辅音 [m̩]、[n̩]。"),
        row({643,385,397,26},10,"[aː]、[ɛ̃]、[ɔ̃]"),
        row({105,460,990,290},11,"",K::figure),
        row({462,768,247,21},12,"图 1　基频曲线"),
        row({80,835,466,26},13,"三、调值"),
        row({80,888,421,26},14,"上声在单念时先降后升。"),
        row({80,936,423,26},15,"平调只标一个调号。"),
        row({642,831,453,26},16,"四、音长"),
        row({642,891,452,26},17,"长元音后加长音符号。"),
        row({642,934,315,26},18,"[iː]、[uː]、[ɑː]"),
        row({94,1345,790,19},19,"① 调值用五度制表示。"),
        row({121,1378,624,19},20,"本文所列为单字调。"),
        row({428,1550,330,17},21,"北京大学中文系")
    }, {K::header,K::pageNumber,K::title,K::heading,K::text,K::text,K::list,K::heading,
        K::text,K::text,K::text,K::figure,K::caption,K::heading,K::text,K::text,K::heading,
        K::text,K::text,K::footnote,K::footnote,K::footer});
    // A caption to the left of the page midpoint still belongs above the full-width table.
    verify({
        row({80,195,462,29},0,"一、声母"), row({80,239,466,30},1,"两套声母。"),
        row({632,196,468,30},2,"二、韵母"), row({632,239,472,30},3,"三套韵母。"),
        row({125,311,258,24},4,"表2　声韵配合"),
        row({112,355,970,380},5,"",K::table),
        row({87,816,428,30},6,"三、声调"), row({87,870,470,30},7,"四个调类。"),
        row({650,811,444,30},8,"四、总结"), row({650,871,452,30},9,"共时音系的特点。"),
        row({565,1542,64,17},10,"第３９页")
    }, {K::heading,K::text,K::heading,K::text,K::caption,K::table,K::heading,K::text,
        K::heading,K::text,K::pageNumber});
    // A byline sits above two unequal columns; their widths change below the plate.
    verify({
        row({797,154,260,23},0,"调查组整理"),
        row({80,241,610,27},1,"左上"), row({82,285,611,27},2,"左上续"),
        row({741,242,369,27},3,"右上"), row({740,281,368,27},4,"右上续"),
        row({105,355,958,415},5,"",K::figure),
        row({80,841,348,27},6,"左下"), row({80,881,341,27},7,"左下续"),
        row({501,840,611,27},8,"右下"), row({506,884,604,27},9,"右下续"),
        row({82,1280,382,20},10,"注：口语材料经本人核对。")
    }, {K::text,K::text,K::text,K::text,K::text,K::figure,K::text,K::text,K::text,K::text,K::footnote});
    // A single figure on the left is a column in its own right.
    verify({
        row({70,225,473,320},0,"",K::figure),
        row({177,560,255,21},1,"Fig. 1. Vowels"),
        row({644,219,450,25},2,"右栏第一行"),
        row({644,264,450,25},3,"右栏第二行"),
        row({644,309,450,25},4,"右栏第三行")
    }, {K::figure,K::caption,K::text,K::text,K::text});
    // Three narrow, slightly staggered columns.
    verify({
        row({92,267,275,24},0,"甲"),row({92,299,270,24},1,"乙"),
        row({451,259,277,24},2,"丙"),row({449,301,278,24},3,"丁"),
        row({802,261,305,24},4,"戊"),row({803,302,287,24},5,"己")
    }, std::vector<K>(6,K::text));
    // Preserve explicit model hints, references and text after a numbered heading.
    verify({
        row({142,121,667,25},0,"1.2 实验设计"),
        row({142,161,810,25},1,"我们用下式计算均值。"),
        row({413,210,383,25},2,"x = (a + b) / 2"),
        row({142,275,760,25},3,"• 对样本进行编码"),
        row({142,320,812,25},4,"[tɕʰi⁵⁵] 不是单音素。"),
        row({142,378,797,25},5,"图1展示了均值的变化。"),
        row({142,410,820,25},6,"保留模型预先标注的列表",K::list),
        row({142,466,244,30},7,"参考文献"),
        row({142,525,894,25},8,"［１］作者，年份。"),
        row({171,561,802,25},9,"文献题名及出版社。")
    }, {K::heading,K::text,K::formula,K::list,K::text,K::text,K::list,K::heading,K::reference,K::reference});
    std::cout<<"Reading tests passed\n";
}
