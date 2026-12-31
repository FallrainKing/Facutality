import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {parse, compileScript} from "vue/compiler-sfc";
import {renderToString} from "vue/server-renderer";
import {createSSRApp} from "vue";
import {build} from "esbuild";
const filename="ReviewRequest.vue";
const {descriptor}=parse(readFileSync(new URL(filename,import.meta.url),"utf8"),{filename});
const result=compileScript(descriptor,{id:"test",inlineTemplate:true});
const js=await build({stdin:{contents:result.content},format:"esm",write:false});
const source=js.outputFiles[0].text.replaceAll('"vue"',JSON.stringify(import.meta.resolve("vue")));
const component=(await import("data:text/javascript,"+encodeURIComponent(source))).default;
function render(own, status="complete",events=[]){
  return renderToString(createSSRApp(component,{entry:{seq:3,body:"question"},own,
    room:{status,events,actors:[{id:"host"},{id:"1",name:"A"}]}}));
}
test("Only the owner of a completed meeting can request a manual review",async()=>{
  assert.match(await render(true),/指定专家补查/);
  assert.doesNotMatch(await render(false),/指定专家补查/);
  assert.doesNotMatch(await render(true,"running"),/<button/);
});
test("A pending item links to exactly one request and its answer",async()=>{
  const q={kind:"question",meta:{pending:3,target_name:"A",cmd:"123"}};
  const reply={kind:"reply",meta:{cmd:"123"}};
  assert.match(await render(true,"answering",[q]),/已转交/);
  const html=await render(true,"complete",[q,reply]);
  assert.match(html,/已答复/);
  assert.doesNotMatch(html,/指定专家补查/);
});
