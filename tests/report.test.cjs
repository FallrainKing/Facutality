const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const markdownit = require("../web/vendor/markdown-it.min.js");
const {index} = vm.runInNewContext(
  fs.readFileSync(__dirname + "/../web/report.js", "utf8") + "\nReports",
  {markdownit},
);
const one = [{alias:"01.pdf"}];
const pages = [1, 2, 3].map(page => ({file: "01.pdf", page}));
const report = {
  coverage: {pages}, findings:[{id:"M001", title:"evidence", anchors:[
    {...pages[1],rects:[[0.1,0.1,0.2,0.2]]}, {...pages[2],rects:[]}
  ]}],
};

test("link known issue IDs and explicit page references only", () => {
  const result = index({...report, formal:
    "**M001** and F234, 第 1/2 页, p.3, 第 42 页, `第 1 页`\n\n~~~\n第 2 页\n~~~"
  }, one);
  assert.deepEqual(Array.from(result.anchors, a=>a.page),[2,3,1,2,3]);
  assert.equal(result.findings.get("M001")[0].rects.length,1);
  assert.equal(result.findings.has("F234"),false);
  assert.equal(index(report, []).anchors.length,0);
});
test("never infer the file from a partially shared set", () => {
  const multi = {...report, coverage:{pages:[...pages,{file:"02.pdf",page:2}]},
    formal:"第 2 页\n\n02.pdf 第 2 页\n\n01.pdf 第 3 页"};
  const refs = index(multi, one).anchors.filter(a=>a.kind==="cite");
  assert.deepEqual(Array.from(refs, a=>a.page),[3]);
});

const Reports = vm.runInNewContext(
  fs.readFileSync(__dirname + "/../web/report.js", "utf8") + "\nReports", {markdownit},
);
const vmOpts = vm.runInNewContext(fs.readFileSync(__dirname + "/../web/app.js","utf8") + "\napp.options",{
  Vue:{createApp:options=>({options,config:{},component(){},mount(){}})},
  navigation:{},registerReader(){},Reports,
});
test("formal cards differ from script hits; legacy reports have no card count",()=>{
  assert.equal(Reports.concerns({findings:[]}),null);
  assert.equal(Reports.concerns({formal:"## Concern F-001｜one\n## Concern F-002｜two",findings:[]}),2);
  assert.equal(Reports.concerns({formal:"no cards",findings:[{}]}),0);
});
test("show original basenames after markdown parsing, retain alias-based citations",()=>{
  const files=[{alias:"01.pdf",name:"中文_[3].pdf"},{alias:"02.csv",name:"raw.csv"}];
  const src="见01.pdf 第 1 页，另见02.csv 与 x01.pdf。";
  assert.equal(Reports.display(src,files),"见中文_[3].pdf 第 1 页，另见raw.csv 与 x01.pdf。");
  assert.equal(Reports.display(src,[]),src);
  assert.equal(Reports.display("01.pdf",files,true),"中文\\_\\[3\\].pdf");
  assert.equal(Reports.index({...report,formal:"01.pdf 第 1 页"},files).anchors.at(-1).file,"01.pdf");
});
test("in-flight, planned and paused sessions keep the immutable API and Skill",()=>{
  const ctx={ended:false,run:{display:"chosen",model_id:"abcdefd0",skill:"my skill"},ws:{display:"default"},apiPick:"other",skillPicks:["other"]};
  for (const key of ["lockedChoice","baseChoice","selectedApi","selectedSkills","modelTitle","skillTitle"])
    Object.defineProperty(ctx,key,{get:vmOpts.computed[key]});
  assert.equal(ctx.modelTitle,"chosen · abcdef");
  assert.equal(ctx.skillTitle,"my skill");
  ctx.ended=true;
  ctx.files=[];
  assert.equal(ctx.selectedApi.display,"default");
});
test("automatic output cap follows model changes without overriding custom limits",()=>{
  const ctx={maxStages:true,spec:{limit:262144},modal:"模型配置"};
  vmOpts.methods.syncStages.call(ctx);
  assert.equal(ctx.spec.unit_limit,262144);
  vmOpts.watch["edit.spec.limit"].call(ctx,150000);
  assert.equal(ctx.spec.tool_limit,150000);
  ctx.maxStages=false;
  vmOpts.watch["edit.spec.limit"].call(ctx,10000);
  assert.equal(ctx.spec.tool_limit,150000);
});

test("all workbench templates compile with the shipped Vue build",()=>{
  const context={};
  vm.runInNewContext(fs.readFileSync(__dirname+"/../web/vue.js","utf8"), context);
  // Only the Vue compiler's HTML entity decoder needs a DOM here.
  context.document={createElement(){return {set innerHTML(s){
    const decode=v=>v.replaceAll("&lt;","<").replaceAll("&gt;",">").replaceAll("&quot;",'"').replaceAll("&amp;","&");
    this.textContent=decode(s);
    this.children=[{getAttribute:()=>decode(s.slice('<div foo="'.length,-2))}];
  }}}};
  const html=fs.readFileSync(__dirname+"/../web/index.html","utf8");
  const parts=html.split(/<template id="(?:reader-template|log-template|report)">/);
  assert.equal(parts.length,4);
  parts.forEach((p,i)=>{
    const t=i?p.slice(0,p.lastIndexOf("</template>")):p.slice(p.indexOf('<div id="root"'));
    const errors=[];
    context.Vue.compile(t,{onError:err=>errors.push(err.message)});
    assert.deepEqual(errors,[]);
  });
});
test("same-named originals retain distinct references",()=>{
  assert.equal(Reports.display("01.pdf 第1页和02.pdf 第3页", [
    {alias:"01.pdf",name:"论文.pdf"},{alias:"02.pdf",name:"论文.pdf"}
  ]),"论文.pdf（1） 第1页和论文.pdf（2） 第3页");
});
