// One Pi session per seat. The parent is an authenticated transport for SDK requests,
// sandbox capabilities and the meeting feed. It does not schedule agent turns.
// Production mounts the SDK entrypoint beside its dependencies and the source tree separately.
const {recall}=await import(import.meta.url==='file:///opt/pi/seat.mjs'?'/srv/pi/recall.mjs':'./recall.mjs')
import {createInterface} from 'node:readline'
import {mkdtempSync, mkdirSync, rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {createAgentSession, createExtensionRuntime, ModelRuntime, SessionManager, SettingsManager} from '@earendil-works/pi-coding-agent'
import {createAssistantMessageEventStream, getCurrentSystemPrompt, getCurrentTools} from '@earendil-works/pi-ai/compat'

const input=createInterface({input:process.stdin,terminal:false})
const send=data=>process.stdout.write(JSON.stringify(data)+'\n')
let serial=0,compact=false,settled=false,reply,session
const pending=new Map()
function rpc(type, data) {
  const id=++serial
  return new Promise((res,rej)=>{pending.set(id,{res,rej});send({type,id,...data})})
}
const tmp=mkdtempSync(join(tmpdir(),'fac-pi-'))
const finish=()=>{session?.dispose();input.close();process.stdin.unref();rmSync(tmp,{recursive:true,force:true})}
const zero={input:0,output:0,cacheRead:0,cacheWrite:0,totalTokens:0,cost:{input:0,output:0,cacheRead:0,cacheWrite:0,total:0}}
function streamSimple(model,ctx,options={}) {
  const out=createAssistantMessageEventStream()
  const m={role:'assistant',api:model.api,provider:model.provider,model:model.id,content:[],usage:structuredClone(zero),stopReason:'stop',timestamp:Date.now()}
  ;(async()=>{
    try{
      const body={system:getCurrentSystemPrompt(ctx.messages),tools:getCurrentTools(ctx.messages)||[],
        messages:ctx.messages.filter(x=>x.role!=='system'),compact}
      const payload=await options.onPayload?.(body,model)??body
      options.signal?.throwIfAborted()
      const r=await rpc("model",{payload})
      await options.onResponse?.({status:200,headers:{}},model)
      await options.onProviderStreamEvent?.(r,model)
      options.signal?.throwIfAborted()
      Object.assign(m.usage,r.usage)
      m.responseId=r.receipt
      out.push({type:'start',partial:m})
      for(const item of r.content) {
        const contentIndex=m.content.length
        const type=item.type==='text'?'text':'toolcall'
        const data={contentIndex,partial:m}
        m.content.push(item)
        out.push({...data,type:type+'_start'})
        out.push({...data,type:type+'_delta',delta:type==='text'?item.text:JSON.stringify(item.arguments)})
        out.push({...data,type:type+'_end',...(type==='text'?{content:item.text}:{toolCall:item})})
        if(type==='toolcall') m.stopReason='toolUse'
      }
      out.push({type:'done',reason:m.stopReason,message:m})
    }catch(e){
      m.stopReason=options.signal?.aborted?'aborted':'error'
      m.errorMessage=e.message
      out.push({type:'error',reason:m.stopReason,error:m})
    }finally{out.end()}
  })()
  return out
}

async function main(cfg){
  const modelRuntime=await ModelRuntime.create({authPath:join(tmp,'auth.json'),modelsPath:join(tmp,'models.json')})
  const provider='meeting',api='meeting-stdio'
  modelRuntime.registerProvider(provider,{name:'Meeting',baseUrl:'https://unused.invalid',apiKey:'local-stdio',api,streamSimple,
    models:[{id:cfg.model,name:cfg.model,type:'chat',reasoning:false,input:cfg.vision?['text','image']:['text'],cost:zero.cost,contextWindow:cfg.context,maxTokens:cfg.limit}]})
  const model=modelRuntime.getModel(provider,cfg.model)
  if(!model)throw Error("Missing seat model")
  mkdirSync(cfg.dir,{recursive:true,mode:0o700})
  const manager=SessionManager.continueRecent(cfg.dir,cfg.dir)
  const branch=manager.getBranch()
  const before=branch.length
  // A stopped process may persist an assistant batch before all tool replies.
  // Close only unpaired calls in that tail. Never execute side effects on recovery.
  const answered=new Set()
  for(let i=before-1;i>=0;i--){
    const m=branch[i].message
    if(!m)continue
    if(m.role==='toolResult'){answered.add(m.toolCallId);continue}
    if(m.role==='assistant' && m.stopReason==='toolUse'){
      for(const item of m.content){
        if(item.type!=='toolCall'||answered.has(item.id))continue
        manager.appendMessage({role:'toolResult',toolName:item.name,toolCallId:item.id,isError:true,
          content:[{type:'text',text:'中断时未收到回执，请先查已有文件确认执行情况，不要盲目重放。'}],
          timestamp:Date.now()})
      }
    }
    break
  }
  const resourceLoader={
    getExtensions:()=>({extensions:[],errors:[],runtime:createExtensionRuntime()}),
    getSkills:()=>({skills:[],diagnostics:[]}),getPrompts:()=>({prompts:[],diagnostics:[]}),
    getThemes:()=>({themes:[],diagnostics:[]}),getAgentsFiles:()=>({agentsFiles:[]}),
    getSystemPrompt:()=>cfg.system,getSystemPromptSource:()=>undefined,
    getAppendSystemPrompt:()=>[],getAppendSystemPromptSources:()=>[],extendResources:()=>{},reload:async()=>{}
  }
  const customTools=cfg.tools.map(t=>({...t,label:t.name,executionMode:"sequential",
    execute:async(id,args,signal)=>{
      signal?.throwIfAborted()
      const prior=t.name==="recall"?recall(manager.getBranch(),cfg.run,args,
        Math.max(512,Math.min(6000,Math.floor(cfg.context/16)))):undefined
      const result=await rpc("tool",{name:t.name,args,call:id,prior})
      if(result.steer)await session.steer(result.steer)
      return {content:[{type:"text",text:result.text},...(result.images||[])],details:result.indexed?{run:cfg.run,stage:result.stage}:{}}
    }}))
  const settingsManager=SettingsManager.inMemory({cacheWarming:'off',retry:{enabled:false,provider:{maxRetries:0}},
    compaction:{enabled:true,reserveTokens:Math.min(16384,Math.floor(cfg.context/4)),keepRecentTokens:cfg.keep||Math.min(20000,Math.floor(cfg.context/4))}})
  ;({session}=await createAgentSession({cwd:cfg.dir,agentDir:tmp,modelRuntime,model,resourceLoader,settingsManager,
    sessionManager:manager,thinkingLevel:'off',noTools:'builtin',customTools,tools:customTools.map(t=>t.name)}))
  const active=session.getActiveToolNames().sort()
  if(active.join()!=customTools.map(t=>t.name).sort().join())throw Error('Unexpected active tool set')
  send({type:'ready',before,active,session:manager.getSessionId()})
  session.subscribe(e=>{
    if(e.type==='message_end'&&e.message.role==='assistant')reply=e.message
    if(e.type==='agent_settled')settled=!e.aborted
    if(e.type==='compaction_start')compact=true
    if(e.type==='compaction_end'){
      compact=false
      if(e.result&&!e.aborted)send({type:'compacted',before:e.result.tokensBefore,chars:e.result.summary.length,reason:e.reason})
    }
  })
  if(cfg.compact&&before){
    compact=true
    try{await session.compact('保留已完成项目、证据数值及路径、仍有争议的问题和下一步。')}
    catch(e){if(!/Nothing to compact|Already compacted/.test(e.message)) throw e}
    finally{compact=false}
  }
  await session.prompt(cfg.prompt,{expandPromptTemplates:false,images:cfg.images})
  await session.waitForIdle()
  if(!settled||reply?.stopReason!=='stop')throw Error('Unsettled session: '+reply?.stopReason+' '+(reply?.errorMessage||''))
  const text=reply.content.filter(x=>x.type==='text').map(x=>x.text).join('\n').trim()
  if(!text)throw Error('Empty answer')
  send({type:'final',text,entries:manager.getBranch().length,settled})
}
let started=false
input.on('line',line=>{
  const x=JSON.parse(line)
  if(!started){
    started=true
    main(x).catch(e=>{send({type:'failure',error:e.message.slice(0,180),location:e.stack?.split('\n')[1]?.slice(-96)});process.exitCode=1}).finally(finish)
  }else{
    const p=pending.get(x.id);pending.delete(x.id)
    if(x.error)p.rej(new Error(x.error));else p.res(x)
  }
})
