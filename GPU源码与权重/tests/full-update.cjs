// node --test tests/full-update.cjs; a fake feed and no native commands/network.
const {test}=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../desktop/ui/updates.js"),"utf8");
function feed(version="1.10.0"){
  return {project:"Chunliang-Li/cheese-ocr",channel:"stable",schema_version:1,
    full_release:{tag:"v"+version,url:"https://invalid.example",windows:{protocol:1,sha256:"1".repeat(64),cpu_bytes:1048576,gpu_bytes:2097152}},
    updates:["frontend","engine","layout","model"].map(component=>({component,version,platform:"windows-x64",variant:"all",min_engine:"1.2.0"}))};
}
function mock({gpu=false,consent="manual",manifest=feed(),unsaved=false}={}){
  const elements={},calls=[],requests=[];let flush=0;
  function box(){const flags=new Set();return {classList:{toggle:(k,on)=>on?flags.add(k):flags.delete(k),contains:k=>flags.has(k)},
    append(){},querySelector:box,replaceChildren(){},insertRow:box,insertCell:box,dataset:{},showModal(){this.open=true},close(){this.open=false}}}
  const el=id=>elements[id]??=box();
  const context={window:{addEventListener(){}},localStorage:{getItem:()=>consent},document:{getElementById:el,createElement:box},
    AbortController,TextDecoder,setTimeout,clearTimeout,fetch:async(url,opt)=>{requests.push(url);assert.equal(opt.credentials,"omit");return new Response(JSON.stringify(manifest))}};
  const updates=vm.runInNewContext(source+";componentUpdates",context);
  updates.bind({gpu,version:"1.2.0"},async(op,args)=>{calls.push([op,args]);if(op==="components")return {engine:"1.2.0",model:"1.1.0",layout:"1.2.0"}},()=>{},async()=>{flush++;if(unsaved)throw Error("not saved")});
  return {el,calls,requests,manifest,flush:()=>flush};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
test("manual: check only, release tags and current edition; hand off only on click",async()=>{
  for(const gpu of [false,true]){
    const m=mock({gpu});assert.equal(m.requests.length,0);m.el("updates-open").onclick();await tick();
    assert.equal(m.el("update-offer").hidden,false);assert.equal(m.requests.length,1);assert.equal(m.calls.length,1);
    assert(m.el("update-package").textContent.includes(gpu?"GPU 完整包 · 2 MiB":"CPU 完整包 · 1 MiB"));
    await m.el("update-install").onclick();assert.equal(m.flush(),1);
    assert.deepEqual(JSON.parse(JSON.stringify(m.calls.at(-1))),["install_stable",{version:"1.10.0",api:false}]);
  }
});
test("startup consent is not install consent; save failure blocks launch",async()=>{
  const m=mock({consent:"startup",unsaved:true});await tick();assert.equal(m.requests.length,1);assert.equal(m.calls.length,1);
  m.el("updates-open").onclick();await m.el("update-install").onclick();assert.equal(m.flush(),1);assert.equal(m.calls.length,1);
  assert.equal(m.el("update-summary").textContent,"not saved");
});
test("old feeds, same version, downgrade, component-only or untrusted fields cannot launch",async()=>{
  for (const edit of [m=>delete m.full_release,m=>m.full_release.tag="v1.4.0",m=>m.full_release.windows.sha256="bad",
     m=>m.full_release.windows.protocol=2,m=>m.full_release.windows.cpu_bytes=-1,m=>m.channel="beta",
     m=>Object.assign(m,feed("1.2.0")),m=>Object.assign(m,feed("1.1.0")),m=>Object.assign(m,feed("1.3.0-beta"))]){
    const conf=feed();edit(conf);const m=mock({manifest:conf});m.el("updates-open").onclick();await tick();
    assert.equal(m.el("update-offer").hidden,true);await m.el("update-install").onclick();assert.equal(m.calls.length,1);
  }
});
test("a failed refresh clears a previous valid offer",async()=>{
  const m=mock();m.el("updates-open").onclick();await tick();assert.equal(m.el("update-offer").hidden,false);
  m.manifest.project="invalid";await m.el("update-retry").onclick();assert.equal(m.el("update-offer").hidden,true);
  await m.el("update-install").onclick();assert.equal(m.calls.filter(a=>a[0]==="install_stable").length,0);
});