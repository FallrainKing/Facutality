import test from "node:test"
import assert from "node:assert/strict"
import {recall} from "./recall.mjs"
test("history is scoped and survives a compaction, Unicode paging is lossless",()=>{
 const item=(id,run,text)=>({id,message:{role:"toolResult",toolName:"exec",details:{run,stage:"核对表格"},content:[{type:"text",text}]}})
 const text="中文🌊".repeat(12345)+"END"
 const branch=[item("one","this",text),{type:"compaction"},item("two","other","private")]
 assert.equal(recall(branch,"this",{query:"表格"},1000).matches,1)
 assert.equal(recall(branch,"this",{receipt:"two"},1000).ok,false)
 let offset=0,s=""
 do {const part=recall(branch,"this",{receipt:"one",offset},1024);s+=part.text;offset=part.next}while(offset!==null)
 assert.equal(s,text)
})
