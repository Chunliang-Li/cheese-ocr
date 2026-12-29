// SPDX-License-Identifier: AGPL-3.0-only
// Image region proposals for the Mac layout pipeline. No OCR or network calls.
#pragma once
#include "LayoutTypes.hpp"

namespace cheese {
namespace figure_detail {

inline int overlap(int a, int b, int c, int d) {
    return std::max(0, std::min(b,d)-std::max(a,c));
}
inline int common(Rect a, Rect b) {
    return overlap(a.x,a.right(),b.x,b.right()) * overlap(a.y,a.bottom(),b.y,b.bottom());
}
inline Rect united(Rect a, Rect b) {
    const int x = std::min(a.x,b.x), y = std::min(a.y,b.y);
    return {x,y,std::max(a.right(),b.right())-x,std::max(a.bottom(),b.bottom())-y};
}
inline Rect clipped(Rect b, int w, int h, int pad=0) {
    int x=std::max(0,b.x-pad), y=std::max(0,b.y-pad);
    return {x,y,std::max(0,std::min(w,b.right()+pad)-x),
                std::max(0,std::min(h,b.bottom()+pad)-y)};
}

// Match numbered captions only. The prefix 图 alone also occurs in body text.
inline bool caption(const std::string &s) {
    std::string key;
    for (unsigned char c : s) {
        if (c<=32 || c=='.') continue;
        key+=char(c>='A' && c<='Z' ? c+32 : c);
        if (key.size()>48) break;
    }
    for (auto prefix: {"附图","附圖","图版","圖版","图","圖","插图","照片","figure","fig","plate","chart","photo","map"}) {
        if (key.find(prefix)!=0) continue;
        const auto tail=key.substr(std::char_traits<char>::length(prefix));
        if (!tail.empty() && tail.front()>='0' && tail.front()<='9') return true;
        for (auto number : {"一","二","三","四","五","六","七","八","九","十","１","２","３","４","５","６","７","８","９"})
            if (tail.find(number)==0) return true;
    }
    return false;
}

inline int scale(const Page &p) {
    const int side=std::min(p.w,p.h);
    std::vector<int> heights;
    for (auto r:p.lines) if (r.h>=4 && r.h<side/12 && r.w>=2*r.h) heights.push_back(r.h);
    if (heights.empty()) return std::max(6,side/44);
    auto mid=heights.begin()+heights.size()/2;
    std::nth_element(heights.begin(),mid,heights.end());
    return std::clamp(*mid,std::max(5,side/120),std::max(8,side/20));
}

inline int paperThreshold(const Page& p) {
    int hist[256]={}, n=0;
    const int step=std::max(1,std::min(p.w,p.h)/160);
    for (int y=0;y<p.h;y+=step) for (int x=0;x<p.w;x+=step)
        ++hist[p.gray[y*p.w+x]], ++n;
    int k=255;
    for (int count=0;k>0 && (count+=hist[k])*8<n;--k) {}
    return std::clamp(k-35,150,220);
}

// Mask ordinary OCR and known tables on a coarse grid BEFORE finding connected
// components. In particular a row of glyphs does not connect neighboring figures.
struct Grid {
    const Page &p;
    int t, nx, ny, threshold;
    std::vector<uint8_t> tile; // 0 paper, 1 ink, 2 excluded, 3 visited ink

    Grid(const Page &page, int em) : p(page), t(std::max({2,em/6,(std::max(p.w,p.h)+1799)/1800})),
        nx((p.w+t-1)/t), ny((p.h+t-1)/t), threshold(paperThreshold(p)), tile(nx*ny,0) {}

    void exclude(Rect box, int padding) {
        auto b=clipped(box,p.w,p.h,padding);
        if (b.w==0 || b.h==0) return;
        for (int y=b.y/t;y*t<b.bottom();++y)
            for (int x=b.x/t;x*t<b.right();++x) tile[y*nx+x]=2;
    }
    void sample() {
        const int edge=std::max(2,std::min(p.w,p.h)/65);
        for (int r=0;r<ny;++r) for (int c=0;c<nx;++c) {
            const int left=c*t, top=r*t;
            if (tile[r*nx+c]==2 || left<edge || top<edge ||
                left+t>p.w-edge || top+t>p.h-edge) continue;
            int count=0;
            for (int y=top;y<top+t;++y) {
                const uint8_t* row=p.gray+y*p.w+left;
                for (int x=0;x<t;++x) count+=row[x]<threshold;
            }
            if (count>=std::max(1,t*t/40)) tile[r*nx+c]=1;
        }
    }
    // Demand an actual connected graphic at more than the printed glyph scale.
    // Do not first dilate across line breaks, which would merge missed prose.
    std::vector<Rect> components(int em) {
        std::vector<Rect> out;
        std::vector<int> queue;
        for (int k=0;k<nx*ny;++k) {
            if (tile[k]!=1) continue;
            queue.clear(); queue.push_back(k); tile[k]=3;
            int l=k%nx,r=l,top=k/nx,bottom=top;
            for (size_t i=0;i<queue.size();++i) {
                int x=queue[i]%nx,y=queue[i]/nx;
                l=std::min(l,x); r=std::max(r,x); top=std::min(top,y); bottom=std::max(bottom,y);
                for (int a=y-1;a<=y+1;++a) for (int b=x-1;b<=x+1;++b) {
                    // The outermost tile on each side is always unoccupied.
                    auto& state=tile[a*nx+b];
                    if (state==1) { state=3; queue.push_back(a*nx+b); }
                }
            }
            Rect box={l*t,top*t,(r-l+1)*t,(bottom-top+1)*t};
            if (box.h<2*em || (box.w<em && box.h<3*em)) continue;
            if (box.h>p.h*.8 && box.w<2*em) continue; // gutter or binding
            if (box.h>p.h*.92 && box.w>p.w*.92 && queue.size()*t*t<box.area()*.12) continue;
            out.push_back(box);
        }
        return out;
    }
};

inline bool hasCaption(Rect b, const std::vector<Rect>& captions, int em) {
    for (auto c: captions) {
        const int gap=std::max(c.y-b.bottom(),b.y-c.bottom());
        if (gap>=-em/3 && gap<=3*em &&
            overlap(b.x,b.right(),c.x,c.right())>=.5*std::min(b.w,c.w)) return true;
    }
    return false;
}

inline bool canJoin(Rect a, Rect b, int em) {
    const int dx=std::max(a.x-b.right(),b.x-a.right());
    const int dy=std::max(a.y-b.bottom(),b.y-a.bottom());
    if (dx<0 && dy<0) return true;
    // Reconnect axes and aligned bars, without fusing adjacent large photos.
    if (std::min(a.w,b.w)<=2*em && dy<-em && dx<=2*em &&
        std::abs(a.bottom()-b.bottom())<=em) return true;
    return dx<=em/2 && dy<=em/2 && std::min(a.area(),b.area())<12*em*em;
}

inline int bands(const std::vector<int>& projection, double limit) {
    bool high=false; int result=0;
    for (int n:projection) {
        if (!high && n>=limit) ++result;
        high=n>=limit;
    }
    return result;
}

// Pixel projections distinguish photos/graphics from ruled grids, page frames,
// and columns of words that touch in the downsampled component map.
inline bool visual(const Grid &g, Rect b, int em, bool captioned) {
    if (b.w<(captioned?3:4)*em || b.h<(captioned?2:3)*em || b.w>12*b.h || b.h>7*b.w)
        return false;
    std::vector<int> xs(b.w),ys(b.h);
    int ink=0,mids=0,center=0;
    for (int y=0;y<b.h;++y) {
        const auto *row=g.p.gray+(y+b.y)*g.p.w+b.x;
        for (int x=0;x<b.w;++x) {
            if (row[x]>=g.threshold || g.tile[((y+b.y)/g.t)*g.nx+(x+b.x)/g.t]==2) continue;
            ++xs[x]; ++ys[y]; ++ink;
            mids+=row[x]>36;
            center+=x>b.w/12 && x<11*b.w/12 && y>b.h/12 && y<11*b.h/12;
        }
    }
    if (ink<(captioned?.003:.007)*b.area() || center<.035*ink) return false;
    const double fill=double(ink)/b.area();
    if (bands(xs,.78*b.h)>=3 && bands(ys,.78*b.w)>=3 && fill<.65 && !captioned) return false;
    int blank=0, run=0, longest=0;
    for (int v:ys) {
        if (v==0) ++blank,run=0;
        else longest=std::max(longest,++run);
    }
    if (blank>.18*b.h || longest<1.55*em) return false;
    if (captioned) return true;
    if (b.y<.025*g.p.h || b.bottom()>.975*g.p.h) return false;
    const bool textured=fill>.32 && (mids>.22*ink || fill>.54);
    const bool stroke=(*std::max_element(xs.begin(),xs.end())>.48*b.h ||
                       *std::max_element(ys.begin(),ys.end())>.60*b.w);
    return textured || stroke || (longest>.90*b.h && fill<.23 && b.area()>=30*em*em);
}

} // namespace figure_detail

inline std::vector<Rect> findFigures(const Page& page, const std::vector<Table>& tables,
                                     const std::vector<std::string>& texts) {
    using namespace figure_detail;
    if (!page.gray || page.w<24 || page.h<24 || int64_t(page.w)*page.h>100000000 ||
        page.w>65535 || page.h>65535) return {};
    const int em=scale(page);
    Grid grid(page,em);
    std::vector<Rect> captions, labels, barriers, figures;
    for (const Table& table:tables) {
        grid.exclude(table.box,em/4);
        barriers.push_back(table.box);
    }
    const auto tableCount=barriers.size();
    for (size_t i=0;i<page.lines.size();++i) {
        const Rect b=clipped(page.lines[i],page.w,page.h);
        if (!b.area()) continue;
        const bool cap=i<texts.size() && caption(texts[i]);
        if (cap) captions.push_back(b);
        if (b.h>3*em && !cap) continue; // oversized OCR hallucination over a photo
        grid.exclude(b,0);
        if (cap || b.w>3*em || b.h>em*1.3) barriers.push_back(b);
        else labels.push_back(b);
    }
    grid.sample();
    auto regions=grid.components(em);
    if (regions.size()>1000) return {}; // pathological masks, prefer retaining text
    std::sort(regions.begin(),regions.end(),[](Rect a,Rect b){return a.area()>b.area();});
    for (size_t i=0;i<regions.size();++i) {
        Rect b=regions[i];
        if (!b.area()) continue;
        bool changed;
        do {
            changed=false;
            for (size_t j=i+1;j<regions.size();++j) {
                auto &other=regions[j];
                if (!other.area() || !canJoin(b,other,em)) continue;
                const Rect merged=united(b,other);
                if (std::any_of(captions.begin(),captions.end(),[&](Rect c){return common(merged,c)>0;})) continue;
                b=merged; other={}; changed=true;
            }
        } while (changed);
        const bool cap=hasCaption(b,captions,em);
        if (!visual(grid,b,em,cap)) continue;
        Rect crop=clipped(b,page.w,page.h,std::max(1,em/6));
        // Short tick labels next to axes can lie outside the ink extent.
        // In the absence of a caption, require more than one such label.
        std::vector<Rect> ticks;
        for (Rect label:labels) {
            if (common(label,b)==label.area()) continue;
            const bool side=label.cy()>b.y && label.cy()<b.bottom() &&
                std::max(b.x-label.right(),label.x-b.right())<=em/2;
            const bool below=label.cx()>b.x && label.cx()<b.right() &&
                label.y>=b.bottom()-em/4 && label.y<=b.bottom()+em/2;
            if ((side || below) && label.h<=em) ticks.push_back(label);
        }
        if (cap || ticks.size()>1)
            for (Rect label:ticks) crop=united(crop,label);
        bool conflict=false;
        int annotationArea=0;
        for (size_t j=0;j<barriers.size();++j) {
            const Rect line=barriers[j];
            if (!common(crop,line)) continue;
            if (line.bottom()<=b.y) { crop.h=crop.bottom()-line.bottom(); crop.y=line.bottom(); }
            else if (line.y>=b.bottom()) crop.h=line.y-crop.y;
            else if (line.right()<=b.x) { crop.w=crop.right()-line.right(); crop.x=line.right(); }
            else if (line.x>=b.right()) crop.w=line.x-crop.x;
            else {
                // A short annotation completely enclosed in a drawing can be
                // wider than a tick label. Never swallow captions or prose.
                const bool enclosed=line.x>b.x && line.right()<b.right() &&
                    line.y>b.y && line.bottom()<b.bottom();
                if (j<tableCount || !enclosed || line.h>em*1.3 || line.w>8*em ||
                    line.w>b.w*.56 || std::any_of(captions.begin(),captions.end(),
                        [&](Rect c){return common(c,line)>0;})) {
                    conflict=true; break;
                }
                annotationArea+=line.area();
                if (annotationArea>.12*b.area()) { conflict=true; break; }
            }
        }
        if (!conflict && crop.area()) figures.push_back(crop);
    }
    std::sort(figures.begin(),figures.end(),[](Rect a, Rect b){return a.y!=b.y?a.y<b.y:a.x<b.x;});
    return figures;
}
} // namespace cheese
