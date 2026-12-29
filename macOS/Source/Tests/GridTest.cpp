// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
#include "../Sources/Grid.hpp"
#include <cassert>
#include <iostream>
#include <random>

using namespace cheese;
namespace {
struct Sheet {
    std::vector<uint8_t> pixels;
    Page page;
    Sheet(int w,int h) : pixels(w*h,247), page{w,h,pixels.data(),{}} {}
    void fill(int x,int y,int w,int h,int ink=16) {
        assert(x>=0 && y>=0 && x+w<=page.w && y+h<=page.h);
        for (int i=y; i<y+h; ++i) for (int j=x; j<x+w; ++j) pixels[i*page.w+j]=uint8_t(ink);
    }
    void word(int x,int y,int count,bool reported=true) {
        for (int i=0; i<count; ++i) {
            const int l=x+i*10;
            fill(l,y,7,2); fill(l,y+9,7,2);
            fill(l,y+1,2,9); fill(l+5,y+1,2,9);
        }
        if (reported) page.lines.push_back({x-2,y-2,count*10,15});
    }
};

void check(const Table& t,int rows,int cols,bool ruled) {
    assert(t.rows==rows && t.cols==cols && t.ruled==ruled);
    std::vector<int> occupancy(rows*cols);
    for (auto& cell : t.cells) {
        assert(cell.row>=0 && cell.col>=0 && cell.rs>0 && cell.cs>0);
        assert(cell.row+cell.rs<=rows && cell.col+cell.cs<=cols);
        assert(cell.box.area()>0 && cell.box.x>=t.box.x && cell.box.y>=t.box.y);
        assert(cell.box.right()<=t.box.right() && cell.box.bottom()<=t.box.bottom());
        for (int i=cell.row; i<cell.row+cell.rs; ++i)
            for (int j=cell.col; j<cell.col+cell.cs; ++j) ++occupancy[i*cols+j];
    }
    for (auto count : occupancy) assert(count==1);
}

void testRuled() {
    Sheet s(700,640);
    for (int y:{40,100,220,280}) s.fill(50,y,483,3,175);
    s.fill(210,160,323,3,175); // first column spans rows 1 and 2
    for (int x:{50,370,530}) s.fill(x,40,3,243,175);
    s.fill(210,100,3,183,175); // heading spans columns 0 and 1
    s.fill(321,220,2,3,247);  // small break in a rule
    s.word(144,63,9);
    s.word(410,66,5);
    s.word(93,147,5);
    s.word(257,121,7);
    s.word(423,187,4);
    // Entire last row empty. Second unrelated table contains no words.
    for (int y:{360,400,440}) s.fill(90,y,301,1);
    for (int x:{90,240,390}) s.fill(x,360,1,81);
    s.fill(470,339,1,245);
    s.fill(410,400,170,1); // unrelated cross
    auto ts=findTables(s.page);
    assert(ts.size()==2);
    check(ts[0],4,3,true);
    assert(ts[0].cells.size()==10);
    assert(ts[0].cells[0].cs==2 && ts[0].cells[2].rs==2);
    auto last=ts[0].cells.back().box;
    for (int i=last.y; i<last.bottom(); ++i)
        for(int j=last.x; j<last.right(); ++j) assert(s.pixels[i*s.page.w+j]>200);
    check(ts[1],2,2,true);
    Sheet small(260,145);
    for (int y : {15,70,125}) small.fill(20,y,218,2);
    for (int x : {20,236}) small.fill(x,15,2,112);
    small.fill(127,70,2,57);
    small.fill(69,70,3,2,247);
    auto merged=findTables(small.page);
    assert(merged.size()==1);
    check(merged[0],2,2,true);
    assert(merged[0].cells.size()==3 && merged[0].cells[0].cs==2);
}

void testUnruled() {
    Sheet s(700,630);
    s.word(62,20,56);
    for (int i=0; i<6; ++i) {
        const int y=75+i*30;
        const bool separate=i%2!=0;
        s.word(90,y,4+i%2,separate);
        if (i!=2) s.word(281-5*(i%3),y+1,3+i%3,separate);
        s.word(560-10*(i%2),y,3+i%2,separate);
        if (!separate) s.page.lines.push_back({85,y-2,520,16});
    }
    s.word(76,260,57);
    // A short two-column word list.
    for (int i=0; i<4; ++i) {
        s.word(120,330+i*35,3+i);
        s.word(360,330+i*35,6-i);
    }
    auto ts=findTables(s.page);
    assert(ts.size()==2);
    check(ts[0],6,3,false);
    assert(ts[0].cells.size()==18);
    auto blank=ts[0].cells[7].box;
    for (int i=blank.y; i<blank.bottom(); ++i)
        for(int j=blank.x; j<blank.right(); ++j) assert(s.pixels[i*s.page.w+j]>200);
    check(ts[1],4,2,false);
    // No pixels for a geometric-only fixture. Side columns are sometimes blank.
    Page p{500,400,nullptr,{}};
    for(int r=0;r<6;++r) for(int c=0;c<3;++c)
        if(r!=c) p.lines.push_back({40+130*c,20+28*r,52,16});
    auto aligned=findTables(p);
    assert(aligned.size()==1);
    check(aligned[0],6,3,false);
    p.lines.clear();
    for(int r=0;r<6;++r) for(int c=0;c<3;++c)
        if(r%3!=c) p.lines.push_back({40+130*c,20+28*r,52,16});
    auto sparse=findTables(p);
    assert(sparse.size()==1);
    check(sparse[0],6,3,false);
}

void testNegatives() {
    assert(findTables({}).empty());
    Sheet s(900,1100);
    assert(findTables(s.page).empty());
    // Aligned newspaper columns with a running head and an underline.
    s.word(116,32,23);
    s.fill(64,64,775,2);
    for (int i=0; i<24; ++i) {
        s.word(70,96+30*i,34-i%5);
        s.word(483,96+30*i,33-i%4);
    }
    s.fill(50,900,640,2);
    s.fill(180,861,2,129);
    s.fill(710,844,2,138);
    assert(findTables(s.page).empty());
    // Wide, regularly spaced three-column prose.
    Page p{1200,800,nullptr,{}};
    for(int r=0;r<12;++r) for(int c=0;c<3;++c)
        p.lines.push_back({30+389*c,80+r*38,330,21});
    assert(findTables(p).empty());
}

void testRandomGrids() {
    std::mt19937 rng(23);
    for(int i=0; i<48; ++i) {
        int rows=2+int(rng()%10), cols=2+int(rng()%6);
        int dx=35+int(rng()%43),dy=25+int(rng()%37),thickness=1+int(rng()%3);
        Sheet s(dx*cols+38,dy*rows+38);
        for(int x=0; x<=cols; ++x) s.fill(14+dx*x,16,thickness,dy*rows+thickness);
        for(int y=0; y<=rows; ++y) s.fill(14,16+dy*y,dx*cols+thickness,thickness);
        auto ts=findTables(s.page);
        assert(ts.size()==1);
        check(ts[0],rows,cols,true);
        assert(int(ts[0].cells.size())==rows*cols);
    }
}
}

int main() {
    testRuled();
    testUnruled();
    testNegatives();
    testRandomGrids();
    std::cout << "Grid tests passed: ruled, spans, empty cells, wireless, prose rejection, 48 randomized grids.\n";
}
