// SPDX-License-Identifier: AGPL-3.0-only
#pragma once
#include "LayoutTypes.hpp"
#include <numeric>
#include <string_view>
#include <tuple>
#include <utility>

namespace cheese {
namespace reading {

using View = std::u32string_view;

// A compact view for matching labels only. The caller keeps the unmodified OCR
// string (including IPA diacritics and the distinction between 5, ⁵ and ₅).
inline std::u32string label(const std::string& text) {
    std::u32string out;
    for (size_t i=0; i<text.size();) {
        unsigned c = static_cast<unsigned char>(text[i++]);
        if (c >= 128) {
            int n = c>=240 ? 3 : c>=224 ? 2 : 1;
            c &= 127u >> (n+1);
            while (n-- > 0 && i<text.size() && (text[i]&192)==128)
                c = (c<<6) | (text[i++] & 63);
        }
        if (c>=0xff01 && c<=0xff5e) c -= 0xfee0;
        if (c>='A' && c<='Z') c += 'a'-'A';
        if (c<=32 || c==160 || c==0x3000 || (c>=0x2000 && c<=0x200b)) {
            if (!out.empty() && out.back()!=U' ') out.push_back(U' ');
        } else out.push_back(c);
    }
    if (!out.empty() && out.back()==U' ') out.pop_back();
    return out;
}
inline bool has(View chars, char32_t c) { return chars.find(c)!=View::npos; }
inline bool starts(View s, View prefix) { return s.substr(0,prefix.size())==prefix; }
inline bool digit(char32_t c) { return c>=U'0' && c<=U'9'; }
inline bool numeral(char32_t c) { return digit(c) || has(U"零〇一二三四五六七八九十百千两",c); }
inline size_t numberEnd(View s, size_t n=0) {
    while (n<s.size() && numeral(s[n])) ++n;
    return n;
}
inline bool pageNumber(View s) {
    while (!s.empty() && has(U" 第-—–·(〔[•",s.front())) s.remove_prefix(1);
    while (!s.empty() && has(U" 页頁-—–·)〕]•",s.back())) s.remove_suffix(1);
    if (s.empty() || s.size()>7) return false;
    return std::all_of(s.begin(),s.end(),numeral) ||
           std::all_of(s.begin(),s.end(),[](char32_t c){ return has(U"ivxlc",c); });
}
inline int bodyHeight(const Page& page, const std::vector<Block>& blocks) {
    std::vector<int> sizes;
    for (const auto& b:blocks)
        if (b.kind==Kind::text && b.box.h>0 && b.box.w>=2*b.box.h) sizes.push_back(b.box.h);
    if (sizes.empty())
        for (auto r:page.lines) if (r.h>0) sizes.push_back(r.h);
    if (sizes.empty()) return std::max(1,page.h/52);
    auto mid = sizes.begin() + sizes.size()/2;
    std::nth_element(sizes.begin(),mid,sizes.end());
    return *mid;
}
inline bool citation(View s) {
    if (s.size()<4 || !has(U"[〔【",s[0])) return false;
    auto n=numberEnd(s,1);
    return n>1 && n<=5 && n+1<s.size() && has(U"]〕】",s[n]);
}
inline bool heading(View s) {
    if (s.empty() || s.size()>42 || has(U"。!?；;，,",s.back())) return false;
    if (s==U"摘要" || s==U"引言" || s==U"结语" || s==U"结论" || s==U"参考文献" ||
        s==U"參考文獻" || s==U"附录" || s==U"致谢" || s==U"references" ||
        s==U"abstract" || s==U"introduction" || s==U"bibliography") return true;
    if (s.front()==U'第') {
        auto n=numberEnd(s,1);
        return n>1 && n<s.size() && has(U"章节篇部卷節",s[n]);
    }
    if (s.front()==U'(' && s.size()>=4 && !digit(s[1])) {
        auto n=numberEnd(s,1);
        return n>1 && n<s.size() && s[n]==U')';
    }
    auto n=numberEnd(s);
    if (!n || n>=s.size()) return false;
    if (!digit(s.front())) return has(U"、. ",s[n]);
    // Numbered section hierarchy, not numbered linguistic examples "(1)".
    return n<=3 && s[n]==U'.' && n+1<s.size() && digit(s[n+1]);
}
inline bool listItem(View s) {
    if (s.empty()) return false;
    if (has(U"•●▪◆◦‣①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳",s.front()) ||
        starts(s,U"- ") || starts(s,U"* ")) return true;
    size_t start=s[0]==U'(' ? 1 : 0;
    if (s.size()<=start+1) return false;
    size_t n=numberEnd(s,start);
    if (n==start && start && s[1]>=U'a' && s[1]<=U'z') ++n;
    return n>start && n<s.size() && n<=start+4 && has(U").、",s[n]);
}
inline bool math(View s) {
    int signs=0, symbols=0, han=0;
    for (auto c:s) {
        if (has(U"=≡≈≤≥≠∈∉∝∑∏∫√∴",c)) ++signs;
        if (digit(c) || (c>=U'a' && c<=U'z') || has(U"+×÷∂∆∇−π∅",c)) ++symbols;
        if (c>=0x3400 && c<=0x9fff) ++han;
    }
    return signs>0 && symbols>=2 && han<=2;
}

// Return the preferred kind of the neighbouring illustration, if explicitly named.
inline Kind captionType(View s) {
    for (View p: {U"图",U"圖",U"附图",U"附圖",U"表",U"附表",U"figure",U"fig.",U"fig",U"table"}) {
        if (!starts(s,p)) continue;
        s.remove_prefix(p.size());
        while (!s.empty() && has(U" (:",s.front())) s.remove_prefix(1);
        if (!s.empty() && (numeral(s.front()) || has(U"ⅰⅱⅲⅳⅴⅠⅡⅢⅣⅤ",s.front())))
            return p==U"表" || p==U"附表" || p==U"table" ? Kind::table : Kind::figure;
        break;
    }
    return Kind::text;
}
inline bool media(Kind k) { return k==Kind::figure || k==Kind::table; }
inline int overlap(Rect a,Rect b) { return std::min(a.right(),b.right())-std::max(a.x,b.x); }

// Attach captions to their media before looking for gutters. A short centered
// caption under a cross-column plate must not start the right-hand column.
inline int nearMedia(const std::vector<Block>& blocks, int i, Kind expected, int h, bool explicitCaption) {
    const auto& r=blocks[i].box;
    int result=-1, cost=100000000;
    for (size_t j=0;j<blocks.size();++j) {
        auto k=blocks[j].kind;
        if (!media(k) || (expected!=Kind::text && k!=expected)) continue;
        const auto& b=blocks[j].box;
        if (overlap(b,r)*2<std::min(b.w,r.w)) continue;
        bool below=r.cy()>=b.cy();
        int gap=below ? r.y-b.bottom() : b.y-r.bottom();
        if (gap < -h/2 || gap>(explicitCaption?3*h:h)) continue;
        bool preferred=below==(k==Kind::figure);
        int dx=std::abs(r.cx()-b.cx());
        if (!explicitCaption && (!preferred || dx>std::max(h,b.w/9) || r.w>b.w || r.h>h)) continue;
        int score=std::abs(gap)*4 + dx/3 + (preferred?0:2*h);
        if (score<cost) { cost=score; result=int(j); }
    }
    return result;
}

inline bool separated(const std::vector<Block>& blocks, int i, bool top, int h) {
    auto r=blocks[i].box;
    for (size_t j=0;j<blocks.size();++j) {
        if (i==int(j)) continue;
        auto b=blocks[j].box;
        if (overlap(r,b)<=0 || std::abs(b.cy()-r.cy())<=h/2) continue;
        int gap=top ? b.y-r.bottom() : r.y-b.bottom();
        if (gap>=0 && gap<h) return false;
    }
    return true;
}

inline Kind classify(const Page& p,const std::vector<Block>& blocks,int i,View s,int h) {
    const Rect r=blocks[i].box;
    bool top=r.cy()<p.h*.085, bottom=r.cy()>p.h*.915;
    bool small=r.h<h*.92;
    bool shortLine=r.w<p.w*.55;
    bool centered=std::abs(r.cx()-p.w/2)<p.w*.12;
    if ((top||bottom) && r.w<p.w*.22 && pageNumber(s)) return Kind::pageNumber;
    if (r.cy()<p.h*.30 && r.h>=h*1.4 && (centered || r.w>p.w*.52)) return Kind::title;
    if (heading(s)) return Kind::heading;
    if (citation(s)) return Kind::reference;
    if (r.cy()>p.h*.69 && !s.empty() &&
        (starts(s,U"注:") || starts(s,U"注释:") || starts(s,U"註:") ||
         (has(U"①②③④⑤⑥⑦⑧⑨⑩*¹²³⁴⁵⁶⁷⁸⁹",s.front()) && r.h<=h))) return Kind::footnote;
    if ((top || bottom) && (small || (shortLine && r.h<=h)) && separated(blocks,i,top,h)
        && (s.empty() || !has(U"。!?;",s.back())))
        return top ? Kind::header : Kind::footer;
    if (r.h>=h*1.25 && s.size()<44 && !s.empty() && !has(U"。!?;",s.back())) return Kind::heading;
    if (listItem(s)) return Kind::list;
    if (math(s)) return Kind::formula;
    return Kind::text;
}

struct Unit {
    Rect box;
    int block;
    std::vector<int> captions;
};

// Candidate gutters are supported by parallel text, not just a gap between
// the end of one paragraph and the indented beginning of the next. Requiring
// several rows also keeps an isolated equation and its label together.
inline int gutter(const std::vector<Unit>& units,const std::vector<int>& ids,int h) {
    if (ids.size()<3) return -1;
    int l=units[ids.front()].box.x, r=l;
    for (auto i:ids) { l=std::min(l,units[i].box.x); r=std::max(r,units[i].box.right()); }
    int w=r-l, margin=std::max(w/7,2*h);
    double best=0;
    int cut=-1;
    for (int x=l+margin; x<r-margin; x+=std::max(1,w/220)) {
        int extent[2]={-10000000,-10000000}, count[2]={}, tall[2]={};
        int support=0, narrow=0, clearance=w, first=-1, last=-1;
        for (auto i:ids) {
            auto b=units[i].box;
            if (b.x<x && b.right()>x) {
                if (b.w*3<2*w) ++narrow;
                continue;
            }
            int side=b.x>=x;
            clearance=std::min(clearance,side ? b.x-x : x-b.right());
            ++count[side];
            tall[side]=std::max(tall[side],b.h);
            if (extent[1-side]>b.y+h/7) {
                ++support;
                if (first<0) first=b.y;
                last=b.y;
            }
            extent[side]=std::max(extent[side],b.bottom());
        }
        if (support<2 || last-first<h/2 || clearance<h/5 ||
            (count[0]<2 && tall[0]<2*h) || (count[1]<2 && tall[1]<2*h)) continue;
        double score=5*support - 1.5*narrow + 2.*std::min(clearance,2*h)/h
                     - .6*std::abs(x-l-w/2)/w;
        if (score>best) { best=score; cut=x; }
    }
    return cut;
}

inline void append(const Unit& u,const std::vector<Block>& blocks,std::vector<int>& out) {
    for (auto i:u.captions) if (blocks[i].box.cy()<blocks[u.block].box.cy()) out.push_back(i);
    out.push_back(u.block);
    for (auto i:u.captions) if (blocks[i].box.cy()>=blocks[u.block].box.cy()) out.push_back(i);
}

inline void read(const std::vector<Block>& blocks,const std::vector<Unit>& units,
                 const std::vector<int>& ids,int h,int depth,std::vector<int>& out) {
    if (ids.empty()) return;
    // Re-estimate column geometry after page-wide objects. In a proceedings
    // volume the gutter of the next article may be in a different position.
    if (depth<6 && ids.size()>=4) {
        int l=units[ids.front()].box.x,r=l;
        for (auto i:ids) {l=std::min(l,units[i].box.x); r=std::max(r,units[i].box.right());}
        std::vector<int> slice;
        bool divided=false;
        for (auto i:ids) {
            auto k=blocks[units[i].block].kind;
            if (units[i].box.w>=(r-l)*.78 && (media(k) || k==Kind::title || k==Kind::heading)) {
                read(blocks,units,slice,h,depth+1,out);
                slice.clear();
                append(units[i],blocks,out);
                divided=true;
            } else slice.push_back(i);
        }
        if (divided) {
            read(blocks,units,slice,h,depth+1,out);
            return;
        }
    }
    int cut=depth<6 ? gutter(units,ids,h) : -1;
    if (cut<0) {
        for (size_t a=0,b;a<ids.size();a=b) {
            b=a+1;
            while (b<ids.size() && units[ids[b]].box.y-units[ids[a]].box.y<=h/3) ++b;
            std::vector<int> row(ids.begin()+a,ids.begin()+b);
            std::stable_sort(row.begin(),row.end(),[&](int i,int j){return units[i].box.x<units[j].box.x;});
            for (auto i:row) append(units[i],blocks,out);
        }
        return;
    }
    std::vector<int> left,right;
    int bottom=-1;
    auto flush=[&]{
        read(blocks,units,left,h,depth+1,out);
        read(blocks,units,right,h,depth+1,out);
        left.clear(); right.clear();
        bottom=-1;
    };
    for (auto i:ids) {
        auto r=units[i].box;
        // An isolated right-aligned byline precedes *both* columns. A note
        // separated from both columns by white space follows them.
        if (bottom>=0 && r.y-bottom>h &&
            (left.empty() || right.empty() || blocks[units[i].block].kind==Kind::footnote)) flush();
        bottom=std::max(bottom,r.bottom());
        if (r.right()<=cut) left.push_back(i);
        else if (r.x>=cut) right.push_back(i);
        else {
            // Wide titles, tables and illustrations interrupt both columns.
            flush();
            append(units[i],blocks,out);
        }
    }
    flush();
}

} // namespace reading

inline std::vector<int> orderBlocks(const Page& page,std::vector<Block>& blocks) {
    using namespace reading;
    const int h=bodyHeight(page,blocks);
    std::vector<std::vector<int>> children(blocks.size());
    std::vector<bool> attached(blocks.size(),false), editable(blocks.size(),false);
    std::vector<std::u32string> labels;
    labels.reserve(blocks.size());
    for (const auto& block:blocks) labels.push_back(label(block.text));
    for (int i=0;i<int(blocks.size());++i) {
        auto& b=blocks[i];
        editable[i]=b.kind==Kind::text;
        if (!editable[i] && b.kind!=Kind::caption) continue;
        auto expected=captionType(labels[i]);
        bool named=expected!=Kind::text || b.kind==Kind::caption;
        if (named || (!labels[i].empty() && labels[i].size()<=36 && b.box.h<h*.91)) {
            int parent=nearMedia(blocks,i,expected,h,named);
            if (parent>=0) {
                children[parent].push_back(i);
                attached[i]=true;
                b.kind=Kind::caption;
                continue;
            }
        }
        if (editable[i]) b.kind=classify(page,blocks,i,labels[i],h);
    }
    std::vector<Unit> units;
    std::vector<int> head,body,tail,result;
    for (int i=0;i<int(blocks.size());++i) {
        if (attached[i]) continue;
        auto b=blocks[i].box;
        auto& c=children[i];
        std::stable_sort(c.begin(),c.end(),[&](int a,int d){return blocks[a].box.y<blocks[d].box.y;});
        for (auto j:c) {
            auto r=blocks[j].box;
            int y=std::min(r.y,b.y);
            b.h=std::max(b.bottom(),r.bottom())-y;
            b.y=y;
        }
        auto k=blocks[i].kind;
        auto& group=(k==Kind::header || (k==Kind::pageNumber && b.cy()<page.h/2)) ? head :
                    (k==Kind::footer || k==Kind::pageNumber) ? tail : body;
        group.push_back(int(units.size()));
        units.push_back({b,i,std::move(c)});
    }
    for (auto group:{&head,&body,&tail}) {
        std::stable_sort(group->begin(),group->end(),[&](int i,int j){
            auto& a=units[i].box; auto& b=units[j].box;
            return std::tie(a.y,a.x)<std::tie(b.y,b.x);
        });
        reading::read(blocks,units,*group,h,group==&body ? 0 : 6,result);
    }

    // Classify continuations only after sorting: the next line in a column can
    // be dozens of elements away in the detector's raw, row-major sequence.
    bool references=false;
    int prev=-1;
    for (int i:result) {
        auto& b=blocks[i];
        if (b.kind==Kind::heading || b.kind==Kind::title)
            references=labels[i]==U"参考文献" || labels[i]==U"參考文獻" ||
                       labels[i]==U"references" || labels[i]==U"bibliography";
        if (editable[i] && b.kind==Kind::text) {
            if (references) b.kind=Kind::reference;
            else if (prev>=0 && blocks[prev].kind==Kind::footnote && b.box.h<h*.95) {
                auto a=blocks[prev].box;
                if (b.box.y>=a.cy() && b.box.y-a.bottom()<=h && overlap(a,b.box)>0)
                    b.kind=Kind::footnote;
            }
        }
        prev=i;
    }
    return result;
}
} // namespace cheese
