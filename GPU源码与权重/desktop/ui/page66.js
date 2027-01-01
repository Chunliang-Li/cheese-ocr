"use strict";
// The same nodes back the paper, line list, page text, Word and reflow views.
window.Page66 = (() => {
  const style = n => ({font:n.font || "", size:n.size || 0, bold:!!n.bold});
  const piece = (text,extra={}) => ({text,font:"",size:0,bold:false,align:"left",sources:[],...extra});
  const fragments = n => n.runs?.length ? n.runs : [{text:n.text,...style(n)}];
  const same = (a,b) => a.font===b.font && a.size===b.size && a.bold===b.bold;
  function merge(node, list) {
    const result=[];
    for(const run of list){
      if(!run.text)continue;
      const last=result.at(-1);
      if(last && same(last,run))last.text+=run.text;
      else result.push({...style(run),text:run.text});
    }
    node.text=result.map(r=>r.text).join("");
    if(result.length===1)Object.assign(node,style(result[0]));
    if(result.length>1)node.runs=result;else delete node.runs;
  }
  // Range offsets match DOM text nodes (UTF-16); OCR slices are Unicode code points.
  function cut(node,lo,hi){
    const out=[];let start=0;
    for(const r of fragments(node)){
      const end=start+r.text.length;
      if(start<hi&&end>lo)out.push({...r,text:r.text.slice(Math.max(0,lo-start),hi-start)});
      start=end;
    }
    return out;
  }
  function at(node,pos){
    return style(cut(node,Math.max(0,pos-1),Math.max(pos,1))[0]||node);
  }
  function format(node,lo,hi,delta){
    if(!(hi>lo)){
      Object.assign(node,delta);
      if(node.runs)merge(node,node.runs.map(r=>({...r,...delta})));
      return;
    }
    const boundaries=new Set([0,node.text.length]);
    for(const e of new Intl.Segmenter().segment(node.text))boundaries.add(e.index);
    while(lo>0&&!boundaries.has(lo))lo--;
    while(hi<node.text.length&&!boundaries.has(hi))hi++;
    merge(node,[...cut(node,0,lo),...cut(node,lo,hi).map(r=>({...r,...delta})),...cut(node,hi,node.text.length)]);
  }
  function replace(node,text){
    if(!node.runs){node.text=text;return;}
    let a=0,b=node.text.length,c=text.length;
    while(a<b&&a<c&&node.text[a]===text[a])a++;
    while(b>a&&c>a&&node.text[b-1]===text[c-1]){b--;c--;}
    if(a>0&&a<node.text.length&&isLow(node.text.charCodeAt(a)))a--;
    if(b<node.text.length&&isLow(node.text.charCodeAt(b))){b++;c++;}
    merge(node,[...cut(node,0,a),{text:text.slice(a,c),...at(node,a)},...cut(node,b,node.text.length)]);
  }
  const isLow=code=>code>=0xdc00 && code<=0xdfff;
  // A column of phonetic entries is not necessarily a table (e.g. a cropped page).
  // Size the group once instead of letting each short syllable fill its box.
  function phoneticColumns(blocks){
    const rows=blocks.filter(b=>{
      const t=b.text?.trim();
      return b.kind==="line"&&t&&Array.from(t).length<=56&&/^[［[(（【]/u.test(t)&&
        /[A-Za-zÀ-ʯ]/u.test(t)&&!/[㐀-鿿]/u.test(t);
    })
      .sort((a,b)=>a.box[1]-b.box[1]||a.box[0]-b.box[0]);
    const groups=[];
    for(const row of rows){
      const [x,t,,bottom]=row.box,h=bottom-t;let hit;
      for(let j=groups.length-1;j>=Math.max(0,groups.length-48);j--){
        const prior=groups[j], [l,y,,b]=prior.at(-1).box,unit=b-y;
        if(Math.abs(x-l)<unit*.45&&h>unit*.65&&h<unit*1.52&&t-y>unit*.65&&t-y<unit*2.35){hit=prior;break;}
      }
      if(hit)hit.push(row);else groups.push([row]);
    }
    for(const group of groups){
      if(group.length<3)continue;
      const heights=group.map(t=>t.box[3]-t.box[1]).sort((a,b)=>a-b);
      const em=heights[Math.floor(heights.length/2)]*.50;
      for(const row of group){row.column67=true;row.em=em;}
    }
  }
  function fromOCR(p,source){
    const blocks=[], {w:width,h:height}=p;
    const textOf=run=>{const s=source[run.i];return run.a==null?s:Array.from(s).slice(run.a,run.b).join("")};
    function readRuns(runs){
      let text="",last=0,previous=null;
      for(const r of runs){
        const line=r.line||0,part=textOf(r);
        if(text&&line!==last)text+="\n";
        else if(previous&&previous.i!==r.i&&/[A-Za-z0-9]$/.test(text)&&/^[A-Za-z0-9]/.test(part)){
          const left=p.boxes[previous.i],right=p.boxes[r.i];
          if(right[0]-left[2]>.14*Math.min(left[3]-left[1],right[3]-right[1]))text+=" ";
        }
        text+=part;last=line;previous=r;
      }
      return piece(text,{sources:[...new Set(runs.map(r=>r.i))]});
    }
    const line=i=>{
      const pitch=Math.min(height/Math.max(1,source.length),width/26),top=i*pitch;
      const box=p.boxes[i]||[width*.04,top,width*.96,top+pitch];
      const [x,y,r,b]=box;
      const centered=y<height*.22&&b-y>width*.045&&Math.abs((x+r)/2-width/2)<width*.035&&r-x<width*.82;
      blocks.push(piece(source[i],{kind:"line",role:centered?"heading":"body",align:centered?"center":"left",box,em:Math.min((b-y)*.8,width*.12),sources:[i]}));
    };
    for(const [idx,b] of p.blocks.entries()){
      if(b.kind==="table"){
        const cells=b.cells.map(c=>{
          const {r,c:col,rs,cs,vertical=false,diagonal=false,review=false,align}=c;
          return {...readRuns(c.runs),r,c:col,rs,cs,vertical,diagonal,review,align};
        });
        blocks.push({...structuredClone(b),cells});
      }else if(b.kind==="paragraph"){
        for(const row of b.lines){
          const y=Math.max(0,row.baseline-.9*b.em), bottom=Math.min(height,row.baseline+.24*b.em);
          const box=[row.x,y,row.right,Math.min(height,Math.max(y+1,bottom))];
          blocks.push({...readRuns(row.runs),kind:"paragraph",role:b.role,group:idx,em:b.em,box});
        }
      }else line(b.runs[0].i);
    }
    source.forEach((s,i)=>{if(!p.claimed.has(i))line(i)});
    phoneticColumns(blocks);
    for(const box of p.crops)blocks.push({kind:"figure",box});
    // Retain OCR reading order (including columns). Place later insertions by position.
    const order=b=>b.kind==="table"?b.cells.reduce((n,c)=>Math.min(n,c.sources[0]??Infinity),Infinity):b.sources?.[0]??Infinity;
    const anchored=blocks.filter(b=>Number.isFinite(order(b))).sort((a,b)=>order(a)-order(b));
    for(const b of blocks.filter(b=>!Number.isFinite(order(b))))place(anchored,b);
    return {version:1,width,height,blocks:anchored};
  }
  function place(blocks,b){
    const i=blocks.findIndex(n=>n.box[1]>b.box[1]+1);
    blocks.splice(i<0?blocks.length:i,0,b);
  }
  function createGrid(box,rows,cols){
    const [x,y,right,bottom]=box;
    const axis=(a,b,n)=>Array.from({length:n+1},(_,i)=>a+(b-a)*i/n);
    const cells=Array.from({length:rows*cols},(_,i)=>piece("",{r:Math.floor(i/cols),c:i%cols,rs:1,cs:1,align:"center"}));
    return {kind:"table",box,xs:axis(x,right,cols),ys:axis(y,bottom,rows),cells,header_rows:0,em:Math.min((bottom-y)/rows*.55,(right-x)/cols*.35),borderless_sides:[],added:true};
  }
  // A caret is a UTF-16 offset. Never separate a base letter from its tone marks.
  function cellBreak(text,offset){
    if(!Number.isInteger(offset)||offset<=0||offset>=text.length)return 0;
    const part=new Intl.Segmenter().segment(text).containing(offset-1);
    const end=part.index+part.segment.length;
    return end<text.length?end:0;
  }
  function insertCell(table,cell,below,offset,pageWidth){
    const k=below?"r":"c",span=k+"s",edges=below?table.ys:table.xs;
    const start=cell[k],end=start+cell[span],mid=(edges[start]+edges[end])/2;
    const split=cellBreak(cell.text,offset);
    let boundary=start+1;
    if(cell[span]>1){
      // Prefer an existing divider (OCR merged several tracks into one cell).
      for(let j=start+2;j<end;j++){
        if(Math.abs(edges[j]-mid)<Math.abs(edges[boundary]-mid))boundary=j;
      }
    }else{
      const across=(below?table.xs:table.ys).length-1;
      if(edges.length>(below?32767:63)||edges.length*across>65536)
        throw Error("无法再细分：表格最多 63 列、32767 行、65536 格");
      if(!(edges[start]<mid&&mid<edges[end])||(!below&&(mid-edges[start])*9360<pageWidth))
        throw Error("单元格太小，无法继续拆分");
      // Refine a track without resizing the table or cutting any other cell.
      edges.splice(boundary,0,mid);
      for(const other of table.cells){
        if(other[k]>=boundary)other[k]++;
        else if(other[k]+other[span]>=boundary)other[span]++;
      }
      if(below&&start<table.header_rows)table.header_rows++;
    }
    const next=piece("",{...style(cell),align:cell.align,vertical:!!cell.vertical,
      r:cell.r,c:cell.c,rs:cell.rs,cs:cell.cs});
    next[k]=boundary;next[span]=start+cell[span]-boundary;cell[span]=boundary-start;
    if(split){
      next.sources=[...cell.sources];next.review=!!cell.review;
      merge(next,cut(cell,split,cell.text.length));
      merge(cell,cut(cell,0,split));
    }
    table.cells.push(next);table.cells.sort((a,b)=>a.r-b.r||a.c-b.c);
    return next;
  }
  function gridEdit(table,cell,op,offset=0,pageWidth=table.xs.at(-1)){
    if(op==="addCellRight"||op==="addCellBelow")return insertCell(table,cell,op==="addCellBelow",offset,pageWidth);
    if(!["addRow","delRow","addCol","delCol"].includes(op))throw Error("未知表格操作");
    const row=op.endsWith("Row"),add=op.startsWith("add");
    const axis=row?"ys":"xs",k=row?"r":"c",span=k+"s",edges=table[axis].slice();
    const old=edges.length-1, n=old+(add?1:-1),at=cell[k]+(add?cell[span]:0);
    const across=table[row?"xs":"ys"].length-1;
    if(n<1||n*across>65536||(!row&&n>63))throw Error("需保留至少一行一列；表格最多 63 列，65536 格");
    const revised=[];
    for(const a of table.cells){
      const t={...a};
      if(add){
        if(t[k]>=at)t[k]++;else if(t[k]+t[span]>at)t[span]++;
      }else if(t[k]>at)t[k]--;
      else if(t[k]+t[span]>at){if(--t[span]===0)continue;}
      revised.push(t);
    }
    if(add){
      const occupied=new Set(),other=row?"c":"r";
      for(const t of revised)if(t[k]<at&&t[k]+t[span]>at){
        for(let i=0;i<t[other+"s"];i++)occupied.add(t[other]+i);
      }
      for(let j=0;j<across;j++)if(!occupied.has(j))revised.push(piece("",{r:row?at:j,c:row?j:at,rs:1,cs:1,align:"center"}));
    }
    const widths=edges.slice(1).map((v,i)=>v-edges[i]);
    widths.splice(at,add?0:1,...(add?[widths[at-1]]:[]));
    const factor=(edges.at(-1)-edges[0])/widths.reduce((a,b)=>a+b,0);
    const updated=[edges[0]];for(const w of widths)updated.push(updated.at(-1)+w*factor);
    updated[n]=edges.at(-1);table[axis]=updated;
    if(row&&at<table.header_rows)table.header_rows+=add?1:-1;
    table.cells=revised.sort((a,b)=>a.r-b.r||a.c-b.c);
    return table.cells.find(c=>c.r===Math.min(row?at:cell.r,table.ys.length-2)&&c.c===Math.min(row?cell.c:at,table.xs.length-2))||table.cells[0];
  }
  function boxOf(t,c){return c?[t.xs[c.c],t.ys[c.r],t.xs[c.c+c.cs],t.ys[c.r+c.rs]]:t.box;}
  function plain(model){
    return model.blocks.flatMap(b=>{
      if(b.kind==="figure")return [];
      if(b.kind!=="table")return [b.text];
      const rows=Array.from({length:b.ys.length-1},()=>Array(b.xs.length-1).fill(""));
      for(const c of b.cells)rows[c.r][c.c]=c.text;
      return rows.map(c=>c.join("\t"));
    }).join("\n");
  }
  function output(model){
    const copy=structuredClone(model), blocks=[];
    for(const b of copy.blocks){
      const prev=blocks.at(-1);
      if(b.kind==="paragraph"&&prev?.kind==="paragraph"&&b.group===prev.group&&b.align===prev.align){
        const gap=/[A-Za-z0-9]$/.test(prev.text)&&/^[A-Za-z0-9]/.test(b.text)?" ":"";
        merge(prev,[...fragments(prev),{...style(prev),text:gap},...fragments(b)]);
        prev.sources=[...new Set([...(prev.sources||[]),...(b.sources||[])])];
        prev.box=[Math.min(prev.box[0],b.box[0]),Math.min(prev.box[1],b.box[1]),Math.max(prev.box[2],b.box[2]),Math.max(prev.box[3],b.box[3])];
      }else blocks.push(b);
    }
    return {...copy,blocks};
  }
  return {fromOCR,boxOf,plain,output,place,cellBreak,gridEdit,createGrid,fragmentStyle:style,fragments,at,replace,format,piece};
})();
