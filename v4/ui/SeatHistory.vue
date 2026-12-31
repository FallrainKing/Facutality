<script setup>
import {computed,ref} from "vue";
const props=defineProps({trace:Object,dt:Function});
const kinds={"pi.compact":"压缩","pi.activity":"动态","expert.started":"独审","skill.load":"载入","review.ready":"封存","review":"交付","seat.failed":"中断","seat.waiting":"排队"};
const statuses={started:"开始",done:"完成",failed:"失败",partial:"部分完成"};
const expanded=ref(false), search=ref("");
const rows=computed(()=>props.trace.events.map(e=>({
  seq:e.seq,ts:e.ts,duration:e.duration, label:kinds[e.kind] || statuses[e.meta.status] || "进度",
  text:({"review":"独审意见已公开","review.ready":"独立初稿已封存","skill.load":"加载 Skill","expert.started":"收到独审任务"})[e.kind] || e.body,
  failed:e.meta.status==="failed"||e.kind==="seat.failed"
})).filter(x=>(x.text+x.label).toLowerCase().includes(search.value.trim().toLowerCase())).reverse());
</script>
<template>
 <section class="seat-log">
  <div class="trace-stats">
    <span>模型响应 <b>{{trace.count}}</b></span>
    <span>已知 tokens <b>{{trace.tokens.toLocaleString()}}</b></span>
    <span>上下文压缩 <b>{{trace.compacts}}</b></span>
  </div>
  <div class="search-bar"><h3>执行轨迹</h3>
    <input type="search" aria-label="筛选本席轨迹" placeholder="搜索操作" v-model="search" />
  </div>
  <div class="trail" :class="{expanded}">
    <p v-if="trace.busy">{{trace.label}}…</p>
    <div v-for="row of rows.slice(0,expanded?undefined:6)" :key="row.seq" class="trail-entry" :class="{bad:row.failed}">
      <time>{{dt(row.ts)}}</time><span>{{row.label}}</span><div>{{row.text}} <small v-if="row.duration>=1000"> · {{(row.duration/1000).toFixed(1)}} 秒</small></div>
    </div>
    <small v-if="!rows.length">{{search?'未找到匹配操作':'暂无执行记录'}}</small>
  </div>
  <button v-if="rows.length>6" class="text" @click="expanded=!expanded">{{expanded?'收起轨迹':'展开全部 '+rows.length+' 条轨迹'}}</button>
 </section>
</template>
<style scoped>
.seat-log{margin:16px 0 26px}
.trace-stats,.search-bar{display:flex;align-items:center;flex-wrap:wrap;gap:10px 26px}
.trace-stats{font-size:13px;color:var(--sub);font-variant-numeric:tabular-nums}
.trace-stats b{color:#202a39;margin-left:4px}
.search-bar{justify-content:space-between;margin:22px 0 8px}
.search-bar input{width:180px;padding:6px 10px;font-size:13px}
.search-bar h3{margin:0}
.trail{border-top:1px solid var(--line);margin-bottom:8px}
.trail.expanded{max-height:48vh;overflow:auto}
.trail-entry{display:grid;grid-template-columns:126px 68px 1fr;gap:10px;font-size:13px;line-height:1.65;padding:9px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.trail-entry time{color:var(--sub);font-variant-numeric:tabular-nums}
.trail-entry span{color:var(--ac)}
.trail-entry.bad,.trail-entry.bad span{color:#a7351b}
@media(max-width:640px){.trail-entry{grid-template-columns:122px 1fr}.trail-entry div{grid-column:1/-1}}
</style>
