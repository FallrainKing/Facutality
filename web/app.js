const {createApp}=Vue
const done=s=>['failed','cancelled','done'].includes(s)
const watches=new Map()
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms))
async function api(path,body,method,extra={}){
 const files=body instanceof FormData
 const res=await fetch('/v1/'+path,{method:method||(body===undefined?'GET':'POST'),headers:{'X-Facutality':'1',...(files?{}:{'Content-Type':'application/json'}),...extra},body:body===undefined?undefined:files?body:JSON.stringify(body)})
 if(res.status===401&&path!=='login'&&path!=='me')location.reload()
 const result=await res.json().catch(()=>({detail:'服务响应异常'}))
 if(!res.ok)throw Error(result.detail||'请求未完成')
 return result
}
const readable=s=>String(s||'').replace(/^#{1,6} +/gm,'').replaceAll('**','').replaceAll('`','').replace(/^> /gm,'').trim()
const icons={
  inbox:"M4 4h16l2 11v5H2v-5z M3 14h5l2 3h4l2-3h5",
  sliders:"M4 6h9m4 0h3M4 12h3m4 0h9M4 18h10m4 0h2 M13 4h4v4h-4z M7 10h4v4H7z M14 16h4v4h-4z",
  file:"M5 3h9l5 5v13H5z M14 3v6h5M9 13h6m-6 4h4",
  up:"M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6",
  down:"M12 3v12m-5-5 5 5 5-5M4 15v6h16v-6",
  shield:"M12 2 4 5v6c0 6 8 11 8 11s8-5 8-11V5z M8 11l3 3 5-5",
  chat:"M4 4h16v13H9l-5 4z M8 9h8M8 13h5",
  search:"M18 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0 M16 16l5 5",
  plus:"M5 12h14M12 5v14",check:"M4 12l5 5L20 6",back:"M21 12H4m7-7-7 7 7 7",
  archive:"M3 4h18v4H3z M5 8v12h14V8M10 12h4",
  arrow:"M4 12h16M14 6l6 6-6 6",close:"M6 6l12 12M18 6 6 18",
  edit:"M4 20l1-5L17 3l4 4L9 19zM14 6l4 4",
  refresh:"M19 9a8 8 0 1 0 0 7M20 4v6h-6",
}
const Icon={props:['name'],data:()=>({icons}),template:`<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" class="icon" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"><path :d="icons[name]"/></svg>`}
const report={props:['r'],methods:{readable,number:n=>Number(n.toFixed(6)).toLocaleString('zh-CN',{maximumFractionDigits:6})},
 computed:{diff(){return this.r.findings.filter(f=>f.level==='可复算差异').length}},
 template:`<div class="report">
<div class="report-head">
 <div><small>{{r.scope}} · {{r.files.length}} 份材料</small>
 <h2>{{r.findings.length?'有 '+r.findings.length+' 项需要复核':r.partial?'检查未完整执行':'已检查的项目未发现差异'}}</h2></div>
 <div class="row"><span v-if="r.partial" class="tag amber">部分完成</span><span class="tag amber" v-if="diff">可复算差异 {{diff}}</span><span class="tag blue" v-if="r.findings.length-diff">待核线索 {{r.findings.length-diff}}</span></div>
</div>
<p class="muted">仅反映本次检查范围，不能单独用于认定造假。</p>
<section v-for="f in r.findings" :key="f.id" class="finding">
 <div class="finding-title"><span class="fid">{{f.id}}</span><h3>{{f.title}}</h3><span class="tag" :class="f.level==='可复算差异'?'amber':'blue'">{{f.level}}</span></div>
 <p class="location"><icon name="file"/>{{f.where}}</p>
 <div v-if="f.comparison" class="compare"><span>原表 <b>{{number(f.comparison.reported)}}</b></span><icon name="arrow"/><span>复算 <b>{{number(f.comparison.recomputed)}}</b></span></div>
 <p>{{f.observation}}</p><p class="follow" v-if="f.followup"><b>建议核对</b>　{{f.followup}}</p>
</section>
<details v-if="r.warnings.length" :open="r.partial||!r.findings.length" class="limits"><summary>检查范围与缺口 · {{r.warnings.length}} 条</summary><ul><li v-for="w in r.warnings">{{w}}</li></ul></details>
<details v-if="r.interpretation" class="interpret"><summary>模型复核建议</summary><p>{{readable(r.interpretation)}}</p></details>
<details><summary>检查详情</summary>
 <small>{{r.engine}} · {{r.commit.slice(0,7)}} · {{r.response_mode||'仅脚本'}} · {{r.created}}</small>
 <p>识别表格及数据区域 {{r.counts.tables||0}} 个，复算均值 {{r.counts.averages_checked||0}} 项。</p>
 <div class="row"><span class="tag neutral" v-for="(v,k) in r.checks">{{k}} {{v?'已启用':'未启用'}}</span></div>
 <p v-if="r.failed.length">未完成：{{r.failed.join('、')}}</p><p>报告要求　{{r.format}}</p>
</details>
</div>`}
function uploadBatch(path,body,nonce,progress){
 return new Promise((resolve,reject)=>{
  const x=new XMLHttpRequest()
  x.open('POST','/v1/'+path)
  x.setRequestHeader('X-Facutality','1');x.setRequestHeader('Idempotency-Key',nonce)
  x.upload.onprogress=e=>{if(e.lengthComputable)progress(Math.round(e.loaded*100/e.total))}
  x.responseType='json';x.timeout=240000
  x.onload=()=>{
   if(x.status===401){location.reload();return}
   if(x.status===202)return resolve(x.response)
   reject(Error(x.response?.detail||'上传未完成，请检查文件格式和大小。'))
  }
  x.onerror=x.ontimeout=()=>reject(Error('上传连接中断，请刷新会话确认是否已收到材料。'))
  x.send(body)
 })
}
const app=createApp({
 components:{report,Icon},
 data:()=>({
 ready:false,me:null,auth:{name:'',password:'',invite:''},joining:false,busy:false,flash:'',dialog:'',oldPw:'',newPw:'',
 tab:'inbox',inbox:[],review:null,question:'',feedback:'',decision:'',filter:'全部',query:'',asking:false,
 cfg:null,policy:null,hasKey:false,key:'',tested:'',diagnosis:'',testResult:null,unsaved:false,section:'skill',
 sessions:[],current:null,archive:false,title:'',rounds:[],activeId:null,drag:false,share:null,
 percent:null,disconnected:false,loaded:false,request:0,changing:false,sessionSearch:'',reconnect:false
 }),
 computed:{
 teacher(){return this.me?.role==='teacher'},
 visible(){return this.sessions.filter(s=>Boolean(s.archived)===this.archive)},
 filteredSessions(){return this.visible.filter(s=>s.name.toLowerCase().includes(this.sessionSearch.trim().toLowerCase()))},
 active(){return this.rounds.find(r=>r.id===this.activeId)||this.rounds.at(-1)},
 activeIndex(){return this.rounds.indexOf(this.active)},
 previous(){return this.rounds.slice(0,this.activeIndex).reverse().find(r=>r.result)},
 needsUpdate(){return !this.archive&&this.active?.review==='需补证'&&this.activeIndex===this.rounds.length-1},
 letters(){
  const newest=new Map()
  for(const x of this.inbox)if(!newest.has(x.series_id))newest.set(x.series_id,x.id)
  return this.inbox.map(x=>x.state==='需补证'&&newest.get(x.series_id)!==x.id?{...x,state:'已有新提交'}:x)
 },
 reviewState(){return this.letters.find(x=>x.id===this.review?.id)?.state||this.review?.state},
 counts(){const c={'全部':this.inbox.length,'待复核':0,'需补证':0,'已结案':0};for(const item of this.letters)c[item.state]=(c[item.state]||0)+1;return c},
 shown(){let q=this.query.toLowerCase().trim().replace(/^#/,'');return this.letters.filter(x=>(this.filter==='全部'||x.state===this.filter)&&[x.name,x.scope,this.refNo(x)].join(' ').toLowerCase().includes(q))},
 siblings(){return this.letters.filter(i=>i.series_id===this.review?.series_id).reverse()},
 currentKey(){return this.me?.id+':'+this.review?.id},
 local(){return /^http:\/\/127\.0\.0\.1:8000(\/v1(\/chat\/completions)?)?\/?$/.test(this.cfg.url)},
 endpoint(){let path=this.cfg.url.replace(/\/+$/,''),suffix=this.cfg.protocol==='chat'?'/chat/completions':'/messages'
 if(/\/(messages|responses|chat\/completions)$/.test(path)&&!path.endsWith(suffix))return '地址与协议不匹配'
 return 'POST  '+path+(path.endsWith(suffix)?'':(path.endsWith('/v1')?'':'/v1')+suffix)}
 },
 watch:{
  dialog(open){
   if(open){
    this.opener=document.activeElement
    this.$nextTick(()=>this.$refs.dialogBox?.focus())
   }else this.$nextTick(()=>this.opener?.focus())
  },
  active(){this.revealVersion()},
  review(){this.revealVersion()}
 },
 async mounted(){
 try{this.me=await api('me')}catch(e){if(e.message!=='请登录')this.notify(e.message);return}finally{this.ready=true}
 try{await this.boot()}catch{this.disconnected=true}
 this.poll=setInterval(()=>this.sync(),5500)
 document.addEventListener('visibilitychange',()=>this.sync())
 window.addEventListener('keydown',e=>{if(e.key==='Escape')this.close()})
 window.addEventListener('beforeunload',e=>{if(this.unsaved||this.percent!==null){e.preventDefault();e.returnValue=''}})
 },
 methods:{
 end:done,readable,
 revealVersion(){this.$nextTick(()=>{
  const el=document.querySelector('.versions button[aria-pressed=true]')
  if(el){const row=el.parentElement;row.scrollLeft=el.offsetLeft-(row.clientWidth-el.offsetWidth)/2}
 })},
 time:ts=>new Date(ts*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}),
 notify(msg){this.flash=msg;clearTimeout(this.timer);this.timer=setTimeout(()=>this.flash='',5500)},
 close(){if(this.dialog==='pw'){this.oldPw='';this.newPw=''}this.dialog='';this.share=null},
 async guard(f){if(this.busy)return;this.busy=true;try{await f()}finally{this.busy=false}},
 login(){return this.guard(async()=>{await api('login',{...this.auth,invite:this.joining?this.auth.invite:''});location.reload()})},
 async logout(){if(!this.allowExit())return;await api('logout',{});this.clearDrafts();location.reload()},
 async changePassword(){await api('password',{current:this.oldPw,new:this.newPw});this.unsaved=false;this.clearDrafts();location.reload()},
 clearDrafts(){for(const k of Object.keys(sessionStorage))if(k.startsWith('feedback:'+this.me.id+':'))sessionStorage.removeItem(k)},
 allowExit(){if(this.busy)return false;if(this.unsaved&&!confirm('设置尚未保存，确定放弃本次更改？'))return false;this.unsaved=false;return true},
 refNo(x){return (x.series_id||x.id).slice(0,6).toUpperCase()},
 roundLabel(r,i){
  if(r.review==='需补证'&&this.rounds.slice(i+1).some(x=>x.submission))return '已有新提交'
  return r.review
 },
 status(s){if(s.pending)return '审查中';if(s.review)return s.review;return ({failed:'审查失败',cancelled:'已取消',done:'仅自己可见'})[s.latest]||'待上传'},
 stage(state){return ['queued','running'].includes(state)?0:state==='audit'?1:state==='model'?2:3},
 async boot(){
 if(this.teacher)await this.loadInbox()
 else{await this.list();const id=sessionStorage.getItem('active:'+this.me.id);await this.choose(this.visible.find(s=>s.id===id)||this.visible[0])}
 this.loaded=true
 },
 async sync(){
 if(this.changing||this.busy||document.hidden||this.syncing||!this.me)return
 this.syncing=true
 try{
  if(!this.loaded){await this.boot();this.disconnected=false;return}
  if(this.teacher){
   const next=await api('inbox')
   if(next.some(x=>!this.inbox.some(old=>old.id===x.id)))this.notify('收到新报告，请到收件箱查看。')
   this.inbox=next
  }else{
   const prior=this.current, next=await api('sessions')
   const changed=next.find(s=>s.replies>(this.sessions.find(o=>o.id===s.id)?.replies||0))
   if(changed)this.notify('教师已反馈 · '+changed.name)
   this.sessions=next
   if(!this.busy&&!this.changing&&this.current===prior&&prior){
    const latest=next.find(x=>x.id===prior.id)
    if(!latest||Boolean(latest.archived)!==this.archive)await this.choose(this.visible[0])
    else if(this.reconnect||JSON.stringify(latest)!==JSON.stringify(prior)){
     await this.refresh();if(this.current===prior)this.current=latest
    }
   }
  }
  this.disconnected=false
 }catch{this.disconnected=true}finally{this.syncing=false}
 },
 async list(){this.sessions=await api('sessions')},
 async newSession(){
 if(this.busy||this.changing||!this.loaded)return
 this.archive=false;this.sessionSearch=''
 await this.choose(this.visible.find(s=>s.rounds===0&&s.name==='新会话'))
 },
 async choose(s,focusId){
 this.flash=''
 this.current=s;this.rounds=[];this.activeId=focusId||null
 watches.forEach(es=>es.close());watches.clear()
 if(s)sessionStorage.setItem('active:'+this.me.id,s.id);else sessionStorage.removeItem('active:'+this.me.id)
 this.changing=true
 try{await this.refresh()}finally{this.changing=false}
 window.scrollTo(0,0)
 },
 async refresh(){
 const s=this.current;if(!s)return
 const request=++this.request
 const rows=await api('sessions/'+s.id+'/reports')
 if(s.id!==this.current?.id||this.request!==request)return
 this.rounds=rows
 this.reconnect=false
 rows.filter(x=>!done(x.state)).forEach(x=>this.watch(x))
 },
 watch(run){
 if(watches.has(run.id))return
 const es=new EventSource('/v1/runs/'+run.id+'/events');watches.set(run.id,es)
 es.onmessage=e=>{const {note,status}=JSON.parse(e.data);const r=this.rounds.find(x=>x.id===run.id)
 if(r){r.note=note;r.state=status}
 if(done(status)){es.close();watches.delete(run.id);this.refresh().then(()=>this.list()).catch(()=>{this.reconnect=true;this.disconnected=true})}}
 es.onerror=()=>{es.close();watches.delete(run.id);this.reconnect=true;this.disconnected=true}
 },
 edit(){this.title=this.current.name;this.dialog='name'},
 update(name,archived){
  if(this.changing||!this.current)return
  return this.guard(async()=>{
   const id=this.current.id
   await api('sessions/'+id,{name,archived},'PATCH')
   await this.list()
   await this.choose(this.visible.find(s=>s.id===id)||this.visible[0])
   this.close()
  })
 },
 async upload(files){
 const batch=[...files]
 if(!batch.length||this.busy||this.archive||this.changing)return
 if(batch.length>10||batch.reduce((s,f)=>s+f.size,0)>52428800)return this.notify('每轮最多上传 10 个文件，合计不能超过 50 MB。')
 const bad=batch.find(f=>!f.size||!/\.(csv|tsv|xlsx|pdf)$/i.test(f.name))
 if(bad)return this.notify(bad.name+(bad.size?' 格式不支持。请选择 PDF、CSV、TSV 或 XLSX。':' 是空文件。'))
 return this.guard(async()=>{
 this.flash='';this.percent=0
 try{
 const sid=this.current?.id||(await api('sessions',{})).id
 const form=new FormData();batch.forEach(f=>form.append('files',f))
 const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('')
 const j=await uploadBatch('sessions/'+sid+'/batches',form,nonce,x=>this.percent=x)
 await this.list();this.archive=false;this.sessionSearch='';await this.choose(this.sessions.find(x=>x.id===sid),j.id)
 }finally{this.percent=null}
 })
 },
 async cancel(run){if(confirm('停止本轮审查？已上传的材料将留在本会话。')){await api('runs/'+run.id+'/cancel',{});await this.refresh()}},
 async preview(r){this.share={...await api('submissions/preview',{job_id:r.id}),id:r.id,round:this.rounds.indexOf(r)+1};this.dialog='share'},
 send(){return this.guard(async()=>{const {id,digest,teacher}=this.share;await api('submissions',{job_id:id,digest});this.close();await this.refresh();await this.list();this.notify('已提交给 '+teacher+'，教师打开前可以撤回。')})},
 async withdraw(r){if(!confirm('从教师收件箱撤回这份报告？你仍可在会话中查看并重新提交。'))return;try{await api('submissions/'+r.submission,undefined,'DELETE')}finally{await this.refresh();await this.list()}},

 download(run){let r=run.result
 const text=['facutality · '+r.scope+'审查报告',r.created+' · 方案 V'+run.rev+' · '+r.engine+' '+r.commit,'检查状态：'+(r.partial?'部分完成':'完成'),'本报告不能单独用于认定造假。',...run.files.map(f=>f.alias+'  '+f.name+'  '+f.sha256),...r.findings.map(f=>[f.id+' '+f.level+' '+f.title,f.where,f.observation,f.followup].join('\n')),'覆盖范围与缺口',...r.warnings,'模型复核建议',r.interpretation||'无','统计',JSON.stringify(r.counts)].join('\n\n')
 const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));link.download='审查报告-'+run.id.slice(0,8)+'.txt';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000)
 },
 async loadInbox(){
 if(!this.allowExit())return
 this.tab='inbox';this.review=null;this.key='';this.inbox=await api('inbox');window.scrollTo(0,0)
 },
 remember(){if(this.review)sessionStorage.setItem('feedback:'+this.currentKey,this.feedback)},
 async openReview(x){
 if(this.busy)return
 const data=await api('submissions/'+x.id+'/open',{})
 this.review={...x,...data,opened:1};const entry=this.inbox.find(i=>i.id===x.id);if(entry)entry.opened=1
 this.feedback=data.feedback?'':sessionStorage.getItem('feedback:'+this.currentKey)||''
 this.question=''
 window.scrollTo(0,0)
 const last=data.questions.at(-1)
 if(last&&!done(last.state))await this.followQuestion(this.review,last.id)
 },
 async followQuestion(r,id){
 this.asking=true
 try{await this.wait(id)}finally{
  try{if(this.review===r)r.questions=(await api('submissions/'+r.id+'/open',{})).questions}
  finally{this.asking=false}
 }
 },
 async ask(){
 if(this.asking||!this.question.trim())return
 const r=this.review,question=this.question.trim()
 this.asking=true
 try{
  const j=await api('submissions/'+r.id+'/questions',{question})
  if(r!==this.review)return
  r.questions.push({question,id:j.id,state:'queued'});this.question=''
  await this.followQuestion(r,j.id)
 }finally{this.asking=false}
 },
 decide(state){if(this.feedback.trim()){this.decision=state;this.dialog='review'}},
 async answer(){
 const r=this.review
 if(!r||this.busy)return
 await this.guard(async()=>{
  await api('submissions/'+r.id+'/reviews',{state:this.decision,feedback:this.feedback.trim()})
  sessionStorage.removeItem('feedback:'+this.currentKey);this.close()
 })
 await this.loadInbox();this.notify('反馈已送达学生会话')
 },
 async settings(){
 if(!this.allowExit())return
 this.policy=await api('settings');this.tab='settings';this.review=null
 const {has_key,...rest}=this.policy.draft
 this.cfg=rest;this.key='';this.hasKey=has_key;this.dirty();this.unsaved=false;window.scrollTo(0,0)
 },
 dirty(){this.tested='';this.diagnosis='';this.testResult=null;this.unsaved=true},

 async rotate(){if(confirm('确定重置？已有学生不受影响。')){await api('settings/invite',{});this.policy.invite=(await api('settings')).invite}},
 preset(type){this.dirty();this.key='';this.hasKey=false;let local=type==='local';Object.assign(this.cfg,{protocol:local?'chat':type,url:local?'http://127.0.0.1:8000/v1':type==='messages'?'https://api.anthropic.com':type==='chat'?'https://api.openai.com/v1':'',auth:type==='messages'?'api_key':'bearer',no_thinking:local,model:local?'Qwen4-35B-A3B':'',token_field:'max_tokens'})},
 async save(){this.dirty();let res=await api('settings',{version:this.policy.version,config:this.cfg,key:this.key},'PUT');this.policy.version=res.version;this.unsaved=false;this.hasKey=res.has_key;this.key='';this.diagnosis='草稿已保存。'+(res.endpoint?' 请求端点：'+res.endpoint:'')},
 async wait(id,cb){for(let i=0;i<600;i++){const r=await api('runs/'+id);if(cb)cb(r.note);if(r.state==='done')return r.result;if(done(r.state))throw Error(r.note);await pause(750)}throw Error('等待超时，可稍后查看结果。')},
 trial(){return this.guard(async()=>{try{
 const before=JSON.stringify(this.cfg);await this.save()
 const test=await api('settings/preview',{version:this.policy.version})
 const r=await this.wait(test.id,n=>this.diagnosis=n)
 if(before!==JSON.stringify(this.cfg)||this.key)return this.notify('草稿已改变，请重新试跑')
 this.tested=test.id;this.testResult=r;this.diagnosis='试跑通过 · '+(r.response_mode||'仅脚本')+' · 可以发布此方案'
 }catch(e){this.diagnosis=e.message;throw e}})},
 async publish(){if(!confirm('发布后，仅新的审查任务使用这套方案。确认发布？'))return;await api('settings/publish',{version:this.policy.version,test_id:this.tested});await this.settings();this.notify('已发布，新审查将使用 V'+this.policy.active)},
 async restore(rev){if(!confirm('用此历史方案替换当前草稿？已发布的方案不受影响。'))return;this.unsaved=false;await api('settings/restore/'+rev,{version:this.policy.version});await this.settings();this.notify('已复制，请重新试跑后发布')}
 }
})
app.config.errorHandler=(e,vm)=>{if(vm?.notify)vm.notify(e instanceof TypeError?'连接未完成，请检查网络后重试。':e.message);else console.error(e.message)}
app.component('icon',Icon)
app.mount('#app')

