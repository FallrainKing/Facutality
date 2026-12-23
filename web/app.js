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
const report={props:['r'],methods:{readable},template:`<div class="report">
<div class="row between"><span class="tag">{{r.scope}}</span><small>{{r.engine}} · {{r.commit.slice(0,7)}}</small></div>
<h2>{{r.partial?'部分完成 · ':''}}{{r.findings.length?'发现 '+r.findings.length+' 条需要复核的记录':'当前规则未检出差异'}}</h2>
<p class="note">审查 {{r.files.length}} 份材料 · 表格与数据区 {{r.counts.tables||0}} 个 · 复算均值 {{r.counts.averages_checked||0}} 项。结果不能单独用于认定造假。</p>
<section v-for="f in r.findings" :key="f.id" class="finding"><div class="row between"><b>{{f.id}}　{{f.title}}</b><span class="tag amber">{{f.level}}</span></div>
<p class="location">{{f.where}}</p><p>{{f.observation}}</p><p class="muted">{{f.followup}}</p></section>
<div v-if="r.warnings.length" class="note"><b>覆盖范围与缺口</b><p v-for="w in r.warnings">{{w}}</p></div>
<div v-if="r.interpretation" class="interpret"><b>模型复核建议</b><p>{{readable(r.interpretation)}}</p></div>
<details><summary>检查详情</summary><small>{{r.created}} · {{r.response_mode||'脚本报告'}}</small><div class="row"><span class="tag" v-for="(v,k) in r.checks">{{k}} {{v?'已启用':'未启用'}}</span></div><p v-if="r.failed.length">未完成：{{r.failed.join('、')}}</p><p>{{r.format}}</p></details>
</div>`}
const app=createApp({
 components:{report},
 data:()=>({me:null,auth:{name:'',password:'',invite:''},joining:false,busy:false,flash:'',dialog:'',oldPw:'',newPw:'',tab:'inbox',inbox:[],review:null,question:'',feedback:'',cfg:null,policy:null,hasKey:false,key:'',tested:'',diagnosis:'',testResult:null,sessions:[],current:null,archive:false,title:'',rounds:[],drag:false,share:null}),
 computed:{
 teacher(){return this.me?.role==='teacher'},
 visible(){return this.sessions.filter(s=>Boolean(s.archived)===this.archive)},
 local(){return /^http:\/\/127\.0\.0\.1:8000(\/v1(\/chat\/completions)?)?\/?$/.test(this.cfg.url)},
 endpoint(){let path=this.cfg.url.replace(/\/+$/,''),suffix=this.cfg.protocol==='chat'?'/chat/completions':'/messages'
 if(/\/(messages|responses|chat\/completions)$/.test(path)&&!path.endsWith(suffix))return '地址与协议不匹配'
 return 'POST  '+path+(path.endsWith(suffix)?'':(path.endsWith('/v1')?'':'/v1')+suffix)}
 },
 async mounted(){
 try{this.me=await api('me')}catch(e){if(e.message!=='请登录')this.notify(e.message);return}
 if(this.teacher)await this.loadInbox()
 else{await this.list();await this.choose(this.visible[0])}
 },
 methods:{
 end:done,readable,
 time:ts=>new Date(ts*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}),
 notify(msg){this.flash=msg;clearTimeout(this.timer);this.timer=setTimeout(()=>this.flash='',6000)},
 async guard(f){if(this.busy)return;this.busy=true;try{await f()}finally{this.busy=false}},
 login(){return this.guard(async()=>{await api('login',{...this.auth,invite:this.joining?this.auth.invite:''});location.reload()})},
 async logout(){await api('logout',{});location.reload()},
 async changePassword(){await api('password',{current:this.oldPw,new:this.newPw});location.reload()},
 async list(){this.sessions=await api('sessions')},
 async newSession(){if(this.busy)return;this.archive=false;const s=await api('sessions',{});await this.list();await this.choose(this.sessions.find(x=>x.id===s.id))},
 async choose(s){this.current=s;this.rounds=[];watches.forEach(es=>es.close());watches.clear();await this.refresh()},
 async refresh(){const s=this.current;if(!s)return
 const rows=await api('sessions/'+s.id+'/reports')
 if(s.id!==this.current?.id)return
 this.rounds=rows
 rows.filter(x=>!done(x.state)).forEach(x=>this.watch(x))
 },
 watch(run){
 if(watches.has(run.id))return
 const es=new EventSource('/v1/runs/'+run.id+'/events');watches.set(run.id,es)
 es.onmessage=e=>{const {note,status}=JSON.parse(e.data);const r=this.rounds.find(x=>x.id===run.id)
 if(r){r.note=note;r.state=status}
 if(done(status)){es.close();watches.delete(run.id);this.refresh().catch(e=>this.notify(e.message))}}
 es.onerror=()=>{es.close();watches.delete(run.id);setTimeout(()=>this.refresh().catch(e=>this.notify(e.message)),1800)}
 },
 edit(){this.title=this.current.name;this.dialog='name'},
 async update(name,archived){const id=this.current.id;await api('sessions/'+id,{name,archived},'PATCH');this.dialog='';await this.list();await this.choose(this.visible.find(s=>s.id===id)||this.visible[0])},
 async upload(files){
 const batch=[...files]
 if(!batch.length||this.busy)return
 if(batch.length>10||batch.reduce((s,f)=>s+f.size,0)>52428800||batch.some(f=>!f.size||!/\.(csv|tsv|xlsx|pdf)$/i.test(f.name)))return this.notify('请检查文件格式、大小和数量。')
 return this.guard(async()=>{
 const sid=this.current?.id||(await api('sessions',{})).id
 const form=new FormData();batch.forEach(f=>form.append('files',f))
 const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('')
 await api('sessions/'+sid+'/batches',form,'POST',{'Idempotency-Key':nonce})
 await this.list();this.archive=false;await this.choose(this.sessions.find(x=>x.id===sid))
 await this.$nextTick();document.querySelector('article:last-of-type')?.scrollIntoView({block:'nearest'})
 })
 },
 async cancel(run){await api('runs/'+run.id+'/cancel',{});await this.refresh()},
 async preview(r){this.share={...await api('submissions/preview',{job_id:r.id}),id:r.id};this.dialog='share'},
 send(){return this.guard(async()=>{await api('submissions',{job_id:this.share.id,digest:this.share.digest});this.dialog='';await this.refresh();this.notify('已提交给教师')})},
 async withdraw(r){await api('submissions/'+r.submission,undefined,'DELETE');await this.refresh()},
 download(run){let r=run.result
 const text=['facutality · '+r.scope+'审查报告',r.created+' · 方案 V'+run.rev+' · '+r.engine+' '+r.commit,'检查状态：'+(r.partial?'部分完成':'完成'),'本报告不能单独用于认定造假。',...run.files.map(f=>f.alias+'  '+f.name+'  '+f.sha256),...r.findings.map(f=>[f.id+' '+f.level+' '+f.title,f.where,f.observation,f.followup].join('\n')),'覆盖范围与缺口',...r.warnings,'模型复核建议',r.interpretation||'无','统计',JSON.stringify(r.counts)].join('\n\n')
 const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));link.download='审查报告-'+run.id.slice(0,8)+'.txt';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000)
 },
 async loadInbox(){this.tab='inbox';this.review=null;this.inbox=await api('inbox')},
 async openReview(x){this.feedback='';this.question='';this.review={...x,...await api('submissions/'+x.id+'/open',{})}},
 ask(){return this.guard(async()=>{const r=this.review;const j=await api('submissions/'+r.id+'/questions',{question:this.question});this.question='';this.notify('正在生成复核建议…')
 try{await this.wait(j.id)}finally{if(this.review===r)await this.openReview(r)}})},
 async answer(state){await api('submissions/'+this.review.id+'/reviews',{state,feedback:this.feedback});await this.loadInbox();this.notify('反馈已送达学生会话')},
 async settings(){this.tab='settings';this.review=null;this.policy=await api('settings');const {has_key,...rest}=this.policy.draft;this.cfg=rest;this.key='';this.hasKey=has_key;this.dirty()},
 dirty(){this.tested='';this.testResult=null;this.diagnosis=''},
 async rotate(){if(confirm('确定重置？已有学生不受影响。')){await api('settings/invite',{});this.policy.invite=(await api('settings')).invite}},
 preset(type){this.dirty();this.key='';this.hasKey=false;let local=type==='local';Object.assign(this.cfg,{protocol:local?'chat':type,url:local?'http://127.0.0.1:8000/v1':type==='messages'?'https://api.anthropic.com':type==='chat'?'https://api.openai.com/v1':'',auth:type==='messages'?'api_key':'bearer',no_thinking:local,model:local?'Qwen4-35B-A3B':'',token_field:'max_tokens'})},
 async save(){this.dirty();let res=await api('settings',{version:this.policy.version,config:this.cfg,key:this.key},'PUT');this.policy.version=res.version;this.hasKey=res.has_key;this.key='';this.diagnosis='草稿已保存。'+(res.endpoint?' 请求端点：'+res.endpoint:'')},
 async wait(id,cb){for(let i=0;i<600;i++){const r=await api('runs/'+id);if(cb)cb(r.note);if(r.state==='done')return r.result;if(done(r.state))throw Error(r.note);await pause(750)}throw Error('等待超时，可稍后查看结果。')},
 trial(){return this.guard(async()=>{try{
 const before=JSON.stringify(this.cfg);await this.save()
 const test=await api('settings/preview',{version:this.policy.version})
 const r=await this.wait(test.id,n=>this.diagnosis=n)
 if(before!==JSON.stringify(this.cfg)||this.key)return this.notify('草稿已改变，请重新试跑')
 this.tested=test.id;this.testResult=r;this.diagnosis='试跑通过 · '+(r.response_mode||'仅脚本')+' · 可以发布此方案'
 }catch(e){this.diagnosis=e.message;throw e}})},
 async publish(){await api('settings/publish',{version:this.policy.version,test_id:this.tested});await this.settings();this.notify('已发布，新审查将使用 V'+this.policy.active)},
 async restore(rev){await api('settings/restore/'+rev,{version:this.policy.version});await this.settings();this.notify('已复制，请重新试跑后发布')}
 }
})
app.config.errorHandler=(e,vm)=>{if(vm?.notify)vm.notify(e.message);else console.error(e.message)}
app.mount('#app')

