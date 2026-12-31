const speaker='<path d="M11 4 5.5 9H2v6h3.5l5.5 5z"/>';
icons.speakerOff=speaker+'<path d="m16 9 6 6m0-6-6 6"/>';
icons.speakerOn=speaker+'<path d="M15 8q4 4 0 8m3-11q7 7 0 14"/>';

const shortFilm={
 template:'#short-film',props:['lang','active'],emits:['language','watch-full'],
 setup(props){
  const t=(zh,en)=>props.lang?en:zh;
  const {fps,duration,starts}=reelTiming;
  const lastFrame=cursorFrames.length-1;
  const cues=[
   ['上传论文','Upload paper'],['选择团队','Select team'],['分派任务','Assign tasks'],
   ['独立审查','Independent review'],['交叉复核','Cross-check'],
   ['追溯证据','Trace evidence'],['生成报告','Final report']
  ];
  const shell=Vue.ref(null),clip=Vue.ref(null),bubble=Vue.ref(null),track=Vue.ref(null);
  const muted=Vue.ref(true),paused=Vue.ref(true),expanded=Vue.ref(false),failed=Vue.ref(false);
  const cue=Vue.ref(0),second=Vue.ref(0);
  let visible=false,wantsPlay=!matchMedia('(prefers-reduced-motion: reduce)').matches;
  // Frame indices and pointer positions come from the 1920 x 1080 edit.
  function sync(time){
   const frame=Math.min(lastFrame,Math.max(0,Math.round(time*fps)));
   const [x,y]=cursorFrames[frame];
   let i=0;
   while(starts[i+1]<=frame)i++;
   cue.value=i;
   bubble.value.style.left=(x/19.2)+'%';
   bubble.value.style.top=(y/10.8)+'%';
   second.value=Math.floor(frame/fps);
   track.value.value=frame;
   track.value.style.setProperty('--played',frame/lastFrame*100+'%');
  }
  function playback(){
   const v=clip.value;
   if(!wantsPlay||document.hidden||!visible||!props.active){v.pause();return}
   v.play().catch(()=>{paused.value=v.paused});
  }
  function toggle(){wantsPlay=clip.value.paused;playback()}
  function audio(){muted.value=!muted.value;clip.value.muted=muted.value}
  function seek(e){
   const time=e.target.valueAsNumber/fps;
   clip.value.currentTime=time;
   sync(time);
  }
  function setExpanded(on){
   expanded.value=on;
   document.documentElement.classList.toggle('cinema',on);
  }
  function leave(){
   if(document.fullscreenElement===shell.value)document.exitFullscreen();
   else setExpanded(false);
  }
  async function expand(){
   if(expanded.value)return leave();
   try{await shell.value.requestFullscreen()}catch{setExpanded(true)}
  }
  Vue.watch(()=>props.active,playback);
  Vue.onMounted(()=>{
   const v=clip.value;
   v.muted=true;
   sync(0);
   if(v.requestVideoFrameCallback){
    function frame(_,data){sync(data.mediaTime);v.requestVideoFrameCallback(frame)}
    v.requestVideoFrameCallback(frame);
   }else{
    function tick(){sync(v.currentTime);if(!v.paused)requestAnimationFrame(tick)}
    v.addEventListener('playing',tick);
   }
   document.addEventListener('fullscreenchange',()=>setExpanded(document.fullscreenElement===shell.value));
   document.addEventListener('visibilitychange',playback);
   new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;playback()}).observe(shell.value);
  });
  return {t,cues,cue,second,duration,lastFrame,shell,clip,bubble,track,paused,muted,failed,expanded,toggle,audio,sync,seek,leave,expand};
 }
};
