// Run from the source bundle: node --test tests/cell-insert.cjs
const {test}=require("node:test");
const assert=require("node:assert/strict");
global.window={};
require("../desktop/ui/page66.js");
const P=window.Page66;
const make=(r=3,c=3)=>P.createGrid([10,20,910,620],r,c);
function verify(t){
  const cols=t.xs.length-1,rows=t.ys.length-1,seen=new Uint8Array(cols*rows);
  for(const a of [t.xs,t.ys])assert(a.every((v,i)=>!i||v>a[i-1]));
  assert.deepEqual(t.box,[t.xs[0],t.ys[0],t.xs.at(-1),t.ys.at(-1)]);
  let last=-1;
  for(const c of t.cells){
    assert(c.r>=0&&c.c>=0&&c.rs>0&&c.cs>0&&c.r+c.rs<=rows&&c.c+c.cs<=cols);
    const id=c.r*cols+c.c;assert(id>last);last=id;
    assert.equal(P.fragments(c).map(s=>s.text).join(""),c.text);
    for(let i=0;i<c.rs;i++)for(let j=0;j<c.cs;j++)assert.equal(seen[id+i*cols+j]++,0);
  }
  assert(!seen.includes(0));
}
function split(t,c,op,offset){
  const original=t.cells.filter(x=>x!==c).map(x=>[x,P.boxOf(t,x),x.text]);
  const text=c.text,count=t.cells.length,box=P.boxOf(t,c);
  const next=P.gridEdit(t,c,op,offset,1000);
  assert.equal(t.cells.length,count+1);assert.equal(c.text+next.text,text);
  for(const [x,rect,s] of original){assert.deepEqual(P.boxOf(t,x),rect);assert.equal(x.text,s)}
  const a=P.boxOf(t,c),b=P.boxOf(t,next);
  assert.deepEqual([a[0],a[1],b[2],b[3]],box);
  verify(t);return next;
}
test("ordinary cell: preserve styled IPA clusters, sources, neighboring positions and draft text",()=>{
  const t=make(2,2),c=t.cells[0];c.text="ã茶𠀀";c.sources=[3];c.align="right";c.vertical=true;
  P.format(c,2,3,{font:"楷体",bold:true});t.cells[1].text="他";
  const next=split(t,c,"addCellRight",1);
  assert.equal(c.text,"ã");assert.equal(next.text,"茶𠀀");assert(next.runs[0].bold);
  assert.equal(next.runs[0].font,"楷体");assert.equal(next.align,"right");assert(next.vertical);
  assert.deepEqual(next.sources,[3]);assert.notEqual(next.sources,c.sources);
  assert.equal(t.cells[3].cs,2);assert.equal(P.plain({blocks:[t]}).split("\n")[0],"ã\t茶𠀀\t他");
  const again=JSON.parse(JSON.stringify(P.output({version:1,blocks:[t]}))).blocks[0];verify(again);
  const ch=split(again,again.cells[1],"addCellRight",2);assert.equal(ch.text,"");
  assert.equal(again.cells[1].text,"茶𠀀");
});
test("use detected dividers, including a cell spanning rows as well as columns",()=>{
  const t=make();t.header_rows=1;t.borderless=true;
  t.cells=t.cells.filter(x=>x.r>=2||x.c===2||(!x.r&&!x.c));
  const c=t.cells[0];Object.assign(c,{rs:2,cs:2,text:"甲乙丙"});
  const xs=t.xs.slice(),ys=t.ys.slice();
  const right=split(t,c,"addCellRight",1);assert.equal(right.rs,2);
  const bottom=split(t,right,"addCellBelow",1);assert.equal(bottom.text,"丙");
  assert.deepEqual(t.xs,xs);assert.deepEqual(t.ys,ys);assert.equal(t.header_rows,1);
});
test("only split one cell below, keep headers, blank cell ready to type and undo snapshot unmodified",()=>{
  const t=make();t.header_rows=1;t.cells[1].text="字例";t.cells[1].sources=[0];
  const saved=structuredClone(t);const next=split(t,t.cells[1],"addCellBelow",0);
  assert.equal(next.r,1);assert.equal(next.text,"");assert.deepEqual(next.sources,[]);
  assert.equal(t.header_rows,2);assert.equal(t.cells[0].rs,2);assert.equal(saved.ys.length,4);
  P.replace(next,"读音");assert.equal(t.cells[1].text,"字例");
  for(const op of ["addRow","delRow","addCol","delCol"]){const copy=structuredClone(t);P.gridEdit(copy,copy.cells[1],op);verify(copy)}
});
test("reject oversized grids without partial changes; permit splitting at an existing edge at the limit",()=>{
  for(const [t,op] of [[make(1,63),"addCellRight"],[make(1041,62),"addCellRight"],[make(32767,1),"addCellBelow"]]){
    const old=JSON.stringify(t);assert.throws(()=>P.gridEdit(t,t.cells[0],op),/无法再细分/);assert.equal(JSON.stringify(t),old);
  }
  const t=make(1,63);t.cells[0].cs=2;t.cells.splice(1,1);split(t,t.cells[0],"addCellRight",0);
  const tiny=P.createGrid([0,0,.01,100],1,1);assert.throws(()=>P.gridEdit(tiny,tiny.cells[0],"addCellRight",0,1000),/太小/);
});
test("mixed splits across the same row and column never leave holes or overlap",()=>{
  const t=make(3,4);for(let n=0;n<64;n++)split(t,t.cells[(n*37+7)%t.cells.length],n%2?"addCellBelow":"addCellRight",0);
});