const phases = {
  plan: "制定分工", repair: "修正交付字段", review: "独立审查", dialog: "回应专家",
  route: "分配复核", cross: "交叉核查", summary: "汇总报告",
  amend: "合并补充", insert: "回应插话", follow: "回应追问",
  supplement: "补充核查", revision: "修订报告",
};
function phase(step = "") {
  return phases[step.split("-")[0].replace(/\d+$/, "")] || "";
}

// Older meetings only have model.start and native.progress events.
export function activityFor(room, runs) {
  if (!["running","answering","paused"].includes(room.status)) return [];
  if (room.status === "paused") return ["已暂停"];
  const current = new Map();
  for (const run of runs) current.set(run.actor, {run});
  for (const call of room.calls) {
    if (call.state === "sending")
      current.set(call.actor, {...current.get(call.actor), call});
  }
  const latest = room.events.findLast(e => ["skill.load","pi.activity","dispatch","report","review","cross","reply","insertion","route"].includes(e.kind));
  if (latest && ["pi.activity","skill.load"].includes(latest.kind) && !current.has(latest.actor))
    current.set(latest.actor,{});
  return Array.from(current, ([actor, {run,call}]) => {
    const start = room.events.findLast(e => e.actor === actor && e.kind === "skill.load");
    const name = phase(call?.details?.phase || run?.phase || start?.meta.step || call?.step);
    const action = room.events.findLast(e => e.actor === actor && e.seq > (start?.seq || 0)
      && ["pi.activity","native.progress"].includes(e.kind));
    const turn = call?.details?.turn || (call?.step.startsWith("tool-") && Number(call.step.split("-").at(-1)));
    const pending = call?.details?.context_summary ? "压缩上下文" : call ? "模型响应中" : "";
    const detail = action?.body || run?.stage;
    return [actor, name, turn && "第 " + turn + " 步", pending,
      detail && (pending ? "最近动作　" : "") + detail].filter(Boolean).join(" · ");
  });
}

export function reportRun(runs, selection, report) {
  if (report && (!selection || selection === "summary")) return null;
  return runs.find(r => r.id === selection) || (report ? null : runs[0]);
}

// Annotate Markdown text tokens only. All source text still passes through
// markdown-it escaping. Code, attributes and links are never rewritten.
export function speakerPattern(actors) {
  const names = actors.map(a=>a.name).filter(Boolean).sort((a,b)=>b.length-a.length);
  if (!names.length) return null;
  return new RegExp("(^|[^a-zA-Z0-9_@])([@＠]?(?:" +
    names.map(n=>n.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")).join("|") +
    "))(?![a-zA-Z0-9_])", "g");
}
export function highlight(md) {
  const original = md.renderer.rules.text;
  md.renderer.rules.text = (tokens,i,options,env,self) => {
    if (!env.speakers) return original(tokens,i,options,env,self);
    const text = tokens[i].content, escape = md.utils.escapeHtml;
    let pos = 0, html = "";
    for (const m of text.matchAll(env.speakers)) {
      html += escape(text.slice(pos,m.index)+m[1]) + '<mark class="speaker">' + escape(m[2]) + '</mark>';
      pos = m.index + m[0].length;
    }
    return html + escape(text.slice(pos));
  };
}

// Per-seat timeline survives reconnects and repeated expert.started events.
// Only committed activity is displayed. No draft text is needed while sealed.
export function seatTrace(room, name) {
  const calls = room.calls.filter(c=>c.actor===name);
  const raw = room.events.filter(e=>e.actor===name &&
    ["seat.failed","seat.waiting","expert.started","native.progress","pi.activity","pi.compact","review.ready","review","skill.load"].includes(e.kind));
  const starts = new Map();
  const events=[];
  for(const e of raw) {
    const id=e.meta?.action_id;
    if(id && e.meta.status==="started") starts.set(id,e);
    const prior=id && starts.get(id);
    if(prior && prior!==e) {
      starts.delete(id);
      events.push({...e,duration:Math.max(0,e.ts-prior.ts),body:e.meta.source_name?e.body+" · "+e.meta.source_name:e.body});
    } else if(!prior) events.push(e);
  }
  events.push(...starts.values());
  events.sort((a,b)=>a.seq-b.seq);
  const call = calls.at(-1);
  const last = events.at(-1);
  const action = events.findLast(e=>e.kind==="native.progress" || e.kind==="pi.activity");
  const step = call?.details?.turn || (call?.step?.startsWith("tool-") && Number(call.step.split("-").at(-1)));
  const active = ["running","answering"].includes(room.status);
  const failure = last?.kind==="seat.failed" || last?.meta?.workspace==="failed" ||
    ["工作区创建失败","执行中断","工作区恢复失败"].includes(last?.body);
  const waiting = last?.kind==="seat.waiting" || last?.meta?.workspace==="queued";
  const busy = active && !failure && !waiting && call?.state==="sending";
  const label = failure ? "已中断" : room.status==="paused" ? "已暂停" :
    !active ? "" : waiting ? "排队中" :
    last?.meta?.workspace==="starting" ? "申请工作区" :
    last?.meta?.workspace==="restoring" ? "恢复中" :
    busy ? call.details?.context_summary ? "压缩上下文" : "模型响应中" :
    last?.kind==="pi.compact" ? "已压缩上下文" :
    last?.meta?.status==="started" ? "执行工具" : "独立审查中";
  const ready = events.find(e=>e.kind==="review.ready" || e.kind==="review");
  const partial = !!ready && (ready.meta?.partial || events.some(e=>e.seq<ready.seq && e.kind==="native.progress" && e.meta?.status==="partial"));
  return {calls, events, label, failure, waiting, busy, step, partial,
    detail: waiting || failure ? last?.body : action?.body,
    at:(waiting || failure ? last : action)?.ts,
    count:calls.filter(c=>c.state==="ok").length,
    tokens:calls.reduce((sum,c)=>sum+(c.tokens||0),0),
    compacts:events.filter(e=>e.kind==="pi.compact").length};
}
