// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
#include "LayoutBridge.h"
#include "LayoutTypes.hpp"
#include "Grid.hpp"
#include "TableMarkdown.hpp"
#include <tuple>
#include "Reading.hpp"
#include "Figures.hpp"
#include <sstream>
#include <cstring>
#include <map>
#include <set>
#include <limits>
#include <cstdlib>
#include <stdexcept>

namespace cheese { namespace plan {
using std::vector;
using std::string;
static Rect intersect(Rect a,Rect b){
    int x=std::max(a.x,b.x), y=std::max(a.y,b.y);
    return {x,y,std::max(0,std::min(a.right(),b.right())-x),std::max(0,std::min(a.bottom(),b.bottom())-y)};
}
static Rect bound(Rect a,Rect b){
    if(!a.area())return b;
    if(!b.area())return a;
    int x=std::min(a.x,b.x),y=std::min(a.y,b.y);
    return {x,y,std::max(a.right(),b.right())-x,std::max(a.bottom(),b.bottom())-y};
}
static Rect clip(CLBox b,const Page& p) {
    if(b.x < -32768 || b.y < -32768 || b.x>p.w || b.y>p.h || b.w<=0 || b.h<=0 || b.w>32768 || b.h>32768) return {};
    return intersect({0,0,p.w,p.h},{b.x,b.y,b.w,b.h});
}
static double covered(Rect r,Rect within) {
    return double(intersect(r,within).area())/std::max(1,r.area());
}
static bool inside(Rect r,Rect box){
    return r.cx()>=box.x && r.cy()>=box.y && r.cx()<box.right() && r.cy()<box.bottom();
}
static const char *label(Kind k){
    switch(k) {
    case Kind::text:return "text";
    case Kind::title:return "title";
    case Kind::heading:return "heading";
    case Kind::footnote:return "footnote";
    case Kind::header:return "header";
    case Kind::footer:return "footer";
    case Kind::pageNumber:return "pageNumber";
    case Kind::figure:return "figure";
    case Kind::caption:return "caption";
    case Kind::table:return "table";
    case Kind::list:return "list";
    case Kind::formula:return "formula";
    case Kind::reference:return "reference";
    }
    return "text";
}
static void emit(std::ostream& out,Rect r){
    out<<'['<<r.x<<','<<r.y<<','<<r.w<<','<<r.h<<']';
}
static bool complete(const Table& t) {
    if(t.rows<2 || t.cols<2 || t.rows>512 || t.cols>128 || t.rows*t.cols>8192 || t.box.area()==0) return false;
    std::set<std::tuple<int,int,int,int>> regions;
    vector<unsigned char> seen(t.rows*t.cols,0);
    for(const auto& cell:t.cells) {
        if(!regions.emplace(cell.box.x,cell.box.y,cell.box.w,cell.box.h).second)return false;
        if(cell.rs<1 || cell.cs<1 || cell.col<0 || cell.row<0 ||
           cell.rs>t.rows || cell.cs>t.cols || cell.row>t.rows-cell.rs ||
           cell.col>t.cols-cell.cs || cell.box.area()<1 || !inside(cell.box,t.box)) return false;
        for(int r=cell.row;r<cell.row+cell.rs;++r)for(int c=cell.col;c<cell.col+cell.cs;++c)
            if(seen[r*t.cols+c]++)return false;
    }
    return std::find(seen.begin(),seen.end(),0)==seen.end();
}
// Short exercises in parallel columns can have the same row spacing as a
// word list. Require independent prose on *both* sides of the proposed gutter.
// Physical rules remain authoritative, as do one-sided gloss/definition lists.
static bool independentColumns(const Page& p,const vector<string>& text,const Table& t) {
    // A classifier's 'wired' prediction is not by itself a visible grid.
    if((t.ruled && !t.modelGroup) || t.cols!=2 || t.rows<3)return false;
    int left=t.box.x,right=t.box.right();
    for(const auto& cell:t.cells) {
        if(cell.cs!=1)continue;
        if(cell.col==0)left=std::max(left,cell.box.right());
        else right=std::min(right,cell.box.x);
    }
    const int split=(left+right)/2;
    int lines[2]={},sentences[2]={};
    bool headings[2]={};
    for(size_t i=0;i<p.lines.size();++i) {
        auto r=p.lines[i];
        if(!inside(r,t.box) || r.w<=0)continue;
        if(r.x+r.w/4<split && r.right()-r.w/4>split)continue;
        const int side=r.cx()>=split;
        auto normalized=reading::label(text[i]);
        reading::View s=normalized;
        if(s.empty())continue;
        ++lines[side];
        if(r.cy()<t.box.y+t.box.h/t.rows && reading::heading(s))headings[side]=true;
        while(!s.empty() && reading::has(U" ”’」』】)]\"'",s.back()))s.remove_suffix(1);
        if(s.size()<6 || !reading::has(U"。.!?;",s.back()))continue;
        // Ignore decimal values, isolated abbreviations and IPA punctuation.
        int han=0,words=0;
        for(auto c:s) {
            if(c>=0x3400 && c<=0x9fff)++han;
            if(c==U' ')++words;
        }
        if(han>=4 || words>=2)++sentences[side];
    }
    if(headings[0] && headings[1] && sentences[0] && sentences[1])return true;
    return sentences[0]>=2 && sentences[1]>=2 &&
           (sentences[0]+sentences[1])*3>=lines[0]+lines[1];
}
static vector<Table> tablesFor(const Page& p, const vector<CLHint>& hints,const vector<string>& text) {
    std::map<int,Table> proposed;
    std::set<std::tuple<int,int,int>> visited;
    for(const auto& hint:hints) {
        const bool model=(hint.kind==20 || hint.kind==21) && hint.group<0;
        if(hint.kind==2 || model) {
            auto& t=proposed[hint.group];
            if(!model && t.modelGroup)continue;
            t.box=clip(hint.box,p);t.rows=hint.rs;t.cols=hint.cs;
            t.modelGroup=model ? hint.group : 0;
            t.ruled=hint.kind==20;
        }
        if(hint.kind==3 && visited.emplace(hint.group,hint.row,hint.col).second) {
            auto& t=proposed[hint.group];
            t.cells.push_back({clip(hint.box,p),hint.row,hint.col,hint.rs,hint.cs});
        }
    }
    auto native=findTables(p);
    vector<Table> chosen;
    // Validate all sources with the same checks. A rejected proposal leaves
    // the corresponding region available to each subsequent detector.
    auto keep=[&](Table t) {
        if(!complete(t) || independentColumns(p,text,t))return;
        for(const auto& old:chosen)
            if(std::max(covered(old.box,t.box),covered(t.box,old.box))>0.30)return;
        std::sort(t.cells.begin(),t.cells.end(),[](const Cell& a,const Cell& b){
            return std::make_pair(a.row,a.col)<std::make_pair(b.row,b.col);
        });
        chosen.push_back(std::move(t));
    };
    for(auto& record:proposed) if(record.second.modelGroup)keep(record.second);
    for(auto& t:native) if(t.ruled)keep(t);
    for(auto& record:proposed) if(!record.second.modelGroup)keep(record.second);
    for(auto& t:native) if(!t.ruled)keep(t);
    return chosen;
}

static vector<Rect> figuresFor(const Page& p, const vector<CLHint>& hints,
                               const vector<Table>& tables, const vector<string>& text) {
    vector<Rect> result;
    auto keep=[&](Rect r) {
        if(r.w<2 || r.h<2)return;
        for(const auto& table:tables) {
            const Rect t=table.box;
            if(!intersect(r,t).area())continue;
            // Clip minor edge bleed only. A figure covering table content is
            // an ambiguous proposal and must not be exported as a duplicate.
            const Rect sides[]={{r.x,r.y,t.x-r.x,r.h}, {t.right(),r.y,r.right()-t.right(),r.h},
                               {r.x,r.y,r.w,t.y-r.y}, {r.x,t.bottom(),r.w,r.bottom()-t.bottom()}};
            auto remaining=*std::max_element(std::begin(sides),std::end(sides),
                               [](Rect a,Rect b){return a.area()<b.area();});
            if(remaining.area()<0.9*r.area() || covered(t,r)>0.15)return;
            r=remaining;
        }
        for(auto old:result)
            if(std::max(covered(old,r),covered(r,old))>0.55)return;
        result.push_back(r);
    };
    for(const auto& h:hints)if(h.kind==14)keep(clip(h.box,p));
    for(auto r:findFigures(p,tables,text))keep(r);
    std::stable_sort(result.begin(),result.end(),[](Rect a,Rect b){
        return std::tie(a.y,a.x)<std::tie(b.y,b.x);
    });
    return result;
}

// Paragraph grouping and semantic classification are separate decisions.
// In particular a broad text region must not swallow an embedded heading.
struct TextHint { Rect box; int kind,group; };
static Kind classifyHint(const Page& p, Rect r,const string& text,
                         const vector<TextHint>& hints,int& paragraph) {
    Kind result=Kind::text;
    double best=0, bestParagraph=0;
    bool fromModel=false, modelParagraph=false;
    for(const auto& h:hints) {
        double overlap=covered(r,h.box);
        if(overlap<0.52 && !inside(r,h.box))continue;
        // At equal coverage prefer the tighter region. Penalize a narrow
        // box covering just the middle of a much wider line.
        double match=overlap*overlap/std::max(1,h.box.area());
        if(match<=0)continue;
        if(h.kind==4 || h.kind==16) {
            if(match>bestParagraph || (match==bestParagraph && !modelParagraph && h.kind==16)) {
                paragraph=h.group;bestParagraph=match;modelParagraph=h.kind==16;
            }
            continue;
        }
        if(match<best || (match==best && (fromModel || h.kind<6)))continue;
        Kind type;
        switch(h.kind) {
        case 1:
            if(r.y>=p.h*0.45 || r.w<=p.w*0.12)continue;
            type=Kind::title;break;
        case 5:type=Kind::list;break;
        case 6:type=Kind::heading;break;
        case 7:type=Kind::footnote;break;
        case 8:type=Kind::header;break;
        case 9:type=Kind::footer;break;
        case 10:
            // PP's 'number' can be an example number or a tone in the body.
            if((r.cy()>p.h*.10 && r.cy()<p.h*.90) || r.w>p.w*.22 ||
               !reading::pageNumber(reading::label(text)))continue;
            type=Kind::pageNumber;break;
        case 11:type=Kind::caption;break;
        case 12:type=Kind::reference;break;
        case 13:type=Kind::formula;break;
        case 15:type=Kind::title;break;
        default:continue;
        }
        best=match;result=type;fromModel=h.kind>=6;
    }
    return result;
}

// Crop each occupied band independently. Adjacent accent marks are folded into
// their base line. A completely empty cell is kept but never sent to the model.
static vector<Rect> pieces(const Page& p,Rect rect) {
    Rect a=intersect(rect,{0,0,p.w,p.h});
    if (a.w<2 || a.h<2)return {};
    const int sampleStep=std::max(1,std::min(a.w,a.h)/60);
    int sum=0,n=0;
    for(int y=a.y;y<a.bottom();y+=sampleStep)
        for(int x=a.x;x<a.right();x+=sampleStep){sum+=p.gray[y*p.w+x];++n;}
    int threshold=std::clamp(sum/std::max(1,n)-26,70,219);
    vector<Rect> bands;
    int active=0;
    for(int y=a.y;y<a.bottom();++y){
        int left=a.right(),right=a.x,ink=0;
        for(int x=a.x;x<a.right();++x){
            if(p.gray[y*p.w+x]<threshold){left=std::min(left,x);right=x;++ink;}
        }
        if(ink==0 || (ink>=a.w*0.95 && a.w>18 && (y-a.y<3 || a.bottom()-y<=3)))continue;
        active+=ink;
        Rect row={left,y,right-left+1,1};
        if(bands.empty() || (y-bands.back().bottom())>std::max(2,std::min(7,a.h/10)))bands.push_back(row);
        else bands.back()=bound(bands.back(),row);
    }
    if(active<3 || bands.empty())return {};
    vector<Rect> compact;
    for(size_t i=0;i<bands.size();i++){
        auto row=bands[i];
        if(i+1<bands.size() && row.h<=bands[i+1].h/3 && bands[i+1].y-row.bottom()<bands[i+1].h/2) {
            bands[i+1]=bound(row,bands[i+1]);continue;
        }
        if(row.h<2 && row.w<2)continue;
        if(!compact.empty() && row.h<=compact.back().h/3 && row.y-compact.back().bottom()<compact.back().h/2)
            compact.back()=bound(compact.back(),row);
        else compact.push_back(row);
    }
    if(compact.size()>60)return {};
    for(auto& r:compact){
        int pad=std::max(2,r.h/6);
        if(r.h<=3 && r.w>5)pad=std::max(pad,a.h/4);
        r=intersect({r.x-pad,r.y-pad,r.w+2*pad,r.h+2*pad},a);
    }
    return compact;
}

static string layout(const Page& p,const vector<string>& text,const vector<CLHint>& hints) {
    vector<Table> tables=tablesFor(p,hints,text);
    auto figures=figuresFor(p,hints,tables,text);
    vector<TextHint> labels;
    for(const auto& h:hints)
        if(h.kind==1 || (h.kind>=4 && h.kind<=16 && h.kind!=14))
            labels.push_back({clip(h.box,p),h.kind,h.group});
    vector<Block> blocks;
    vector<int> para(text.size(),-1);
    vector<vector<int>> tabLines(tables.size());
    for(int i=0;i<int(text.size());++i) {
        Rect r=p.lines[i];
        bool used=false;
        for(size_t k=0;k<tables.size();++k){
            if(covered(r,tables[k].box)>=0.50 || inside(r,tables[k].box)) {
                tabLines[k].push_back(i);used=true;break;
            }
        }
        if(used)continue;
        Kind type=classifyHint(p,r,text[i],labels,para[i]);
        // Keep OCR of any text inside a figure; labels in linguistic diagrams
        // may be the only usable representation of a transcription.
        blocks.push_back({r,type,i,text[i]});
    }
    for(size_t i=0;i<tables.size();i++)blocks.push_back({tables[i].box,Kind::table,int(i),""});
    for(size_t i=0;i<figures.size();i++)blocks.push_back({figures[i],Kind::figure,int(i),""});
    auto order=orderBlocks(p,blocks);
    if(order.size()!=blocks.size())throw std::runtime_error("missing blocks");
    vector<bool> seen(blocks.size(),false);
    std::ostringstream out;
    out<<"{\"blocks\":[";
    bool first=true;
    for(int id:order) {
        if(id<0 || id>=int(blocks.size()) || seen[id])throw std::runtime_error("bad order");
        seen[id]=true;
        const auto& b=blocks[id];
        if(!first)out<<',';
        first=false;
        out<<"{\"kind\":\""<<label(b.kind)<<"\",\"index\":"<<b.source<<",\"box\":";
        emit(out,b.box);
        if(b.kind==Kind::table){
            const auto& t=tables.at(b.source);
            if(t.modelGroup<0)out<<",\"modelGroup\":"<<t.modelGroup;
            out<<",\"rows\":"<<t.rows<<",\"cols\":"<<t.cols<<",\"ruled\":"<<(t.ruled?"true":"false")<<",\"cells\":[";
            bool firstCell=true;
            for(const auto& c:t.cells) {
                if(!firstCell)out<<',';
                firstCell=false;
                out<<"{\"row\":"<<c.row<<",\"col\":"<<c.col<<",\"rs\":"<<c.rs<<",\"cs\":"<<c.cs<<",\"box\":";
                emit(out,c.box);
                out<<",\"crop\":[";
                auto crops=pieces(p,c.box);
                for(size_t k=0;k<crops.size();k++){if(k)out<<',';emit(out,crops[k]);}
                out<<"],\"backup\":[";
                bool initial=true;
                for(int i:tabLines[b.source])if(covered(p.lines[i],c.box)>0.50 || inside(p.lines[i],c.box)){
                    if(!initial)out<<',';
                    out<<i;initial=false;
                }
                out<<"]}";
            }
            out<<"],\"sourceLines\":[";
            bool init=true;
            for(int i:tabLines[b.source]){if(!init)out<<',';out<<i;init=false;}
            out<<']';
        } else if(b.kind!=Kind::figure){
            out<<",\"paragraph\":"<<para.at(b.source);
        }
        out<<'}';
    }
    out<<"]}";
    return out.str();
}
} }

extern "C" char* cl_analyse(const uint8_t* gray,int32_t width,int32_t height,
                            const CLBox* boxes,int32_t count,const uint8_t* text,int32_t byteCount,
                            const CLHint* hints,int32_t hintCount) {
    using namespace cheese;
    if(!gray || width<1 || height<1 || width>8192 || height>8192 || width*height>18050000 ||
       count<0 || count>8192 || byteCount<0 || byteCount>32000000 || (count>0 && (!boxes || !text)) ||
       hintCount<0 || hintCount>16384 || (hintCount>0&&!hints))return nullptr;
    try {
        Page page{width,height,gray,{}};
        std::vector<std::string> labels;
        int pos=0;
        for(int i=0;i<count;i++){
            if(pos>=byteCount)return nullptr;
            const auto* stop=static_cast<const uint8_t*>(std::memchr(text+pos,0,byteCount-pos));
            if(!stop)return nullptr;
            page.lines.push_back(plan::clip(boxes[i],page));
            labels.emplace_back(reinterpret_cast<const char*>(text+pos),stop-(text+pos));
            pos=int(stop-text)+1;
        }
        if(pos!=byteCount)return nullptr;
        std::vector<CLHint> context;
        if(hintCount)context.assign(hints,hints+hintCount);
        auto json=plan::layout(page,labels,context);
        char* result=static_cast<char*>(std::malloc(json.size()+1));
        if(result)std::memcpy(result,json.c_str(),json.size()+1);
        return result;
    }catch(...){return nullptr;}
}
extern "C" void cl_release(char* pointer){std::free(pointer);}

extern "C" char *cl_markdown(int32_t rows, int32_t cols, const CLHint *cells, int32_t count,
                              const uint8_t *text, int32_t byteCount) {
    if(rows<1 || cols<1 || rows>512 || cols>128 || rows*cols>8192 ||
       count<1 || count>rows*cols || !cells || !text || byteCount<rows*cols || byteCount>32000000) return nullptr;
    try {
        std::vector<cheese::Cell> spans;
        std::vector<std::string> contents;
        for(int i=0; i<count; ++i) {
            auto c=cells[i];
            spans.push_back({{},c.row,c.col,c.rs,c.cs});
        }
        int pos=0;
        for(int i=0; i<rows*cols; ++i) {
            const auto* end=static_cast<const uint8_t*>(std::memchr(text+pos,0,byteCount-pos));
            if(!end)return nullptr;
            contents.emplace_back(reinterpret_cast<const char*>(text+pos),end-(text+pos));
            pos=int(end-text)+1;
        }
        if(pos!=byteCount)return nullptr;
        auto result=cheese::markdownTable(rows,cols,spans,contents);
        if(result.empty()) return nullptr;
        char* buf=static_cast<char*>(std::malloc(result.size()+1));
        if(buf)std::memcpy(buf,result.c_str(),result.size()+1);
        return buf;
    }catch(...){return nullptr;}
}
