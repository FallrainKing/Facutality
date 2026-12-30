import test from "node:test";
import assert from "node:assert/strict";
import MarkdownIt from "markdown-it";
import {activityFor,reportRun,speakerPattern,highlight} from "./meetingView.js";
test("summary wins by default, runs stay addressable",()=>{
  const run={id:"1"};
  assert.equal(reportRun([run],"",{}),null);
  assert.equal(reportRun([run],"1",{}),run);
  assert.equal(reportRun([run],"stale",{}),null);
  assert.equal(reportRun([run],"",undefined),run);
});
test("meeting activity follows phase and latest action and stops with room",()=>{
  const actor="主持人";
  const room={status:"running",events:[{actor,seq:1,kind:"skill.load",meta:{step:"summary"}},
    {actor,seq:2,kind:"pi.activity",body:"已查阅专家报告"}],
    calls:[{actor,state:"sending",step:"tool-abc-12"}]};
  assert.match(activityFor(room,[])[0],/汇总报告.*第 12 步.*已查阅专家报告/);
  room.status="complete";
  assert.deepEqual(activityFor(room,[]),[]);
});
test("roster recognition escapes text and leaves code intact",()=>{
  const md=new MarkdownIt({html:false}); highlight(md);
  const speakers=speakerPattern(["审阅员甲","A+B","审阅员乙","<img>"].map(name=>({name})));
  const html=md.render("请@审阅员甲 和 **审阅员乙** 与 A+B 确认。 `审阅员甲` <img> abc@A+B.example",{speakers});
  assert.equal(html.match(/<mark/g).length,4);
  assert.ok(!html.includes("<img>") && html.includes("<code>审阅员甲</code>") && html.includes("abc@A+B.example"));
});
