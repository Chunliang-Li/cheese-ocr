// SPDX-License-Identifier: AGPL-3.0-only
#pragma once
#include "LayoutTypes.hpp"
#include <numeric>
#include <utility>

// Local table geometry for horizontal documents. Coordinates are in original
// pixels, with half-open intervals and a top-left origin. No text is synthesized.
namespace cheese {
namespace grid_detail {

inline int median(std::vector<int> values, int fallback) {
    if (values.empty()) return fallback;
    auto middle = values.begin() + values.size()/2;
    std::nth_element(values.begin(), middle, values.end());
    return *middle;
}

struct Image {
    const Page& p;
    int em, threshold;
    explicit Image(const Page& page) : p(page) {
        std::vector<int> heights;
        for (auto b : p.lines)
            if (b.h >= 4 && b.w > 0 && b.h <= std::max(32, p.h/4)) heights.push_back(b.h);
        em = std::clamp(median(heights, std::min(p.w,p.h)/40), 7, 128);
        threshold = 200;
        if (!p.gray) return;
        // A pale gray scan may not have a pure white background.
        int histogram[256] = {}, n = 0;
        const int step = std::max(1, std::max(p.w,p.h)/400);
        for (int y=0; y<p.h; y+=step)
            for (int x=0; x<p.w; x+=step) {
                ++histogram[p.gray[size_t(y)*p.w+x]];
                ++n;
            }
        int target = n*8/10;
        for (int i=0; i<256; ++i) {
            target -= histogram[i];
            if (target < 0) { threshold = std::clamp(i-37, 60, 222); break; }
        }
    }

    bool dark(int x, int y) const { return p.gray[size_t(y)*p.w+x] < threshold; }
};

// A candidate ink run and the band occupied by its stroke thickness.
struct Rule {
    int first, last, lo, hi;
    int pos() const { return (first+last)/2; }
};

inline std::vector<Rule> rules(const Image& im, bool horizontal) {
    const int major = horizontal ? im.p.w : im.p.h;
    const int minor = horizontal ? im.p.h : im.p.w;
    const int minLen = std::max(9,std::min(major/18, horizontal ? im.em*3/2 : im.em));
    const int bridge = std::clamp(im.em/14,1,3);
    std::vector<Rule> finished, active;
    // Merge adjacent ink runs into strokes. Reject solid illustrations and
    // filled glyphs by thickness/aspect rather than by an absolute length.
    auto finish = [&](const Rule& r) {
        const int thick = r.last-r.first+1, span = r.hi-r.lo+1;
        if (thick <= std::max(4, im.em/3) && span >= 4*thick) finished.push_back(r);
    };
    for (int j=0; j<minor; ++j) {
        std::vector<Rule> current;
        size_t prev = 0;
        int start = -1, end = -1, count = 0;
        auto emit = [&] {
            if (end-start+1 < minLen || count*5 < 4*(end-start+1)) return;
            Rule r{j,j,start,end};
            while (prev < active.size() && active[prev].hi < start) finish(active[prev++]);
            if (prev < active.size()) {
                const Rule& a = active[prev];
                const int match = std::min(a.hi,end)-std::max(a.lo,start)+1;
                if (match*2 >= std::max(end-start+1,a.hi-a.lo+1)) {
                    r = {a.first,j,std::min(a.lo,start),std::max(a.hi,end)};
                    ++prev;
                }
            }
            current.push_back(r);
        };
        for (int k=0; k<major; ++k) {
            if (!(horizontal ? im.dark(k,j) : im.dark(j,k))) continue;
            if (start>=0 && k-end>bridge+1) { emit(); start=-1; count=0; }
            if (start<0) start=k;
            end=k;
            ++count;
        }
        if (start>=0) emit();
        while (prev<active.size()) finish(active[prev++]);
        active.swap(current);
        if (finished.size()>100000) return {}; // Pathological raster or halftone.
    }
    for (auto& r : active) finish(r);
    std::sort(finished.begin(), finished.end(), [](auto& a, auto& b){
        return a.pos()==b.pos() ? a.lo<b.lo : a.pos()<b.pos();
    });
    // Join short scanning defects in otherwise substantial collinear runs
    // before pruning dangling strokes at the outside of a table.
    std::vector<Rule> joined;
    for (auto r : finished) {
        if (!joined.empty() && joined.back().pos()==r.pos() &&
            r.lo-joined.back().hi-1<=std::clamp(im.em/3,3,8)) {
            joined.back().hi=std::max(joined.back().hi,r.hi);
        } else joined.push_back(r);
    }
    return joined;
}

struct Axis {
    int pos, inset;
    std::vector<Rule> spans;
    bool covers(int a, int b) const {
        // Count union length, not overlapping antialias strokes twice.
        int covered=0, next=a;
        for (auto& s : spans) {
            if (s.lo>=b) break;
            covered += std::max(0,std::min(b,s.hi+1)-std::max(next,s.lo));
            next = std::max(next,s.hi+1);
        }
        return covered*5 >= (b-a)*3;
    }
};

inline std::vector<Axis> axes(std::vector<Rule> src, int tol) {
    std::sort(src.begin(),src.end(),[](auto& a, auto& b){return a.pos()<b.pos();});
    std::vector<Axis> out;
    for (auto& s : src) {
        if (out.empty() || s.pos()-out.back().pos>tol) out.push_back({s.pos(),1,{}});
        out.back().spans.push_back(s);
    }
    for (auto& a : out) {
        a.pos = (a.spans.front().pos()+a.spans.back().pos()+1)/2;
        for (auto& r : a.spans)
            a.inset = std::max({a.inset, a.pos-r.first+1, r.last-a.pos+1});
        std::sort(a.spans.begin(),a.spans.end(),[](auto& l,auto& r){return l.lo<r.lo;});
    }
    return out;
}

inline void grid(const std::vector<Axis>& xs, const std::vector<Axis>& ys, std::vector<Table>& output) {
    const int C=int(xs.size())-1, R=int(ys.size())-1;
    if (C<2 || R<2 || C>128 || R>512 || C*R>8192) return;
    std::vector<uint8_t> vertical((C+1)*R), horizontal((R+1)*C);
    int outer=0, occupied=0;
    for (int y=0; y<R; ++y)
        for (int x=0; x<=C; ++x) {
            bool wall=xs[x].covers(ys[y].pos,ys[y+1].pos);
            vertical[y*(C+1)+x]=wall;
            occupied+=wall;
            if (x==0 || x==C) outer+=wall;
        }
    for (int y=0; y<=R; ++y)
        for (int x=0; x<C; ++x) {
            bool wall=ys[y].covers(xs[x].pos,xs[x+1].pos);
            horizontal[y*C+x]=wall;
            occupied+=wall;
            if (y==0 || y==R) outer+=wall;
        }
    if (outer*5 < 4*(2*R+2*C) || occupied*2 < (C+1)*R+(R+1)*C) return;
    Table t;
    t.box={xs.front().pos,ys.front().pos,xs.back().pos-xs.front().pos+1,ys.back().pos-ys.front().pos+1};
    t.rows=R; t.cols=C; t.ruled=true;
    // Missing inner walls imply spans. Grow rectangles without overlapping
    // previously assigned cells, even when a damaged scan has L-shaped gaps.
    std::vector<uint8_t> used(R*C);
    for (int r=0; r<R; ++r) for (int c=0; c<C; ++c) {
        if (used[r*C+c]) continue;
        int end=c+1, bot=r+1;
        while (end<C && !used[r*C+end] && !vertical[r*(C+1)+end]) ++end;
        while (bot<R) {
            bool join=true;
            for (int j=c; j<end; ++j)
                if (used[bot*C+j] || horizontal[bot*C+j] || (j>c && vertical[bot*(C+1)+j])) {
                    join=false;
                    break;
                }
            if (!join) break;
            ++bot;
        }
        for (int i=r; i<bot; ++i) for (int j=c; j<end; ++j) used[i*C+j]=1;
        int x=xs[c].pos+xs[c].inset, y=ys[r].pos+ys[r].inset;
        int right=xs[end].pos-xs[end].inset+1, bottom=ys[bot].pos-ys[bot].inset+1;
        if (right<=x || bottom<=y) return;
        t.cells.push_back({{x,y,right-x,bottom-y},r,c,bot-r,end-c});
    }
    if (t.cells.size()>=3) output.push_back(std::move(t));
}

inline std::vector<Table> ruled(const Image& im) {
    if (!im.p.gray) return {};
    auto hs=rules(im,true);
    if (hs.size()<3) return {};
    auto vs=rules(im,false);
    if (vs.size()<3) return {};
    const int H=int(hs.size()), N=H+int(vs.size());
    const int tolerance=std::clamp(im.em/5,2,7);
    std::vector<std::vector<int>> edges(N);
    int visits=0;
    for (int i=0; i<H; ++i) {
        const auto& h=hs[i];
        auto it=std::lower_bound(vs.begin(),vs.end(),h.lo-tolerance,[](auto& r,int x){return r.pos()<x;});
        for (; it!=vs.end() && it->pos()<=h.hi+tolerance; ++it) {
            if (++visits>4000000) return {};
            if (it->lo>h.pos()+tolerance || it->hi<h.pos()-tolerance) continue;
            int j=H+int(it-vs.begin());
            edges[i].push_back(j);
            edges[j].push_back(i);
        }
    }
    // Peel non-grid strokes: every retained stroke must intersect at least two
    // other retained perpendicular strokes. Then isolate independent tables.
    std::vector<int> degree(N), queue;
    for (int i=0; i<N; ++i) {
        degree[i]=int(edges[i].size());
        if (degree[i]<2) queue.push_back(i);
    }
    for (size_t i=0; i<queue.size(); ++i)
        for (int v : edges[queue[i]]) if (--degree[v]==1) queue.push_back(v);
    std::vector<Table> out;
    for (int i=0; i<N; ++i) {
        if (degree[i]<2) continue;
        std::vector<Rule> x,y;
        queue.assign(1,i);
        degree[i]=0;
        for (size_t j=0; j<queue.size(); ++j) {
            const int u=queue[j];
            if (u<H) y.push_back(hs[u]); else x.push_back(vs[u-H]);
            for (int v : edges[u]) if (degree[v]>=2) {
                queue.push_back(v);
                degree[v]=0;
            }
        }
        if (x.size()>=3 && y.size()>=3)
            grid(axes(x,tolerance),axes(y,tolerance),out);
    }
    return out;
}

// Convert a broad detector box that contains several cells to shorter boxes.
// Only column gaps substantially wider than inter-word spaces are split.
inline void splitInk(const Image& im, Rect b, std::vector<Rect>& out) {
    if (!im.p.gray || b.w < 2*b.h) { out.push_back(b); return; }
    int start=-1, end=-1;
    int gap=std::max(5,std::min(b.h,im.em));
    const auto before=out.size();
    auto finish = [&] {
        if (start>=0 && end>=start) out.push_back({start,b.y,end-start+1,b.h});
    };
    for (int x=b.x; x<b.right(); ++x) {
        int ink=0;
        for (int y=b.y; y<b.bottom(); ++y) if (im.dark(x,y)) ++ink;
        if (ink < std::max(1,b.h/25)) continue;
        if (start>=0 && x-end>gap) { finish(); start=-1; }
        if (start<0) start=x;
        end=x;
    }
    finish();
    if (out.size()==before) out.push_back(b);
}

struct Row {
    std::vector<Rect> parts;
    int top, bottom;
    int cy() const {return (top+bottom)/2;}
};

inline std::vector<Row> textRows(const Image& im, const std::vector<Table>& tables) {
    std::vector<Rect> atoms;
    for (auto b : im.p.lines) {
        int x=std::max(0,b.x), y=std::max(0,b.y);
        b={x,y,std::min(im.p.w,b.right())-x,std::min(im.p.h,b.bottom())-y};
        if (b.w<1 || b.h<3 || b.h>im.em*3) continue;
        bool inside=false;
        for (auto& table : tables) {
            const auto& t=table.box;
            if (b.cx()>=t.x && b.cx()<t.right() && b.cy()>=t.y && b.cy()<t.bottom()) {
                inside=true;
                break;
            }
        }
        if (!inside) splitInk(im,b,atoms);
    }
    std::sort(atoms.begin(),atoms.end(),[](auto& a,auto& b){return a.cy()<b.cy();});
    std::vector<Row> rows;
    for (auto b : atoms) {
        if (rows.empty() || b.cy()-rows.back().cy()>std::max(2,std::min(b.h,im.em)/2))
            rows.push_back({{},b.y,b.bottom()});
        Row& r=rows.back();
        r.parts.push_back(b);
        r.top=std::min(r.top,b.y);
        r.bottom=std::max(r.bottom,b.bottom());
    }
    for (auto& r : rows) {
        auto& parts=r.parts;
        std::sort(parts.begin(),parts.end(),[](auto& a,auto& b){return a.x<b.x;});
        std::vector<Rect> merged;
        for (auto b : parts) {
            if (merged.empty() || b.x-merged.back().right()>=std::max(3,im.em/2)) merged.push_back(b);
            else {
                auto& a=merged.back();
                a.w=std::max(a.right(),b.right())-a.x;
            }
        }
        parts.swap(merged);
    }
    return rows;
}

// Fit left-, right- or center-aligned columns. Missing columns may be skipped,
// but every actual text group must map to exactly one increasing column.
inline bool match(const Row& seed, const Row& r, int em, std::vector<int>& ids) {
    if (r.parts.size()>seed.parts.size()) return false;
    int last=-1;
    for (auto b : r.parts) {
        int best=-1, distance=std::max(3,em*3/4)+1;
        for (int i=last+1; i<int(seed.parts.size()); ++i) {
            auto a=seed.parts[i];
            int d=std::min({std::abs(a.x-b.x),std::abs(a.cx()-b.cx()),std::abs(a.right()-b.right())});
            if (d<distance) {distance=d; best=i;}
        }
        if (best<0) return false;
        ids.push_back(best);
        last=best;
    }
    return true;
}

inline Table infer(const Image& im, const std::vector<Row>& rows, int first, int end, const Row& seed) {
    const int C=int(seed.parts.size()), R=end-first, em=im.em;
    if (R<3 || C<2 || C>128 || R>512 || R*C>8192) return {};
    std::vector<int> lo(C,im.p.w), hi(C), pitches;
    std::vector<std::vector<int>> widths(C);
    int occupied=0, dense=0;
    long long totalWidth=0;
    for (int i=first; i<end; ++i) {
        std::vector<int> ids;
        if (!match(seed,rows[i],em,ids)) return {};
        if (i>first) pitches.push_back(rows[i].cy()-rows[i-1].cy());
        if (ids.size()>=2) ++dense;
        for (int j=0; j<int(ids.size()); ++j) {
            int c=ids[j];
            auto b=rows[i].parts[j];
            lo[c]=std::min(lo[c],b.x);
            hi[c]=std::max(hi[c],b.right());
            widths[c].push_back(b.w);
            totalWidth+=b.w;
            ++occupied;
        }
    }
    if (dense<3 || occupied*2<R*C) return {};
    const int pitch=median(pitches,em);
    for (int d : pitches) if (d*2<pitch || d*2>pitch*3+em) return {};
    int narrow=im.p.w, wide=0, repeated=0, gap=im.p.w;
    for (int j=0; j<C; ++j) {
        int w=median(widths[j],0);
        narrow=std::min(narrow,w);
        wide=std::max(wide,w);
        if (widths[j].size()>=2) ++repeated;
        if (j>0) gap=std::min(gap,lo[j]-hi[j-1]);
    }
    if (gap<std::max(3,em/2) || repeated*4<C*3) return {};
    // Newspaper columns and parallel running prose have wide text blocks,
    // almost no unused horizontal space and long lines on both sides.
    const double fill=double(totalWidth)/(double(R)*(hi.back()-lo.front()));
    if (C==2) {
        if (gap<em || narrow>6*em || wide>10*em || fill>0.74) return {};
        if (R==3 && (narrow>4*em || gap*2<3*em)) return {};
    } else if (narrow>8*em || (fill>0.86 && wide>5*em)) return {};

    std::vector<int> xs(C+1), ys(R+1);
    int px=std::max(1,std::min(em/2,gap/2)), py=std::max(1,(pitch-em)/2);
    xs[0]=std::max(0,lo[0]-px);
    xs[C]=std::min(im.p.w,hi.back()+px);
    ys[0]=std::max(0,rows[first].top-py);
    ys[R]=std::min(im.p.h,rows[end-1].bottom+py);
    for (int j=1; j<C; ++j) xs[j]=(hi[j-1]+lo[j])/2;
    for (int i=1; i<R; ++i) ys[i]=(rows[first+i-1].bottom+rows[first+i].top)/2;
    Table t;
    t.box={xs[0],ys[0],xs[C]-xs[0],ys[R]-ys[0]};
    t.rows=R; t.cols=C;
    for (int i=0; i<R; ++i) for (int j=0; j<C; ++j) {
        if (xs[j+1]<=xs[j] || ys[i+1]<=ys[i]) return {};
        t.cells.push_back({{xs[j],ys[i],xs[j+1]-xs[j],ys[i+1]-ys[i]},i,j,1,1});
    }
    return t;
}

inline void unruled(const Image& im,std::vector<Table>& output) {
    auto rows=textRows(im,output);
    const int n=int(rows.size());
    if (n<3) return;
    std::vector<int> seeds(n);
    std::iota(seeds.begin(),seeds.end(),0);
    std::stable_sort(seeds.begin(),seeds.end(),[&](int a,int b){return rows[a].parts.size()>rows[b].parts.size();});
    std::vector<uint8_t> used(n);
    auto keep = [&](int a,int b,const Row& seed) {
        Table t=infer(im,rows,a,b,seed);
        if (t.cells.empty()) return;
        for (const auto& old : output) {
            const auto& box=old.box;
            int w=std::min(box.right(),t.box.right())-std::max(box.x,t.box.x);
            int h=std::min(box.bottom(),t.box.bottom())-std::max(box.y,t.box.y);
            if (w>0 && h>im.em/2) return;
        }
        output.push_back(std::move(t));
        std::fill(used.begin()+a,used.begin()+b,1);
    };
    // When no row is complete, project the ink intervals of several rows
    // together. Only persistent empty gutters can separate the columns.
    for (int a=0; a<n;) {
        if (rows[a].parts.size()<2) { ++a; continue; }
        int b=a+1;
        while (b<n && rows[b].parts.size()>=2 && rows[b].cy()-rows[b-1].cy()<=im.em*7/2) ++b;
        if (b-a>=3 && b-a<=512) {
            std::vector<Rect> spans;
            size_t fullest=0;
            for (int i=a; i<b; ++i) {
                fullest=std::max(fullest,rows[i].parts.size());
                spans.insert(spans.end(),rows[i].parts.begin(),rows[i].parts.end());
            }
            std::sort(spans.begin(),spans.end(),[](auto l,auto r){return l.x<r.x;});
            Row combined{};
            for (auto r : spans) {
                if (combined.parts.empty() || r.x-combined.parts.back().right()>=im.em/2)
                    combined.parts.push_back(r);
                else {
                    Rect& prior=combined.parts.back();
                    prior.w=std::max(prior.right(),r.right())-prior.x;
                }
            }
            if (combined.parts.size()>fullest) keep(a,b,combined);
        }
        a=b;
    }
    for (int s : seeds) {
        const auto& seed=rows[s];
        if (seed.parts.size()<2) break;
        if (used[s] || seed.parts.size()>128) continue;
        auto compatible = [&](int i,int j) {
            if (used[i] || std::abs(rows[i].cy()-rows[j].cy())>im.em*7/2) return false;
            if (rows[i].parts.size()==1 && rows[j].parts.size()==1) return false;
            std::vector<int> ids;
            return match(seed,rows[i],im.em,ids);
        };
        int a=s,b=s+1;
        while (a>0 && compatible(a-1,a)) --a;
        while (b<n && compatible(b,b-1)) ++b;
        while (a<s && rows[a].parts.size()==1) ++a;
        while (b>s+1 && rows[b-1].parts.size()==1) --b;
        keep(a,b,seed);
    }
}
} // namespace grid_detail

inline std::vector<Table> findTables(const Page& page) {
    if (page.w<=0 || page.h<=0) return {};
    const grid_detail::Image im(page);
    auto result=grid_detail::ruled(im);
    grid_detail::unruled(im,result);
    std::sort(result.begin(),result.end(),[](const Table& a,const Table& b){
        return a.box.y==b.box.y ? a.box.x<b.box.x : a.box.y<b.box.y;
    });
    return result;
}
} // namespace cheese
