// Query the current seat's persisted Pi branch, including messages before a
// compaction. Return only prior public-to-the-tool results from this exact run.
export function recall(branch, run, {query="",receipt="",offset=0}, pageSize) {
  if(!run) return {ok:false,error:"当前步骤没有工作区"}
  const hits=[]
  const q=query.trim().toLowerCase()
  for(const e of branch) {
    const m=e.message
    if(m?.role!=="toolResult" || m.details?.run!==run || m.isError || m.toolName==="recall") continue
    const stage=m.details.stage||m.toolName
    const id=e.id
    const text=m.content.filter(x=>x.type==="text").map(x=>x.text).join("\n")
    if(receipt) {
      if(id!==receipt) continue
      return {ok:true,receipt:id,stage,...page(text,offset,pageSize),image:m.content.some(x=>x.type==="image")}
    }
    if(!q||stage.toLowerCase().includes(q)||text.toLowerCase().includes(q))
      hits.push({receipt:id,stage,tool:m.toolName})
  }
  if(receipt) return {ok:false,error:"找不到本席本阶段的回执"}
  return {ok:true,matches:hits.length,...page(JSON.stringify(hits.reverse()),offset,pageSize)}
}
function page(text,start,limit) {
  const chars=Array.from(text)
  const offset=Math.min(chars.length,Math.max(0,Math.trunc(start)||0))
  const end=Math.min(chars.length,offset+limit)
  return {text:chars.slice(offset,end).join(""),offset,total:chars.length,next:end<chars.length?end:null}
}
