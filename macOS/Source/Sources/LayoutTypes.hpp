#pragma once
#include <algorithm>
#include <cstdint>
#include <cmath>
#include <vector>
#include <string>
namespace cheese {
struct Rect {
    int x=0,y=0,w=0,h=0;
    int right() const { return x+w; }
    int bottom() const { return y+h; }
    int cx() const { return x+w/2; }
    int cy() const { return y+h/2; }
    int area() const { return std::max(w,0)*std::max(h,0); }
};
struct Page {
    int w=0,h=0;
    const uint8_t* gray=nullptr;
    std::vector<Rect> lines;
};
struct Cell {
    Rect box;
    int row=0,col=0,rs=1,cs=1;
};
struct Table {
    Rect box;
    int rows=0,cols=0;
    std::vector<Cell> cells;
    bool ruled=false;
    int modelGroup=0; // Only a validated, selected full-model table has a negative ID.
};
enum class Kind { text, title, heading, footnote, header, footer, pageNumber, figure, caption, table, list, formula, reference };
struct Block { Rect box; Kind kind=Kind::text; int source=-1; std::string text; };
}
