const {createApp,ref,computed,nextTick,onMounted}=Vue;
const app=createApp({setup(){
 const stored=()=>{try{return localStorage.getItem('factuality-lang')}catch{return null}};
 const lang=ref((new URLSearchParams(location.search).get('lang')||stored())==='en'?1:0),t=(zh,en)=>lang.value?en:zh;
 const active=ref(''),menu=ref(false),step=ref(0),zoom=ref(1),viewport=ref(null),vid=ref(null),started=ref(false),time=ref(0),error=ref(false),playing=ref(false),seq=ref(0),running=ref(false),sample=ref(0),feature=ref(0);
 const current=computed(()=>steps[lang.value][step.value]),node=computed(()=>content.route[seq.value][0]);
 let timer,atimer;
 function stopTimers(){clearInterval(timer);clearInterval(atimer);playing.value=running.value=false}
 function go(i){stopTimers();step.value=i;focusPaper()}
 async function focusPaper(flash=false){
  await nextTick();const v=viewport.value;if(!v)return;
  const p=v.querySelector('#paper');p.style.zoom=(v.clientWidth-24)/800*zoom.value;
  p.querySelectorAll('.lit').forEach(n=>n.classList.remove('lit'));
  const nodes=p.querySelectorAll(current.value[6]);for(const el of nodes)el.classList.add('lit');
  const r=nodes[0].getBoundingClientRect(),b=v.getBoundingClientRect();
  v.scrollTop+=r.top-b.top-b.height*.35;v.scrollLeft+=r.left-b.left+r.width/2-v.clientWidth*.49;
  if(flash){if(b.top<65||b.bottom>innerHeight)v.scrollIntoView({block:'center'});if(!matchMedia('(prefers-reduced-motion: reduce)').matches)nodes.forEach(el=>el.animate([{background:'#eeb336'},{background:'#ffe697'}],700))}
 }
 function autoCase(){if(playing.value)return stopTimers();stopTimers();vid.value.pause();if(step.value===4)go(0);playing.value=true;
 timer=setInterval(()=>{if(step.value===4)return stopTimers();step.value++;focusPaper();if(step.value===4)stopTimers()},6500)}
 function chooseNode(id){jump(content.route.findIndex(r=>r[0]===id))}
 function jump(i){stopTimers();seq.value=i}
 function autoSystem(){if(running.value)return stopTimers();stopTimers();vid.value.pause();if(seq.value===content.route.length-1)seq.value=0;running.value=true;
 atimer=setInterval(()=>{seq.value++;if(seq.value>=content.route.length-1)stopTimers()},3600)}
 const stamp=s=>String(Math.floor(s/60)).padStart(2,'0')+':'+String(Math.floor(s%60)).padStart(2,'0');
 function playAt(s,scroll=true){
  started.value=true;error.value=false;time.value=s;
  const v=vid.value;
  v.currentTime=s;
  v.play().catch(e=>{if(e.name!=='AbortError'&&e.name!=='NotAllowedError')error.value=true});
  if(scroll)nextTick(()=>document.getElementById('demo').scrollIntoView({block:'start'}));
 }
 function backToShort(){vid.value.pause();started.value=false}
 function localize(){document.documentElement.lang=t('zh-CN','en');document.title=t('Factuality · 多智能体论文审查系统','Factuality · Multi-Agent Paper Review')}
 function switchLang(i){
  if(i===lang.value)return;const el=[...document.querySelectorAll('main, .film, main>section')].filter(e=>e.getBoundingClientRect().top<130).pop()||document.getElementById('main'),before=el.getBoundingClientRect().top;
  lang.value=i;localize();menu.value=false;
  try{localStorage.setItem('factuality-lang',i?'en':'zh');const url=new URL(location.href);url.searchParams.set('lang',i?'en':'zh');history.replaceState(null,'',url)}catch{}
  nextTick(()=>{focusPaper();window.scrollBy({top:el.getBoundingClientRect().top-before,behavior:'instant'})})
 }
 localize();
 onMounted(()=>{
  const els=content.nav.map(n=>document.getElementById(n[0]));
  function track(){active.value=scrollY<=5?'':innerHeight+scrollY>=document.documentElement.scrollHeight-5?'resources':els.filter(e=>e.getBoundingClientRect().top<=125).pop()?.id||''}
  window.addEventListener('scroll',track,{passive:true});window.addEventListener('resize',track);
  new ResizeObserver(()=>focusPaper()).observe(viewport.value);focusPaper();requestAnimationFrame(track);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stopTimers()})
 });
 return {...content,englishPaper,lang,t,active,menu,step,zoom,viewport,vid,started,time,error,playing,seq,running,sample,feature,current,node,go,focusPaper,autoCase,autoSystem,stopTimers,chooseNode,jump,stamp,playAt,backToShort,switchLang}
}});
app.component('ico',{props:['name'],setup:()=>({icons}),template:'<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" v-html="icons[name]"></svg>'});
app.component('short-film',shortFilm);
app.mount('#app');
