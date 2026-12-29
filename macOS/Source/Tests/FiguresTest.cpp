// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
#include "../Sources/Figures.hpp"
#include <cassert>
#include <iostream>
#include <random>

using cheese::Page;
using cheese::Rect;
using cheese::Table;
using cheese::findFigures;
using cheese::figure_detail::common;

namespace {
struct Sheet {
    std::vector<uint8_t> image;
    Page page;
    std::vector<std::string> text;
    Sheet(int w=800, int h=1100) : image(w*h,255),page{w,h,image.data(),{}} {}
    void box(Rect r, int value=0) {
        assert(r.x>=0 && r.y>=0 && r.right()<=page.w && r.bottom()<=page.h);
        for(int y=r.y;y<r.bottom();++y)
            std::fill_n(image.begin()+y*page.w+r.x,r.w,uint8_t(value));
    }
    void line(Rect r,std::string s, bool known=true) {
        if(known){page.lines.push_back(r);text.push_back(s);}
        for(int i=r.x;i+9<r.right();i+=12) {
            box({i,r.y,9,r.h},30);
            if (r.h>6) box({i+2,r.y+2,5,r.h-4},255);
        }
    }
    void photo(Rect r) {
        std::mt19937 rnd(129);
        for(int y=r.y;y<r.bottom();++y) for(int x=r.x;x<r.right();++x)
            image[y*page.w+x]=uint8_t(rnd()%242);
    }
    void ruled(Rect r) {
        for(int i=0;i<5;i++){
            box({r.x+i*(r.w-2)/4,r.y,2,r.h});
            box({r.x,r.y+i*(r.h-2)/4,r.w,2});
        }
    }
    std::vector<Rect> detect(std::vector<Table> tables={}) const {
        return findFigures(page,tables,text);
    }
};
void expect(Rect actual, Rect target) {
    assert(common(actual,target)>.93*target.area());
    assert(common(actual,target)>.80*actual.area());
}
}

int main() {
    assert(findFigures({}, {}, {}).empty());
    Sheet blank;
    assert(blank.detect().empty());

    // A two-column scan with a small photograph and an adjacent body column.
    Sheet doc;
    Rect photo{432,205,308,229};
    doc.photo(photo);
    for(int y=70;y<960;y+=27) doc.line({55,y,342,18},"左栏文字");
    doc.line({431,443,294,18},"图 2.1 山区方言调查照片");
    doc.line({431,475,294,18},"右栏文字");
    doc.box({45,51,705,2});
    doc.box({0,0,7,1100});
    auto f=doc.detect();
    assert(f.size()==1);
    expect(f[0],photo);
    for(Rect line:doc.page.lines) assert(common(f[0],line)==0);

    // A connected line chart, a short internal annotation and labels outside.
    Sheet chart;
    chart.line({60,80,650,20},"正文");
    chart.box({150,205,3,250});
    chart.box({150,452,450,3});
    for(int x=160;x<590;x++) chart.box({x,350+int(50*std::sin(x*.023)),2,3});
    chart.line({120,228,25,16},"55");
    chart.line({281,238,46,16},"tɕʰ");
    chart.line({360,458,40,16},"秒");
    chart.line({275,493,185,20},"Fig. 2 Tone contours");
    chart.line({312,263,110,16},"上声 tɕʰiɑŋ");
    auto c=chart.detect();
    assert(c.size()==1);
    expect(c[0],{120,205,480,269});
    for(int i:{1,2,3,5}) assert(common(c[0],chart.page.lines[i])>=chart.page.lines[i].area()*.98);
    assert(!common(c[0],chart.page.lines[4]));

    Sheet bars;
    for(int i=0;i<7;++i) bars.box({170+42*i,320-15*i,25,80+15*i},i*21);
    bars.line({180,430,246,20},"圖三 各地方言比較");
    auto bar=bars.detect();
    assert(bar.size()==1);
    expect(bar[0],{170,230,277,170});

    // Reject a frame, unrecognized text, page-edge dirt, headers, rules and grids.
    Sheet no;
    no.box({0,0,8,1100});
    no.box({25,25,750,2}); no.box({25,1080,750,2});
    no.box({25,25,2,1057}); no.box({773,25,2,1057});
    no.box({40,56,710,2});
    for(int y=82;y<560;y+=24) no.line({48,y,692,17},"Missing line",false);
    no.ruled({70,600,660,356});
    no.line({281,990,215,18},"表 3 元音清单");
    assert(no.detect().empty());
    Sheet rule;
    Rect grid{131,150,528,350};
    rule.ruled(grid);
    assert(rule.detect().empty());
    rule.photo({134,150,515,92});
    Table tbl; tbl.box=grid;
    assert(rule.detect({tbl}).empty());

    Sheet pair;
    Rect a{56,304,253,189}, b{372,304,253,189};
    pair.photo(a); pair.photo(b);
    pair.line({90,502,37,16},"正文");
    pair.line({60,70,620,20},"正文段落");
    auto two=pair.detect();
    assert(two.size()==2); expect(two[0],a); expect(two[1],b);
    assert(common(two[0],pair.page.lines[0])==0);

    Sheet big(2560,3616);
    big.photo({544,690,1480,1100});
    big.line({780,1830,1040,56},"图 3 实验设备");
    auto one=big.detect();
    assert(one.size()==1); expect(one.front(),{544,690,1480,1100});

    // Non-square pages, clipped evidence, incomplete text metadata.
    std::mt19937 gen(19);
    for(int i=0;i<120;++i) {
        int w=24+int(gen()%350), h=24+int(gen()%440);
        Sheet sample(w,h);
        for(auto &px:sample.image) px=gen()%256;
        sample.page.lines={{-5,-5,19,20},{w-10,h-15,30,40}};
        for(auto r:sample.detect())
            assert(r.x>=0 && r.y>=0 && r.right()<=w && r.bottom()<=h && r.area()>0);
    }
    std::cout<<"FiguresTest: photos, captions, charts, tables, text, scan noise and clipping passed\n";
}
