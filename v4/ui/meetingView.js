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
