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

import {seatTrace} from "./meetingView.js";
test("separate seat recovery, queue, failure and compression",()=>{
  const room={status:"running",calls:[{actor:"A",state:"sending",details:{context_summary:true}}],events:[
    {actor:"A",kind:"native.progress",body:"A study",meta:{}},
    {actor:"B",kind:"native.progress",body:"工作区创建失败",meta:{}}
  ]};
  assert.equal(seatTrace(room,"B").label,"已中断");
  assert.equal(seatTrace(room,"B").calls.length,0);
  room.events.push({actor:"B",kind:"native.progress",body:"waiting",meta:{workspace:"queued"}});
  assert.equal(seatTrace(room,"B").label,"排队中");
  assert.equal(seatTrace(room,"A").label,"压缩上下文");
  assert.equal(seatTrace(room,"A").detail,"A study");
  room.status="paused";
  assert.equal(seatTrace(room,"A").label,"已暂停");
});
test("pair start and finish by action, leave another in-flight operation untouched",()=>{
  const events=["started","started","done"].map((status,i)=>({seq:i+1,actor:"A",ts:10+i,body:"看图",
    kind:"native.progress",meta:{action_id:i===1?"y":"x",status,source_name:"fig.png"}}))
  const trace=seatTrace({events,calls:[],status:"running"},"A");
  assert.equal(trace.events.length,2);
  assert.equal(trace.events[1].duration,2);
  assert.match(trace.detail,/fig.png/);
})
test("a later successful cross-check leaves the independent gap visible",()=>{
  const events=[["native.progress","partial"],["review.ready"],["native.progress","done"]]
    .map(([kind,status],seq)=>({seq,kind,actor:"A",meta:{status}}))
  assert.equal(seatTrace({events,calls:[],status:"complete"},"A").partial,true)
})
