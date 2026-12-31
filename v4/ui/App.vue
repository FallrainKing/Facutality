<script setup>
import {
  ref,
  computed,
  watch,
  nextTick,
  defineAsyncComponent,
  markRaw,
} from "vue";
import {
  Share2,
  LockKeyhole,
  UserRound,
  Workflow,
  Feather,
  Plus,
  PanelsTopLeft,
  MessagesSquare,
  Cpu,
  Users,
  Library,
  ChartNoAxesCombined,
  Network,
  Settings,
  Menu,
  ArrowUp,
  Paperclip,
  ChevronRight,
  LogOut,
  Bell,
  Pause,
  Play,
  Square,
  FileText,
  Trash2,
  Pencil,
  Download,
} from "lucide-vue-next";
import Inbox from "./Inbox.vue";
import InviteLanding from "./InviteLanding.vue";
import Groups from "./Groups.vue";
import Security from "./Security.vue";
import Actions from "./Actions.vue";
import Plaza from "./Plaza.vue";
import AccountEntry from "./AccountEntry.vue";
import RoomSharing from "./RoomSharing.vue";
import NewQuestion from "./NewQuestion.vue";
import ReviewRequest from "./ReviewRequest.vue";
import Composer from "./Composer.vue";
import PaneDivider from "./PaneDivider.vue";
import Dashboard from "./Dashboard.vue";
import { clearPapers } from "./pdfCache.js";
import ExpertCard from "./ExpertCard.vue";
import NativeRun from "./NativeRun.vue";
import ModelCalls from "./ModelCalls.vue";
import NativeReport from "./NativeReport.vue";
import SkillPicker from "./SkillPicker.vue";
import MarkdownIt from "markdown-it";
import SeatHistory from "./SeatHistory.vue";
import { seatTrace, activityFor, reportRun, speakerPattern, highlight } from "./meetingView.js";
import { mergeMeeting } from "./meetingState.js";
const live = ref();
const Reader = defineAsyncComponent(() => import("./Reader.vue"));
const Live = defineAsyncComponent(() => import("./Live.vue"));
const md = new MarkdownIt({ html: false, breaks: true }).disable([
  "image",
  "link",
  "autolink",
]);
highlight(md);
const speakers = computed(() => speakerPattern(room.value?.actors || []));
const fmt = (s) => md.render(s || "", { speakers: speakers.value });
const desk = ref(),
  page = ref("home"),
  room = ref(),
  tab = ref("room"),
  navOpen = ref(false),
  membersOpen = ref(false),
  busy = ref(false),
  toast = ref(""),
  roomSharing = ref(null),
  roomFilter = ref("all"),
  search = ref(""),
  edit = ref(),
  share = ref(),
  modelTests = ref({}),
  settings = ref({}),
  target = ref(""),
  draft = ref(""),
  mode = ref("say"),
  version = ref(0),
  goal = ref(""),
  files = ref([]),
  team = ref(""),
  selectShareSpace = ref(false),
  feed = ref(),
  paper = ref(0),
  pg = ref(1),
  logs = ref([]),
  authReady = ref(false);
const identity = ref({});
function identityStatus() {
  api("identity")
    .then((x) => (identity.value = x))
    .catch(() => (identity.value = {}));
}
const workspace = ref(sessionStorage.getItem("workspace") || "organization"),
  personal = computed(() => workspace.value === "personal");
const publishing = ref(),
  jump = ref(""),
  inbox = ref({ unread: 0, tasks: 0, items: [] });
const inPlaza = computed(
  () => page.value in groups || ["plaza", "manage"].includes(page.value),
);
let inboxSeq = 0;
async function loadInbox(mark) {
  if (!desk.value) return;
  const n = ++inboxSeq,
    person = desk.value.me.id;
  const url =
    "plaza/messages" +
    (mark ? "/read" : page.value === "messages" ? "" : "?summary=true");
  try {
    const data = await api(url, mark);
    if (n === inboxSeq && desk.value?.me.id === person)
      inbox.value = {
        ...inbox.value,
        ...data,
        loaded: !!data.items,
        error: "",
      };
    return data;
  } catch (e) {
    if (n === inboxSeq) inbox.value.error = e.message;
    if (mark) throw e;
  }
}
watch(
  () => desk.value?.me.id,
  () => {
    modelTests.value = {};
    inbox.value = { unread: 0, tasks: 0, items: [] };
    loadInbox();
  },
);
watch(page, () => loadInbox());
setInterval(() => {
  if (!document.hidden && !busy.value) loadInbox();
}, 15000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) loadInbox();
});
async function visit(x) {
  const list = await loadInbox({ id: x.id });
  const y = list.items.find((a) => a.id === x.id);
  if (!y?.target) return;
  if (y.target === "room" || y.target === "report" || y.target === "library") {
    if (y.gid && y.gid !== workspace.value) {
      if (!confirm("切换至" + (y.group || "个人空间") + "查看？")) return;
      sessionStorage.setItem(
        "inboxLink",
        JSON.stringify({ id: y.id, person: me.value.id }),
      );
      return changeSpace(y.gid, "#/messages");
    }
    if (y.target !== "library")
      return open(y.ref, y.target === "report" ? "report" : "room");
    await refresh();
    const a = item(y.ref);
    if (!a) return show("分享已失效");
    return openLibrary(a);
  }
  jump.value = y.ref;
  go(y.target === "manage" ? "manage" : "plaza");
}
async function followMessage() {
  const raw = sessionStorage.getItem("inboxLink");
  if (!raw) return;
  sessionStorage.removeItem("inboxLink");
  const x = JSON.parse(raw);
  if (x.person === me.value.id) await act(() => visit(x));
}
function republish(x) {
  const a = item(x.source);
  if (!a) return show("请先恢复源资源");
  publishing.value = { ...a, previous: x };
}

const nav = [
  ["home", "工作看板", PanelsTopLeft],
  ["sessions", "我的会话", MessagesSquare],
  ["team", "资源广场", Library],
  ["model", "模型连接", Cpu],
  ["org", "组织与成员", Network],
  ["messages", "消息", Bell],
];
const names = {
    skill: "Skill",
    team: "团队",
    model: "模型连接",
    expert: "专家",
  },
  roles = ["超级管理员", "管理员", "普通用户"];
const groups = { team: "团队库", expert: "专家库", skill: "Skill 库" },
  cfg = { settings: "执行默认值", account: "账户与安全" };
const tabs = {
  room: "圆桌会议",
  reader: "原文与批注",
  report: "综合报告",
  files: "材料",
  logs: "执行记录",
};
const states = {
  running: "审查中",
  paused: "已暂停",
  answering: "回复中",
  failed: "执行失败",
  stopped: "已停止",
  complete: "已完成",
};
const kinds = {
  plan: "主持人规划",
  route: "分发复核",
  cross: "交叉核查",
  summary: "报告汇总",
  review: "独立审查",
  insert: "处理中途插话",
  follow: "事后追问",
  supplement: "补充核查",
  tool: "智能体执行",
  revision: "修订报告",
  amend: "合并补充",
};
function stepLabel(step = "") {
  const [kind, scope, ...parts] = step.split("-");
  if (kind === "peer") return "委派助手 · 第 " + (Number(parts.at(-1)) || 1) + " 步";
  if (kind !== "tool") return kinds[kind] || "核验";
  const index = Number(parts.at(-1));
  const label =
    nativeRuns.value.some((run) => run.id === scope) && parts.length === 1
      ? "智能体执行"
      : "子任务";
  return Number.isInteger(index) && index > 0
    ? label + " · 第 " + index + " 步"
    : label;
}
function seeSpeech(seq) {
  document.getElementById("speech-"+seq)?.scrollIntoView({behavior:"smooth",block:"center"})
}
const captions = {
  note: "原文批注",
  goal: "审查目标",
  dispatch: "主持人分派",
  "chair.default": "补充分工",
  "chair.pending": "待核实",
  "expert.started": "独立审查",
  "seat.waiting": "独立审查",
  review: "独立审查",
  route: "主持人转交",
  cross: "交叉核查",
  question: "我的问题",
  accepted: "接收插话",
  speech: "圆桌发言",
  "discussion.open": "讨论开始",
  "summary.start": "汇总开始",
  "review.blocked": "交付不完整",
  "compact.request": "压缩请求",

  insertion: "插话答复",
  reply: "事后答复",
  report: "完整报告",
  error: "执行异常",
  control: "运行控制",
};
const dt = (t) =>
  new Date(t).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
const me = computed(() => desk.value?.me || {}),
  own = computed(() => me.value.id === room.value?.owner),
  members = computed(() => desk.value?.members || []);
const list = computed(() =>
  (desk.value?.rooms || []).filter(
    (x) =>
      (page.value !== "sessions" ||
        roomFilter.value === "all" ||
        (roomFilter.value === "mine" && x.owner === me.value.id) ||
        (roomFilter.value === "received" && x.owner !== me.value.id) ||
        (roomFilter.value === "sent" &&
          x.owner === me.value.id &&
          x.sharing)) &&
      [
        x.title,
        x.owner_display || "",
        ...(x.filenames || []),
        x.version ? "综合报告 V" + x.version : "",
      ]
        .join(" ")
        .toLowerCase()
        .includes(search.value.toLowerCase()),
  ),
);
const active = computed(() =>
  ["running", "paused", "answering"].includes(room.value?.status),
);
const reviews = computed(
  () =>
    new Set(
      room.value.events.filter((e) => e.kind === "review").map((e) => e.actor),
    ),
);
const submitted = computed(() => room.value.actors.slice(1).filter(a =>
  reviews.value.has(a.name) || room.value.cards?.[a.id]?.ready).length);
const pendingSpeech = computed(() => {
  const items = room.value.events;
  const answered = new Set(items.filter(e=>e.kind==="speech" && e.meta.reply_to).map(e=>e.meta.reply_to));
  return new Set(items.filter(e=>e.kind==="speech" && e.meta.intent==="question" && !answered.has(e.seq)).map(e=>e.seq));
});
const awaitingPartial=computed(()=>room.value.status==="failed" &&
  room.value.events.findLast(e=>["review.blocked","discussion.open","control"].includes(e.kind))?.kind==="review.blocked");
const independent = computed(()=>room.value.events.some(e=>e.kind==="dispatch") &&
  !room.value.events.some(e=>e.kind==="discussion.open") && !room.value.version);
const seats = computed(()=>new Map(room.value.actors.map(a=>[a.name,seatTrace(room.value,a.name)])));
const traceName = ref("");
const traceNames = computed(()=>[...new Set([...room.value.actors.map(a=>a.name),
  ...room.value.calls.map(c=>c.actor),...nativeRuns.value.map(r=>r.actor)])]);
const selectedName = computed(()=>traceNames.value.includes(traceName.value) ? traceName.value :
  room.value.calls.findLast(c=>c.state==="sending")?.actor || traceNames.value[0]);
const traceView = computed(()=>seats.value.get(selectedName.value) || seatTrace(room.value,selectedName.value));
function showTrace(name) {
  traceName.value=name;
  tab.value="logs";
  route();
}
const msgs = computed(() =>
  room.value.events.filter((e, i, all) => {
    if (e.kind==="error" && e.body.startsWith("独审存在必要交付缺口") && all.some(t=>t.kind==="review.blocked")) return false;
    if (e.kind==="seat.waiting") return independent.value && active.value && !room.value.cards?.[e.meta.agent] &&
      all.findLast(t=>t.actor===e.actor && t.kind==="seat.waiting")===e;
    if (!captions[e.kind]) return false;
    if (e.kind === "review" && room.value.cards?.[e.meta.agent]) return false;
    return (
      e.kind !== "expert.started" ||
      all.findIndex(
        (t) => t.kind === e.kind && t.meta.agent === e.meta.agent,
      ) === i
    );
  }).sort((a,b)=>{
    if(!active.value || !independent.value) return 0;
    const card=e=>Number(["expert.started","seat.waiting"].includes(e.kind));
    return card(a)-card(b);
  }),
);
const revision = (r) =>
  Object.values(r.cards || {}).reduce((n, x) => n + x.rev, 0);

const report = computed(
  () =>
    room.value?.reports.find((a) => a.version === version.value) ||
    room.value?.reports[0],
);
const nativeId = ref(""),
  nativeContext = ref(null),
  reportPane = ref(),
  comments = ref();
const nativeRuns = computed(() => {
  const runs = room.value?.native || [];
  if (room.value?.status !== "stopped") return runs;
  // The room is stopped immediately. An in-flight request may still return.
  return runs.map((run) =>
    run.state === "running" ||
    (run.state === "failed" && run.stage === "执行中断")
      ? { ...run, state: "stopped", stage: "会话已停止" }
      : run,
  );
});
const runningNative = computed(() =>
  active.value ? nativeRuns.value.filter((r) => r.state === "running") : [],
);
const activity = computed(() => activityFor(room.value, runningNative.value));
const skillGroups = computed(() => {
  const groups = new Map();
  const phases = new Map();
  for (const e of room.value.events) {
    if (e.kind === "model.start" && e.meta.phase && e.meta.step?.startsWith("tool-"))
      phases.set(e.meta.step.split("-")[1],e.meta.phase);
  }
  for (const r of nativeRuns.value) {
    if (!groups.has(r.actor)) groups.set(r.actor, []);
    const step = (r.phase || phases.get(r.id) || "").split("-")[0].replace(/\d+$/, "");
    groups.get(r.actor).push({run:r, phase:kinds[step] || (step==="dialog" ? "回应专家" : "执行记录")});
  }
  return Array.from(groups, ([actor,items]) => ({actor,items:items.reverse()}));
});
const recentActions = computed(() => room.value.events.filter(e =>
  e.kind === "pi.activity" || (e.kind === "native.progress" && e.meta.tool === "fetch" && e.meta.status !== "started")
).slice(-30).reverse());
function showFinal() {
  version.value = 0;
  nativeId.value = "";
  tab.value = "report";
}
function participantLabel(actor, index) {
  const r = room.value,
    name = actor.name;
  const trace=seats.value.get(name);
  if(index && independent.value && !r.cards?.[actor.id]?.ready && (r.cards?.[actor.id] || trace?.waiting) && trace?.label)
    return trace.label;
  if (runningNative.value.some((x) => x.actor === name))
    return r.status === "paused" ? "已暂停" : index ? "核验中" : "进行中";
  if (r.calls.some((c) => c.actor === name && c.state === "sending"))
    return "调用中";
  const run = nativeRuns.value.findLast((x) => x.actor === name);
  if (!index && r.status === "complete" && r.version) return "已总结";
  if (run?.state === "failed") return "已中断";
  if (run?.state === "partial") return "部分交付";
  const card = r.cards?.[actor.id];
  if (trace?.partial) return "部分交付";
  if (card?.sealed && card.ready) return "已封存";
  if (!index && !r.version && !reviews.value.size && r.events.some(e=>e.kind==="dispatch")) return "已分派";
  const event = r.events.findLast(e=>e.actor===name && e.kind==="native.progress");
  if (card?.sealed && event?.body==="执行中断") return "已中断";
  if (card?.delivered && (card.warnings.length || card.missing || card.gaps)) return "部分核查";
  if (reviews.value.has(name)) return "已交付";
  if (run?.state === "done") return "已交付";
  if (r.status === "stopped" || r.status === "failed") return states[r.status];
  return index ? "待命" : r.version ? "已总结" : "协调中";
}
const currentRuns = computed(() =>
  nativeRuns.value.filter((x) =>
    !x.report_version
      ? version.value === 0 || report.value?.version === room.value?.version
      : x.report_version === report.value?.version,
  ),
);
const selectedRun = computed(() => {
  return reportRun(currentRuns.value, nativeId.value, report.value);
});
function openNative(run) {
  nativeId.value = run.id;
  version.value = run.report_version || 0;
  tab.value = "report";
  nextTick(() => reportPane.value?.scrollTo(0, 0));
}
let anchorRequest = 0;
async function openEvidence(context, evidence = context.evidence[0]) {
  const seq = ++anchorRequest;
  if (
    !evidence ||
    context.room !== room.value?.id ||
    selectedRun.value?.id !== context.run
  )
    return;
  try {
    const m = await api(
      "rooms/" +
        context.room +
        "/native/" +
        encodeURIComponent(context.run) +
        "/anchor/" +
        encodeURIComponent(evidence.id),
    );
    if (
      seq !== anchorRequest ||
      context.room !== room.value?.id ||
      selectedRun.value?.id !== context.run ||
      !["reader", "report"].includes(tab.value)
    )
      return;
    if (!m || !room.value.files.some((f) => f.id === m.file))
      return show("该证据没有可用的原文");
    nativeContext.value = { ...context, selected: evidence.id };
    locate({ ...m, rects: m.rects || [] }, true);
    nextTick(() => {
      comments.value?.scrollTo(0, 0);
      comments.value?.closest(".reader")?.scrollTo(0, 0);
    });
  } catch (error) {
    if (seq === anchorRequest) show(error.message);
  }
}
watch([nativeId, version, () => room.value?.id], () => {
  nativeContext.value = null;
  anchorRequest++;
});
watch(tab, (v) => {
  if (!["reader", "report"].includes(v)) {
    nativeContext.value = null;
    anchorRequest++;
  }
});
const label = computed(() =>
  page.value === "new"
    ? "新建会话"
    : page.value in cfg
      ? "设置"
      : inPlaza.value
        ? "资源广场"
        : nav.find((n) => n[0] === page.value)?.[1],
);
const get = (k) => (desk.value?.items || []).filter((a) => a.kind === k),
  item = (id) => desk.value?.items.find((x) => x.id === id),
  display = (i) => members.value.find((x) => x.id === i)?.display || "—";
const fileUrl = (f) => "/api/rooms/" + room.value.id + "/files/" + f.id;
let timer;
function show(s) {
  toast.value = s;
  clearTimeout(timer);
  timer = setTimeout(() => (toast.value = ""), 4800);
}
async function api(path, data, method) {
  let t = Date.now(),
    res = await fetch("/api/" + path, {
      method: method || (data ? "POST" : "GET"),
      headers: {
        "X-Workspace": workspace.value,
        ...(data && !(data instanceof FormData)
          ? { "Content-Type": "application/json" }
          : {}),
      },
      body:
        data instanceof FormData
          ? data
          : data
            ? JSON.stringify(data)
            : undefined,
    });
  let x = await res.json().catch(() => ({}));
  console.info(
    "Factuality",
    method || (data ? "POST" : "GET"),
    path.replace(/[a-f0-9]{24}/g, "…"),
    res.status,
    Date.now() - t,
  );
  if (!res.ok) {
    if (res.status === 403) {
      clearPapers();
      if (path === "desk" && workspace.value !== "organization")
        changeSpace("organization");
      if (path.startsWith("rooms/")) {
        const id = path.split("/")[1];
        if (desk.value)
          desk.value.rooms = desk.value.rooms.filter((x) => x.id !== id);
        if (roomSharing.value?.id === id) roomSharing.value = null;
        if (room.value?.id === id) {
          go("sessions");
          show("会话已关闭或分享已撤销");
        }
        refresh().catch(() => {});
      }
    }
    if (res.status === 401) {
      clearPapers();
      roomSharing.value = null;
      desk.value = null;
      room.value = null;
      initialized = false;
    }
    const error = Error(
      typeof x.detail === "string" ? x.detail : "请求失败 " + res.status,
    );
    error.status = res.status;
    throw error;
  }
  return x;
}
async function act(fn) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
  } catch (e) {
    show(e.message);
  } finally {
    busy.value = false;
  }
}
let refreshSeq = 0;
async function refresh() {
  const request = ++refreshSeq;
  const result = await api("desk");
  if (request !== refreshSeq) return;
  desk.value = result;
  for (const [id, test] of Object.entries(modelTests.value)) {
    const model = item(id);
    if (!model || model.invalid || model.rev !== test.rev)
      delete modelTests.value[id];
  }
  if (
    room.value &&
    !own.value &&
    !result.rooms.some((x) => x.id === room.value.id)
  ) {
    clearPapers();
    go("sessions");
    show("此会话已停止分享");
  }
  const m = me.value;
  if (!initialized) {
    workspace.value = m.space || "organization";
    initialized = true;
  }
  if (!item(team.value))
    team.value = item(m.prefs.team)?.id || get("team")[0]?.id || "";
}
let initialized = false,
  restoring = false,
  routeSeq = 0;
const paths = {
  home: "dashboard",
  sessions: "sessions",
  new: "new",
  team: "plaza",
  expert: "library/experts",
  skill: "library/skills",
  model: "models",
  org: "organization",
  plaza: "plaza/browse",
  manage: "plaza/manage",
  messages: "messages",
  settings: "settings",
  account: "settings/account",
  share: "settings/legacy",
};
const sourceFilter = ref("");
const availableModels = computed(() => get("model").filter((x) => !x.invalid));
const preferredModel = computed(
  () =>
    availableModels.value.find((x) => x.id === me.value.prefs?.model)?.id || "",
);
const defaultModel = computed(
  () =>
    preferredModel.value ||
    (availableModels.value.length === 1 ? availableModels.value[0].id : ""),
);
const pendingKey = "factuality.invite"
function incoming(){
 const match=location.hash.match(/^#(?:\/invite\/)?([A-Za-z0-9_-]{32})$/)
 return match?.[1] || (location.hash.startsWith("#/invite/") ? "invalid" : "")
}
const landing=ref(incoming())
const pending=ref(null)
try {
 const saved=JSON.parse(sessionStorage.getItem(pendingKey))
 if(!landing.value && saved?.until>Date.now() && ["#/register","#/login","#/forgot","#/dashboard",""].includes(location.hash))pending.value=saved
 else sessionStorage.removeItem(pendingKey)
}catch{sessionStorage.removeItem(pendingKey)}
function forgetInvite(){sessionStorage.removeItem(pendingKey);pending.value=null}
function openInvitation(input){
 const t=input.trim().split("#").pop().replace(/^\/invite\//,"")
 location.hash="/invite/"+(/^[A-Za-z0-9_-]{32}$/.test(t)?t:"invalid")
}
function authInvite(mode,info){
 const state={...info,token:landing.value,until:Date.now()+1800000}
 sessionStorage.setItem(pendingKey,JSON.stringify(state));pending.value=state
 history.replaceState(null,"","#/"+mode)
 landing.value=""
}
function cancelInvitation(){
 forgetInvite()
 history.replaceState(null,"",desk.value?"#/organization":"#/login")
 landing.value=""
 if(desk.value) go("org")
}
async function switchInviteAccount(){
 await api("logout",{})
 sessionStorage.removeItem("workspace")
 clearPapers()
 location.reload()
}
function enterGroup(id){
 forgetInvite()
 changeSpace(id,"#/organization")
}
function route(save = false) {
  if (landing.value) return;
  if (!desk.value || restoring) return;
  let path = paths[page.value];
  if (room.value) {
    path =
      "sessions/" +
      room.value.id +
      "/" +
      (tab.value === "room" ? "chat" : tab.value);
    if (tab.value === "logs" && selectedName.value) {
      traceName.value=selectedName.value;
      path += "?seat="+encodeURIComponent(selectedName.value);
    }
    if (tab.value === "reader" && room.value.files[paper.value])
      path += "/" + room.value.files[paper.value].id + "?page=" + pg.value;
    if (tab.value === "report") {
      if (report.value) path += "/" + report.value.version;
      if (currentRuns.value.length && nativeId.value)
        path += "?skill=" + encodeURIComponent(nativeId.value);
    }
  }
  if (path && location.hash !== "#/" + path)
    history[save ? "replaceState" : "pushState"](null, "", "#/" + path);
}
async function restore() {
  landing.value=incoming()
  if(landing.value){forgetInvite();return}
  if (!desk.value) return;
  if(pending.value){
    const t=pending.value.token
    forgetInvite()
    history.replaceState(null,"","#/invite/"+t)
    landing.value=t
    return
  }
  const n = ++routeSeq;
  restoring = true;
  try {
    const [path, query] = location.hash.slice(2).split("?"),
      [base, id, key, v] = path.split("/");
    if (base === "sessions" && id && /^[a-f0-9]{24}$/.test(id)) {
      if (room.value?.id !== id) {
        const a = await api("rooms/" + id);
        if (n !== routeSeq) return;
        setRoom(a);
      }
      tab.value = Object.hasOwn(tabs, key) ? key : "room";
      if(tab.value==="logs") traceName.value=new URLSearchParams(query).get("seat")||"";
      if (tab.value === "report") {
        version.value = Number(v) || 0;
        nativeId.value = new URLSearchParams(query).get("skill") || "";
      } else if (tab.value !== "reader") version.value = 0;
      paper.value = Math.max(
        0,
        room.value.files.findIndex((f) => f.id === v),
      );
      const requested = Number(new URLSearchParams(query).get("page"));
      pg.value = requested || 1;
      mark.value = requested ? { page: pg.value } : null;
    } else if (path === "library/teams") go("team");
    else go(Object.keys(paths).find((k) => paths[k] === path) || "home");
  } catch (e) {
    show(e.message);
    go("home");
  } finally {
    await nextTick();
    if (n === routeSeq) {
      restoring = false;
      route(true);
    }
  }
}
window.addEventListener("popstate", restore);
window.addEventListener("hashchange", () => {
  if (!restoring) restore();
});
watch([tab, version, paper, nativeId], () => route());
watch(pg, () => {
  if (tab.value === "reader") route(true);
});
if (location.hash === "#/identity-error") {
  show("组织登录未完成，请用原账号登录后检查身份绑定");
  history.replaceState(null, "", "/");
}
identityStatus();
api("session")
  .then(async (s) => {
    if (s) {
      await refresh();
      await restore();
      await followMessage();
    }
  })
  .catch(() => {})
  .finally(() => (authReady.value = true));
async function signedIn() {
  identityStatus();
  await refresh();
  await restore();
}
async function logout() {
  clearPapers();
  await api("logout", {});
  sessionStorage.removeItem("workspace");
  location.replace("/");
}
function changeSpace(value, path = "#/dashboard") {
  clearPapers();
  sessionStorage.setItem("workspace", value);
  history.replaceState(null, "", path);
  location.reload();
}
const assets = computed(() =>
  get(page.value).filter(
    (a) =>
      a.name.toLowerCase().includes(search.value.trim().toLowerCase()) &&
      (!sourceFilter.value || source(a) === sourceFilter.value),
  ),
);
function useGroup(x) {
  if (x.kind === "team") {
    team.value = x.id;
    go("new");
  } else {
    go(x.kind);
    search.value = x.name;
    sourceFilter.value = source(x);
  }
}
function continueQuestion(text) {
  go("new");
  goal.value = text;
  nextTick(() => document.querySelector(".opening textarea")?.focus());
}
function openLibrary(x) {
  go(x.kind);
  search.value = x.name;
  sourceFilter.value = source(x);
  nextTick(() =>
    document
      .getElementById("asset-" + x.id)
      ?.scrollIntoView({ block: "center" }),
  );
}
async function installed(k, id) {
  await refresh();
  if (item(id)) openLibrary(item(id));
  else go(k);
  show("已添加到我的库");
}
function go(p) {
  roomSharing.value = null;
  if (p !== "sessions") roomFilter.value = "all";
  if (personal.value && p === "share") p = "home";
  publishing.value = null;
  if (p === "messages" && page.value === p) loadInbox();
  page.value = p;
  sourceFilter.value = "";
  navOpen.value = false;
  edit.value = null;
  share.value = null;
  search.value = "";
  if (p !== "meeting") room.value = null;
  if (p in cfg)
    settings.value = {
      display: me.value.display,
      team: me.value.prefs.team || "",
      model: preferredModel.value,
      cache: me.value.prefs.cache || "session",
    };
  if (p === "new") {
    target.value = "";
  }
  if (p !== "meeting") route();
}
async function open(id, t = "room") {
  const a = await api("rooms/" + id);
  setRoom(a, t);
  route();
}
function setRoom(a, t = "room") {
  if (typeof a.personal === "boolean" && a.personal !== personal.value) {
    changeSpace(a.personal ? "personal" : "organization", location.hash);
    return;
  }
  go("meeting");
  membersOpen.value = false;
  room.value = a;
  traceName.value="";
  tab.value = t;
  paper.value = 0;
  pg.value = 1;
  mark.value = null;
  anchor.value = null;
  nativeId.value = "";
  nativeContext.value = null;
  draft.value = "";
  target.value = "";
  version.value = 0;
  mode.value = "say";
  bottom();
}
function onDelta(delta) {
  const old = room.value;
  const next = mergeMeeting(old, delta);
  if (!next || next === old) return;
  const near = !feed.value || feed.value.scrollHeight - feed.value.scrollTop - feed.value.clientHeight < 130;
  room.value = next;
  if (near) bottom();
  if (old.status !== next.status) refresh().catch(() => {});
}
function verifyStream() {
  if (room.value) api("rooms/" + room.value.id + "/access").catch(() => {});
}
async function sync(ev) {
  const r = room.value;
  if (
    !r ||
    (ev && ev.seq <= r.events.at(-1)?.seq && ev.revision === revision(r))
  )
    return;
  const a = await api("rooms/" + r.id);
  if (
    room.value?.id !== r.id ||
    a.events.at(-1)?.seq < room.value.events.at(-1)?.seq ||
    (a.events.at(-1)?.seq === room.value.events.at(-1)?.seq &&
      revision(a) < revision(room.value))
  )
    return;
  const near =
    !feed.value ||
    feed.value.scrollHeight - feed.value.scrollTop - feed.value.clientHeight <
      130;
  room.value = a;
  if (near) bottom();
  if (!active.value || r.status !== a.status) await refresh();
}
let checking = false;
async function verifyShare() {
  if (checking || !room.value || own.value) return;
  checking = true;
  try {
    await api("rooms/" + room.value.id + "/access");
  } catch {
  } finally {
    checking = false;
  }
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) verifyShare();
});
setInterval(() => {
  if (room.value && !own.value && !active.value) verifyShare();
  else if (
    !busy.value &&
    desk.value &&
    ["home", "sessions"].includes(page.value)
  )
    refresh().catch(() => {});
}, 5000);
function bottom() {
  nextTick(() => {
    if (feed.value) feed.value.scrollTop = feed.value.scrollHeight;
  });
}
// Keep the latest message in view while resizing, unless reading history.
watch(feed, (el, _, cleanup) => {
  if (!el) return;
  let pinned = true,
    width,
    height;
  const track = () => {
    if (height && el.clientWidth === width && el.clientHeight === height)
      pinned = el.scrollHeight - el.scrollTop - height < 8;
  };
  const observer = new ResizeObserver(() => {
    width = el.clientWidth;
    height = el.clientHeight;
    if (pinned && height)
      el.scrollTo({ top: el.scrollHeight, behavior: "instant" });
  });
  el.addEventListener("scroll", track, { passive: true });
  observer.observe(el);
  cleanup(() => {
    el.removeEventListener("scroll", track);
    observer.disconnect();
  });
});
watch(tab, (v) => {
  if (v === "room") bottom();
});
const send = (x, attachments, reset) =>
  act(async () => {
    if (page.value === "new") {
      if (!team.value) return show("请选择团队");
      await start(x, attachments);
    } else {
      const id = room.value.id;
      const action = {...x, version: version.value || room.value.version};
      if (attachments.length) {
        const form = new FormData();
        form.append("payload", JSON.stringify({...action, cmd: crypto.randomUUID()}));
        for (const f of attachments) form.append("files", f);
        await api("rooms/" + id + "/message", form);
        await sync();
      } else {
        if (!live.value) throw Error("正在连接会议，请稍后发送");
        await live.value.send(action);
      }
      bottom();
    }
    reset();
  });
async function start(x, attachments) {
  const form = new FormData();
  form.append(
    "goal",
    x.text || "按团队技能全面审查附件，提供依据、分歧与建议。",
  );
  form.append("team", team.value);
  form.append("cmd", crypto.randomUUID());
  form.append("connection", x.connection);
  form.append("skills", JSON.stringify(x.skills));
  for (let f of attachments) form.append("files", f);
  const a = await api("rooms", form);
  goal.value = "";
  files.value = [];
  await refresh();
  await open(a.id);
}
const mark = ref(),
  anchor = ref();
function locate(m, native = false) {
  if (!native) nativeContext.value = null;
  const i = room.value.files.findIndex((f) => f.id === m.file);
  if (i < 0) return show("没有对应原文");
  paper.value = i;
  pg.value = m.page || 1;
  mark.value = anchor.value = m;
  tab.value = "reader";
  if (!m.rects.length && !m.snippet) show("已定位到原页，未找到唯一的原文匹配");
}

const marks = computed(() =>
  room.value.events
    .filter(
      (e) =>
        e.kind === "note" && e.meta.file === room.value.files[paper.value]?.id,
    )
    .map((e) => ({ ...e.meta, id: e.seq, label: e.body, manual: true }))
    .concat(
      anchor.value?.file === room.value.files[paper.value]?.id && anchor.value
        ? [anchor.value]
        : [],
    ),
);
function fromPaper(m) {
  quote("第 " + m.page + " 页 · " + (m.quote || m.label));
}
async function annotate(v) {
  const text = prompt("第 " + v.page + " 页 · 批注内容");
  if (!text?.trim()) return;
  await api("rooms/" + room.value.id, {
    op: "note",
    text,
    cmd: crypto.randomUUID(),
    file: room.value.files[paper.value].id,
    ...v,
  });
  await sync();
  mark.value = marks.value.find(
    (m) => m.manual && m.id === room.value.events.at(-1)?.seq,
  );
}
async function reassign(request) {
  const current = room.value;
  await api("rooms/" + current.id, {
    ...request, op:"supplement", version:current.version, cmd:crypto.randomUUID(),
  });
  if (current.id === room.value?.id) await sync();
  await refresh();
}
async function command(op, t, id = room.value.id) {
  if (
    ["delete", "stop"].includes(op) &&
    !confirm(
      op === "stop"
        ? "停止后不再分发，正在请求中的费用仍可能产生。"
        : "删除此会话？",
    )
  )
    return;
  await api("rooms/" + id, {
    op,
    text: t, partial: op==="retry" && !!t?.partial,
    cmd: crypto.randomUUID(),
    target: target.value,
    version: version.value || room.value?.version,
  });
  if (["say", "supplement"].includes(op)) {
    draft.value = "";
    mode.value = "say";
    bottom();
  }
  if (op === "delete") {
    clearPapers();
    go("sessions");
  }
  if (room.value) await sync();
  await refresh();
}
const owned = (x) => !x.shared && !x.data.grant;
const canShare = (x) =>
  owned(x) && !personal.value && (x.kind !== "model" || me.value.level < 2);
const modelGroups = computed(() => desk.value?.workspaces?.filter(g => g.level < 2) || []);
function shareModel(x) {
  if (canShare(x) && desk.value.domain) {
    share.value = { id: x.id, audience: "domain", target: desk.value.domain };
  } else {
    selectShareSpace.value = true;
  }
}
const canSetDefault = (x) => ["model", "team"].includes(x.kind) && !x.invalid;
const endpointChanged = computed(() => {
  const e = edit.value;
  if (e?.kind !== "model" || !e.id) return false;
  const original = item(e.id)?.data;
  return original?.url !== e.data.url || original?.protocol !== e.data.protocol;
});
const keyRequired = computed(() => !edit.value?.saved || endpointChanged.value);
function change(kind, a) {
  if (a && !owned(a)) return;
  edit.value = a
    ? JSON.parse(JSON.stringify(a))
    : {
        kind,
        name: "",
        data: {
          model: {
            url: "",
            protocol: "responses",
            model: "",
            context: null,
            limit: null,
            auto: true,
            vision: false,
          },
          expert: { role: "", skills: [] },
          team: { host: "", experts: [], rounds: 3, parallel: 5 },
          skill: { prompt: "" },
        }[kind],
      };
}
async function save() {
  const e = edit.value;
  if (e.kind === "model" && keyRequired.value && !e.key)
    throw Error("请填写 API Key");
  const r = await api("assets", e);
  if (e.kind === "model") delete modelTests.value[r.id];
  await refresh();
  if (
    e.kind === "model" &&
    page.value === "model" &&
    !assets.value.some((x) => x.id === r.id)
  ) {
    search.value = "";
    sourceFilter.value = "";
  }
  if (edit.value === e) edit.value = null;
  if (e.kind === "team" && !team.value) team.value = r.id;
  show("已保存" + names[e.kind]);
}
async function del(a) {
  if (!owned(a)) return;
  const prompt =
    a.kind === "model"
      ? "删除模型连接「" + a.name + "」？相关分享将失效，已生成的报告会保留。"
      : "删除「" + a.name + "」？已生成的报告会保留。";
  if (!confirm(prompt)) return;
  await api("assets/" + a.id, null, "DELETE");
  if (a.kind === "model") delete modelTests.value[a.id];
  await refresh();
  show("已删除「" + a.name + "」");
}
const importing = ref("");
function importFile(input) {
  const file = input.files[0];
  input.value = "";
  if (file) act(() => upload(file));
}
async function upload(file) {
  const chunk = 8000000;
  const id = crypto.randomUUID().replaceAll("-", "");
  if (!file.size) throw Error("请选择非空 ZIP 文件");
  try {
    let ids;
    for (let offset = 0; offset < file.size; offset += chunk) {
      const end = Math.min(offset + chunk, file.size);
      const last = end === file.size;
      const endpoint =
        file.size <= chunk
          ? "import"
          : "import/chunks/" +
            id +
            "?offset=" +
            offset +
            "&last=" +
            Number(last);
      const form = new FormData();
      form.append("file", file.slice(offset, end), file.name);
      importing.value =
        "正在导入 " +
        file.name +
        (file.size > chunk
          ? " · 已传输 " + Math.floor((100 * offset) / file.size) + "%"
          : "");
      const result = await api(endpoint, form);
      if (last) ids = result;
      else if (result.offset !== end) throw Error("传输中断，请重新导入");
    }
    importing.value = "正在刷新 Skill 库…";
    await refresh();
    if (page.value === "skill") {
      search.value = "";
      sourceFilter.value = "";
    }
    show("已导入 " + ids.length + " 个 Skill");
  } finally {
    importing.value = "";
  }
}
function adapted(x) {
  return Boolean(x.data?.package?.envelope);
}
function archived(x) {
  return !!x.data.package && !x.data.package.legacy;
}
async function ping({ id, rev, invalid }) {
  if (invalid || modelTests.value[id]?.pending) return;
  modelTests.value[id] = { rev, pending: true };
  // Removing this entry on save/delete detaches any response still in flight.
  const test = modelTests.value[id];
  try {
    const x = await api("test/" + id, {});
    if (x?.elapsed == null) throw Error("未收到有效的测试结果");
    test.message = [
      "调用成功",
      x.actual,
      (x.tokens ?? "未知") + " tokens",
      x.elapsed + " ms",
    ]
      .filter(Boolean)
      .join(" · ");
  } catch (e) {
    test.failed = true;
    test.message =
      "连接测试失败 · " +
      (e instanceof TypeError
        ? "无法连接服务器，请检查网络后重试"
        : e.message);
  } finally {
    test.pending = false;
  }
}
function describe(x) {
  let d = x.data;
  return x.kind === "expert"
    ? d.role
    : x.kind === "skill"
      ? (d.prompt || "").slice(0, 130)
      : x.kind === "team"
        ? (item(d.host)?.name === "主持人"
            ? "主持人"
            : (item(d.host)?.name || "未指定") + " 主持") +
          "　·　" +
          d.experts.length +
          " 位专家　·　最多 " +
          d.rounds +
          " 轮"
        : d.model + " · " + d.protocol + (d.vision ? " · 支持图片" : "");
}
function quote(s) {
  tab.value = "room";
  draft.value = "请根据以下内容解释依据：\n" + s;
  bottom();
}
function download() {
  let a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([report.value.body], { type: "text/markdown" }),
  );
  a.download = "报告-V" + report.value.version + ".md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function printPDF() {
  window.print();
}
function rename(id) {
  let s = prompt("会话名称");
  if (s) act(() => command("rename", s, id));
}
const source = (x) =>
  x.data.grant || (x.kind === "model" && x.shared)
    ? "上级共享"
    : { 本域: "本组", 跨域: "跨组" }[x.source] || x.source || "个人";
const outgoing = computed(() =>
  (desk.value?.grants || [])
    .filter((g) => g.kind)
    .map((g) => {
      const group = desk.value.domains.find((d) => d.id === g.target);
      const targetName =
        g.audience === "user" ? display(g.target) : group?.name;
      return {
        ...g,
        scope:
          g.audience === "all"
            ? "organization"
            : g.audience === "user"
              ? "direct"
              : g.target === desk.value.domain
                ? "group"
                : "external",
        publisher: g.publisher || "我",
        targetName: targetName && targetName !== "—" ? targetName : "",
      };
    }),
);
async function revoke(g) {
  const title = g.title || item(g.asset)?.name || "此资源";
  const label = g.targetName ? "向“" + g.targetName + "”" : "";
  if (
    confirm(
      "撤销" + label + "分享的“" + title + "”？接收者将无法继续使用此分享。",
    )
  ) {
    await api("grants/" + g.id, null, "DELETE");
    await refresh();
  }
}
async function useDefault(x) {
  await api("settings", {
    ...me.value.prefs,
    model: preferredModel.value,
    display: me.value.display,
    [x.kind]: x.id,
  });
  if (x.kind === "team") team.value = x.id;
  await refresh();
  show("已设为默认");
}
</script>
<template>
  <div v-if="toast" id="toast" role="status">{{ toast }}</div>
  <InviteLanding v-if="landing && authReady" :key="landing" :api="api" :desk="desk" :token="landing"
   @auth="authInvite" @cancel="cancelInvitation" @switch="switchInviteAccount" @enter="enterGroup"/>
  <template v-else-if="!desk"
    ><AccountEntry
      v-if="authReady"
      :api="api"
      :complete="signedIn"
      :invite="pending" @clear-invite="forgetInvite" @joined="enterGroup"
      :external="identity.enabled"
  /></template>
  <template v-else>
    <RoomSharing
      v-if="roomSharing"
      :key="roomSharing.id"
      :room="roomSharing"
      :api="api"
      :grouped="roomSharing.grouped"
      @close="roomSharing = null"
      @changed="refresh().catch((e) => show(e.message))"
    />
    <aside id="navigation" :class="{ open: navOpen }">
      <div class="brand">
        <i><Feather /></i>Factuality<small>5.3</small>
      </div>
      <select
        class="workspace"
        aria-label="切换工作空间"
        :value="workspace"
        @change="changeSpace($event.target.value)"
      >
        <option v-if="me.lvl === 0" value="organization">组织总览</option>
        <option v-for="g in desk.workspaces" :value="g.id">{{ g.name }}</option>
        <option value="personal">个人空间</option>
      </select>
      <button class="primary" @click="go('new')"><Plus /> 新建会话</button>
      <button
        v-for="[id, n, icon] of nav"
        :key="id"
        class="nav"
        :class="{ sel: page === id || (id === 'team' && inPlaza) }"
        @click="go(id)"
      >
        <component :is="icon" />{{ n
        }}<span v-if="id === 'messages' && inbox.unread" class="msg-count">{{
          inbox.unread > 99 ? "99+" : inbox.unread
        }}</span>
      </button>
      <div class="sep" />
      <div class="sub">最近会话</div>
      <button
        class="nav session"
        v-for="s in list.slice(0, 5)"
        :class="{ sel: s.id === room?.id }"
        @click="act(() => open(s.id))"
      >
        <span class="truncate">{{ s.title }}</span>
        <span
          v-if="s.owner !== me.id"
          class="readonly-symbol"
          :title="'只读 · ' + (s.owner_display || display(s.owner))"
          :aria-label="'只读 · ' + (s.owner_display || display(s.owner))"
          role="img"
          ><LockKeyhole
        /></span>
      </button>
      <div class="push" />
      <button class="nav" :class="{ sel: page in cfg }" @click="go('settings')">
        <Settings />设置
      </button>
      <div class="me">
        <span class="av">{{ me.display[0] }}</span>
        <div>
          {{ me.display }}<br /><small>{{
            personal ? "个人空间" : roles[me.level]
          }}</small>
        </div>
        <div class="push" />
        <button class="text" title="退出" @click="act(logout)">
          <LogOut />
        </button>
      </div>
    </aside>
    <PaneDivider
      pane="navigation"
      label="导航栏"
      :min="180"
      :max="380"
      :other-min="634"
      :initial="228"
      :ratio="0.21"
    />
    <main @click="navOpen = false">
      <header>
        <button
          class="phone"
          aria-label="打开导航"
          @click.stop="navOpen = true"
        >
          <Menu /></button
        ><strong class="truncate">{{ room?.title || label }}</strong>
        <span
          v-if="room"
          class="tag"
          :class="{
            amber: room.status === 'paused' || awaitingPartial,
            red: room.status === 'failed' && !awaitingPartial,
          }"
          >{{ awaitingPartial?"待确认":states[room.status] }}</span
        >
        <div class="push" />
        <small v-if="room" class="truncate">{{
          own
            ? room.team
            : "只读 · " + (room.owner_display || display(room.owner))
        }}</small>
        <button
          v-if="room && own"
          class="share-room"
          aria-label="分享会话"
          @click="roomSharing = room"
        >
          <Share2 />分享
        </button>
        <select
          v-if="page === 'sessions'"
          class="compact"
          aria-label="会话范围"
          v-model="roomFilter"
        >
          <option value="all">全部会话</option>
          <option value="mine">我发起的</option>
          <option value="received">分享给我</option>
          <option value="sent">我分享的</option>
        </select>
      </header>
      <template v-if="room">
        <div class="tabs">
          <button
            v-for="(n, k) in tabs"
            :class="{ current: tab === k }"
            @click="k === 'report' ? showFinal() : tab = k"
          >
            {{ n }}
          </button>
        </div>
        <div class="mainroom" v-show="tab === 'room'">
          <div class="chat">
            <div v-if="active && !independent" class="meeting-pulse" role="status" :class="{paused: room.status==='paused'}">
              <i aria-hidden="true"></i>
              <span :title="activity.join('　')">{{ activity.join("　 /　") || "等待下一步调度…" }}</span>
            </div>
            <div class="feed" ref="feed">
              <div class="msg" :id="'speech-'+e.seq" v-for="e of msgs" :key="e.seq">
                <span
                  class="av"
                  :class="{
                    host: e.actor === room.actors[0].name,
                    green: e.kind === 'review',
                  }"
                  >{{ e.actor[0] }}</span
                >
                <div>
                  <strong :class="{speaker: room.actors.some(a => a.name===e.actor) && !['goal','question'].includes(e.kind)}">{{ e.actor }}</strong><small
                    >{{ captions[e.kind] }} · {{ dt(e.ts) }}</small
                  >
                  <small v-if="e.kind==='speech'">{{e.meta.reply_to?'答复':e.meta.intent==='question'?(pendingSpeech.has(e.seq)?'待答复':'已答复'):'说明'}}</small>
                  <small v-if="e.kind === 'speech' && e.meta.target_name"> → <span class="speaker">@{{ e.meta.target_name }}</span></small>
                  <button v-if="e.kind === 'speech' && e.meta.reply_to" class="text" @click="seeSpeech(e.meta.reply_to)">查看原发言</button>
                  <small v-if="e.kind === 'question' && e.meta.model"
                    >{{ e.meta.model }} ·
                    {{
                      [...e.meta.skills, ...e.meta.attachments].join(" · ")
                    }}</small
                  >
                  <div v-if="e.kind==='seat.waiting'" class="hint">等待独审席位</div>
                  <ExpertCard
                    v-if="
                      e.kind === 'expert.started' &&
                      room.cards?.[e.meta.agent]
                    "
                    :trace="seats.get(e.actor)"
                    :dt="dt"
                    @trace="showTrace(e.actor)"
                    :card="room.cards[e.meta.agent]"
                    :room="room.id"
                    :agent="e.meta.agent"
                    :api="api"
                    :name="e.actor"
                    :own="own"
                    :state="room.status"
                    @notify="show"
                    @locate="locate"
                    @ask="
                      (s) => {
                        target =
                          room.batches?.find((a) => a.id === e.meta.agent)
                            ?.actor || e.meta.agent;
                        quote(s);
                      }
                    "
                  />
                  <div
                    v-else
                    class="markdown"
                    :class="{
                      evidence: ['dispatch', 'insertion', 'reply'].includes(
                        e.kind,
                      ),
                      danger: e.kind === 'error',
                    }"
                    v-html="fmt(e.body)"
                  />
                  <ReviewRequest v-if="e.kind==='chair.pending'" :entry="e" :room="room"
                    :own="own" :busy="busy" @dispatch="request => act(() => reassign(request))" />
                  <button
                    v-if="e.kind === 'report'"
                    class="text"
                    @click="
                      version = e.meta.version;
                      nativeId = 'summary';
                      tab = 'report';
                    "
                  >
                    <FileText />查看报告 V{{ e.meta.version }}<ChevronRight />
                  </button>
                  <div
                    v-if="['review', 'insertion', 'cross'].includes(e.kind)"
                    class="row"
                  >
                    <button
                      v-if="room.files.length"
                      class="text"
                      @click="tab = 'reader'"
                    >
                      打开原文</button
                    ><button
                      v-if="own"
                      class="text"
                      @click="
                        target = e.meta.actor_id || e.meta.agent || '';
                        quote(e.body);
                      "
                    >
                      引用追问
                    </button>
                  </div>
                </div>
              </div>
              <button
                v-if="own && room.status === 'failed' && !awaitingPartial"
                @click="act(() => command('retry'))"
              >
                从已完成步骤恢复
              </button>
              <button v-if="own && awaitingPartial" @click="act(() => command('retry',{partial:true}))">按部分交付继续</button>
            </div>
            <Composer
              v-if="own && !['stopped', 'failed'].includes(room.status)"
              :key="room.id"
              v-model:text="draft"
              v-model:target="target"
              :room="room"
              :items="desk.items"
              :tab="tab"
              :busy="busy"
              @send="send"
              @control="(op) => act(() => command(op))"
              @notify="show"
            />
            <NewQuestion
              v-else
              :key="'new-' + room.id"
              :read-only="!own"
              :report="report?.body"
              @continue="continueQuestion"
            />
          </div>
          <PaneDivider
            pane="participants"
            label="会议进度与参会成员"
            right
            :min="196"
            :max="480"
            :other-min="400"
            :initial="270"
            :ratio="0.3"
          />
          <button
            class="phone member-toggle"
            aria-controls="participants"
            :aria-expanded="membersOpen"
            @click="membersOpen = !membersOpen"
          >
            <Users />进度与成员（{{ room.actors.length }}）
            <ChevronRight />
          </button>
          <div
            id="participants"
            class="rail"
            :class="{ expanded: membersOpen }"
          >
            <Live
              :key="room.id"
              ref="live"
              :room="room"
              :workspace="workspace"
              :active="active"
              @update="onDelta"
              @verify="verifyStream"
              @report="(v) => show('综合报告 V' + v + ' 已生成')"
            />
            <button
              v-if="room.status === 'complete' && room.version"
              class="text"
              @click="showFinal"
            >
              <FileText />综合报告 V{{ room.version }}
            </button>
            <template v-else>
              <h2>会议进度</h2>
              <div v-if="runningNative.length" aria-live="polite">
                <div class="phase" v-for="run of runningNative" :key="run.id">
                  <b>{{
                    room.status === "paused" ? "已暂停" : run.actor + " · " + run.stage
                  }}</b>
                  <small
                    >{{ run.skill }} ·
                    {{ run.progress?.length || 0 }} 条执行记录</small
                  >
                </div>
              </div>
              <template v-else>
                <div class="section">
                  {{
                    room.version
                      ? "报告 V" + room.version
                      : reviews.size === room.actors.length - 1
                        ? "交叉核查与汇总"
                        : room.events.some((e) => e.kind === "dispatch")
                          ? "第一轮　独立审查"
                          : "主持人规划"
                  }}
                </div>
                <div class="progress">
                  <i
                    :style="{
                      width:
                        (submitted / (room.actors.length - 1)) * 100 + '%',
                    }"
                  />
                </div>
              </template>
              <small
                >{{ room.events.some(e=>e.kind==="discussion.open") || room.version ? "已公开" : "已收初稿" }} {{ submitted }} /
                {{ room.actors.length - 1 }} 份专家意见</small
              >
            </template>
            <div class="sep" />
            <h3>参会成员</h3>
            <div v-for="(a, i) of room.actors" class="row">
              <span class="av" :class="{ host: !i }">{{ a.name[0] }}</span>
              <div>
                {{ a.name }}
                <button v-if="own && room.version && room.status === 'complete'" class="text" :aria-label="a.name+' 下轮压缩'" title="下次发言前用模型压缩本席历史，会产生用量" @click="act(() => command('compact', a.id))">下轮压缩</button><br />
                <details v-if="a.skills.length > 3">
                  <summary>{{ a.skills.length }} 个 Skill</summary>
                  <small>{{ a.skills.join(" · ") }}</small>
                </details>
                <small v-else>{{ a.skills.join(" · ") }}</small>
              </div>
              <div class="push" />
              <span
                class="tag"
                :class="{
                  gray: !runningNative.some((x) => x.actor === a.name),
                }"
                >{{ participantLabel(a, i) }}</span
              >
            </div>
            <div class="sep" />
            <section class="skill-history" v-if="skillGroups.length || recentActions.length">
              <h3>执行动态</h3>
              <details v-if="recentActions.length">
                <summary>最近操作</summary>
                <div v-for="e in recentActions" :key="e.seq" class="step-item">
                  <small>{{ dt(e.ts) }} · {{ e.actor }}</small>
                  <div>{{ e.body }}</div>
                </div>
              </details>
              <details v-for="g in skillGroups" :key="g.actor">
                <summary>{{ g.actor }} <small>· {{ g.items.length }} 次执行</small></summary>
                <div class="step-item" v-for="{run,phase} in g.items" :key="run.id">
                  <button class="text" @click="openNative(run)">
                    {{ phase }}<ChevronRight />
                  </button>
                  <small>{{ run.skill }}</small>
                  <div>{{ run.stage }}</div>
                  <details v-if="run.progress?.length">
                    <summary>{{ run.progress.length }} 条记录</summary>
                    <div class="step-events">
                      <p v-for="(event,i) in [...run.progress].reverse()" :key="i">
                        <small>{{ dt(event.ts) }} · {{ ({started:"开始",done:"完成",failed:"失败",partial:"部分完成"})[event.status] || event.status }}</small><br/>
                        {{ event.stage }}
                      </p>
                    </div>
                  </details>
                </div>
              </details>
            </section>
            <button class="text" @click="tab = 'logs'">
              查看执行记录 <ChevronRight />
            </button>
            <p v-if="room.calls.length">
              {{ room.calls.length }} 次请求 ·
              {{
                room.calls
                  .reduce((s, c) => s + (c.tokens || 0), 0)
                  .toLocaleString()
              }}
              已知 tokens
            </p>
          </div>
        </div>
        <div v-if="tab === 'logs'" class="page">
          <h2>执行记录</h2>
          <nav class="trace-nav" aria-label="按成员查看执行记录">
            <button v-for="name in traceNames" :key="name" :aria-pressed="name===selectedName" @click="showTrace(name)">
              {{name}}<small>{{seats.get(name)?.calls.length ?? room.calls.filter(c=>c.actor===name).length}}</small>
            </button>
          </nav>
          <SeatHistory :trace="traceView" :dt="dt" :key="selectedName" />
          <NativeRun
            v-for="run in nativeRuns.filter(x=>x.actor===selectedName)"
            :key="run.id"
            :run="run"
            @open="openNative"
          />

          <ModelCalls :key="selectedName" :calls="traceView.calls" :dt="dt" :step-label="stepLabel" />
          <p v-for="e in room.events.filter((e) => e.kind === 'skill.script' && e.actor===selectedName)">
            {{ e.body }} · {{ e.meta.status === 0 ? "已执行" : "失败" }}
          </p>
        </div>
        <div
          v-if="tab === 'report' || (tab === 'reader' && nativeContext)"
          v-show="tab === 'report'"
          ref="reportPane"
          class="page"
        >
          <article class="wide" v-if="report || currentRuns.length">
            <div class="row wrap tools">
              <select
                v-if="report"
                class="compact"
                aria-label="报告版本"
                v-model="version"
                @change="nativeId = ''"
              >
                <option :value="0">最新版本</option>
                <option v-for="v of room.reports" :value="v.version">
                  V{{ v.version }}
                </option>
              </select>
              <select
                v-if="currentRuns.length"
                class="compact"
                aria-label="报告来源"
                :value="selectedRun?.id || 'summary'"
                @change="nativeId = $event.target.value"
              >
                <option value="summary" v-if="report">最终报告</option>
                <option
                  v-for="(run, i) in currentRuns"
                  :key="run.id"
                  :value="run.id"
                >
                  {{ currentRuns.length > 1 ? i + 1 + ". " : ""
                  }}{{ run.actor }} · {{ run.skill }}
                </option>
              </select>
              <button
                v-if="currentRuns.length && report"
                class="text"
                @click="nativeId = selectedRun ? 'summary' : currentRuns[0].id"
              >
                {{ selectedRun ? "返回最终报告" : "查看 Skill 报告" }}
              </button>
              <div class="push" />
              <a
                v-if="report && !selectedRun"
                class="fullbundle"
                :href="
                  '/api/rooms/' + room.id + '/bundle?version=' + report.version
                "
                download
                ><Download />下载完整报告</a
              >
              <button v-if="report && !selectedRun" @click="download">
                下载 MD</button
              ><button v-if="report || selectedRun" @click="printPDF">
                导出 PDF</button
              ><button
                v-if="own"
                class="primary"
                @click="
                  tab = 'room';
                  bottom();
                "
              >
                继续追问
              </button>
            </div>
            <div
              class="row wrap field"
              v-if="
                !selectedRun && room.cards && Object.keys(room.cards).length
              "
            >
              <template v-for="a in room.actors.slice(1)" :key="a.id">
                <span
                  class="tag"
                  v-if="
                    room.cards[a.id] &&
                    (room.cards[a.id].planned ||
                      !nativeRuns.some((r) => r.actor === a.name))
                  "
                  >{{ a.name }} ·
                  {{
                    room.cards[a.id].planned
                      ? "已评估 " +
                        room.cards[a.id].assessed +
                        "/" +
                        room.cards[a.id].applicable
                      : "覆盖未统计"
                  }}</span
                >
              </template>
            </div>
            <NativeReport
              v-if="selectedRun"
              :key="room.id + selectedRun.id"
              :room="room.id"
              :run="selectedRun"
              :api="api"
              :fmt="fmt"
              @locate="openEvidence"
            />
            <div
              v-else-if="report"
              class="box card markdown"
              v-html="fmt(report.body)"
            />
          </article>
          <p v-else>主持人尚未交付报告。</p>
        </div>
        <div class="reader" v-if="tab === 'reader'">
          <div class="sheetbox">
            <Reader
              v-if="room.files[paper]?.name.toLowerCase().endsWith('.pdf')"
              :key="room.files[paper].id"
              :file="{ ...room.files[paper], url: fileUrl(room.files[paper]) }"
              :account="me.id"
              :policy="own ? me.prefs.cache : 'off'"
              @page="(n) => (pg = n)"
              :can-ask="own"
              :marks="marks"
              :selection="mark"
              :live="true"
              @notify="show"
              @quote="fromPaper"
              @ask="fromPaper"
              @add="(v) => act(() => annotate(v))"
              @select="(m) => (mark = m)"
            />
            <img
              v-else-if="room.files[paper]?.image"
              :src="fileUrl(room.files[paper])"
              style="max-width: 100%; object-fit: contain"
            />
            <pre
              v-else-if="
                anchor?.snippet && anchor.file === room.files[paper]?.id
              "
              class="snippet"
              >{{ anchor.snippet }}</pre>
            <p v-else>请从材料页下载原件。</p>
          </div>
          <PaneDivider
            pane="comments"
            label="审查意见"
            right
            :min="248"
            :max="900"
            :other-min="366"
            :initial="680"
            :ratio="0.417"
          />
          <div id="comments" ref="comments" class="pad">
            <section class="native-context" v-if="nativeContext">
              <button class="text native-return" @click="tab = 'report'">
                ← 返回报告
              </button>
              <h3>{{ nativeContext.label }}</h3>
              <p
                v-if="
                  nativeContext.value != null &&
                  nativeContext.value !== nativeContext.label &&
                  !nativeContext.evidence.some(
                    (e) => e.label === nativeContext.value,
                  )
                "
              >
                {{ nativeContext.value }}
              </p>
              <p v-if="nativeContext.derivation">
                {{ nativeContext.derivation }}
              </p>
              <button
                class="native-target"
                v-for="e in nativeContext.evidence"
                :key="e.id"
                :data-evidence-id="e.id"
                :aria-pressed="
                  nativeContext.selected === e.id &&
                  paper === room.files.findIndex((f) => f.id === anchor?.file)
                "
                @click="openEvidence(nativeContext, e)"
              >
                <span>第 {{ e.page }} 页</span>
                <span>{{ e.label || e.quote || e.id }}</span>
              </button>
            </section>
            <div class="bar">
              <h2>审查意见</h2>
              <select
                class="compact"
                v-if="room.files.length > 1"
                v-model="paper"
                @change="mark = null"
              >
                <option v-for="(f, i) in room.files" :value="i">
                  {{ f.name }}
                </option>
              </select>
            </div>
            <div class="evidence" v-for="m in marks.slice().reverse()">
              <b v-if="!m.manual"
                >{{ m.rects.length ? "原文匹配" : "页段定位" }} ·
              </b>
              <button class="text" @click="mark = { ...m }">
                第 {{ m.page }} 页
              </button>
              {{ m.label }}
              <p>{{ m.quote }}</p>
              <button v-if="own" class="text" @click="fromPaper(m)">
                引用追问
              </button>
            </div>
            <div
              v-for="e in room.events.filter((e) =>
                ['review', 'cross', 'insertion'].includes(e.kind),
              )"
              class="card"
            >
              <b>{{ e.actor }}</b>
              <div class="markdown" v-html="fmt(e.body)" />
              <button v-if="own" class="text" @click="quote(e.body)">
                引用追问
              </button>
            </div>
          </div>
        </div>
        <div v-else-if="tab === 'files'" class="page">
          <h2>原始材料</h2>
          <div v-for="(f, i) of room.files" class="bar field">
            <div>
              {{ f.name }}
              <p>
                {{ f.image ? "图片" : f.pages + " 页 / 段" }}
              </p>
            </div>
            <button
              @click="
                paper = i;
                pg = 1;
                tab = 'reader';
              "
            >
              阅读</button
            ><a :href="fileUrl(f)" :download="f.name">下载原件</a>
          </div>
        </div>
      </template>
      <div v-else class="page">
        <template v-if="['home', 'sessions'].includes(page)">
          <div v-if="page === 'sessions'" class="bar sessionsearch">
            <input
              class="compact"
              placeholder="搜索会话、文件或报告"
              v-model="search"
            /><button class="primary" @click="go('new')">
              <Plus />新建会话
            </button>
          </div>
          <div v-if="page === 'home'" class="bar">
            <h2>最近会话</h2>
            <button v-if="list.length" class="text" @click="go('sessions')">
              全部会话<ChevronRight />
            </button>
          </div>
          <div class="list sessions" v-if="list.length">
            <table>
              <thead>
                <tr>
                  <th>会话 / 文件</th>
                  <th>发起人</th>
                  <th>状态</th>
                  <th>报告</th>
                  <th>最近活动</th>
                  <th v-if="page === 'sessions'">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="s of page === 'home' ? list.slice(0, 6) : list">
                  <td>
                    <button
                      class="text"
                      @click="
                        act(() =>
                          open(s.id, page === 'files' ? 'files' : 'room'),
                        )
                      "
                    >
                      {{ s.title.slice(0, 45) }}
                    </button>
                    <button
                      class="text"
                      v-if="s.filenames?.length"
                      @click="act(() => open(s.id, 'files'))"
                    >
                      材料 {{ s.filenames.length }}
                    </button>
                  </td>
                  <td>{{ s.owner_display || display(s.owner) }}</td>
                  <td>
                    <span
                      class="tag"
                      :class="{
                        red: s.status === 'failed' && !s.awaiting_partial,
                        amber: s.awaiting_partial,
                        gray: s.status === 'complete',
                      }"
                      >{{ s.awaiting_partial ? "待确认" : states[s.status] }}</span
                    >
                  </td>
                  <td>
                    <button
                      class="text"
                      v-if="s.version"
                      @click="act(() => open(s.id, 'report'))"
                    >
                      V{{ s.version }}</button
                    ><span v-else>—</span>
                  </td>
                  <td>{{ dt(s.updated) }}</td>
                  <td v-if="page === 'sessions'">
                    <template v-if="page === 'sessions' && me.id === s.owner"
                      ><button
                        class="text"
                        aria-label="分享会话"
                        :title="s.sharing ? '管理分享' : '分享会话'"
                        @click="roomSharing = s"
                      >
                        <Share2 />
                      </button>
                      <button
                        class="text"
                        aria-label="重命名会话"
                        @click="rename(s.id)"
                      >
                        <Pencil /></button
                      ><button
                        class="text danger"
                        aria-label="删除会话"
                        @click="act(() => command('delete', '', s.id))"
                      >
                        <Trash2 /></button></template
                    ><small v-else>分享给我 · 只读</small>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else-if="search" class="empty">未找到匹配的会话</div>
          <div
            v-else-if="page === 'sessions' && roomFilter === 'received'"
            class="empty"
          >
            暂无分享给我的会话
          </div>
          <div
            v-else-if="page === 'sessions' && roomFilter === 'sent'"
            class="empty"
          >
            暂无已分享的会话
          </div>
          <div v-else class="empty">
            <MessagesSquare />
            <h2>暂无会话</h2>
            <p>
              {{
                get("team").length
                  ? "选择团队，上传材料即可开始。"
                  : "配置模型与 Skill，创建主持人和专家，组建首个团队。"
              }}
            </p>
            <button
              class="text"
              @click="go(get('team').length ? 'new' : 'expert')"
            >
              {{ get("team").length ? "发起圆桌" : "配置专家与团队" }}
              <ChevronRight />
            </button>
          </div>
          <Dashboard
            v-if="page === 'home'"
            :key="
              desk.rooms
                .map((x) => x.id)
                .sort()
                .join()
            "
            :domains="me.lvl === 0 && !me.space ? desk.domains : []"
            :api="api"
            @open="(id) => act(() => open(id))"
            @notify="show"
          />
        </template>
        <Inbox
          v-if="page === 'messages'"
          :data="inbox"
          :busy="busy"
          @open="(x) => act(() => visit(x))"
          @read="act(() => loadInbox({ all: true }))"
        />
        <div
          v-if="inPlaza"
          class="tabs subnav plaza-nav"
          aria-label="资源广场导航"
        >
          <button
            v-for="(title, k) in {
              team: '专家与团队',
              plaza: '广场',
              manage: '发布管理',
            }"
            :class="{ current: k === 'team' ? page in groups : page === k }"
            @click="go(k)"
          >
            {{ title
            }}<span class="msg-count" v-if="k === 'manage' && inbox.tasks">{{
              inbox.tasks
            }}</span>
          </button>
        </div>
        <Plaza
          v-if="page === 'plaza' || page === 'manage' || publishing"
          :key="publishing?.id || page"
          :section="page === 'manage' ? 'manage' : 'browse'"
          :workspace="workspace"
          :spaces="desk.workspaces"
          :jump="jump"
          :tasks="inbox.tasks"
          :level="me.lvl"
          @consumed="jump = ''"
          @changed="loadInbox()"
          @republish="republish"
          :api="api"
          :personal="personal"
          :items="desk.items"
          :sync-desk="refresh"
          :outgoing="outgoing"
          @revoke="(g) => act(() => revoke(g))"
          :publish="publishing"
          @dismiss="publishing = null"
          @notify="show"
          @installed="installed"
          @use="useGroup"
          @library="openLibrary"
        />
        <div v-if="page === 'new'" class="wide">
          <div class="opening-form">
            <div class="bar">
              <h2>参会团队</h2>
              <button type="button" class="text" @click="go('team')">
                管理团队
              </button>
            </div>
            <select v-model="team" required aria-label="参会团队">
              <option value="">请选择团队</option>
              <option v-for="a in get('team')" :value="a.id">
                {{ a.name }}
              </option>
            </select>
            <div v-if="item(team)" class="card">
              <div
                class="bar field"
                v-for="(i, j) in [
                  item(team).data.host,
                  ...item(team).data.experts,
                ]"
              >
                <b>{{
                  !j && item(i)?.name === "主持人"
                    ? "主持人"
                    : (j ? "专家" : "主持人") +
                      " · " +
                      (item(i)?.name || "已失效")
                }}</b><span>{{
                  item(i)
                    ?.data.skills.map((k) => item(k)?.name)
                    .join(" · ")
                }}</span>
              </div>
            </div>
            <Composer
              v-model:text="goal"
              v-model:target="target"
              :team="team"
              :workspace="
                personal
                  ? '个人空间'
                  : desk.domains.find((x) => x.id === desk.domain)?.name ||
                    '组织空间'
              "
              :items="desk.items"
              :busy="busy"
              :default-model="defaultModel"
              @send="send"
              @notify="show"
            />
          </div>
        </div>
        <template v-if="page in groups || page in cfg || page === 'model'">
          <div
            :class="page in groups ? 'library-switch' : 'tabs subnav'"
            v-if="page !== 'model'"
          >
            <button
              v-for="(n, k) in page in groups ? groups : cfg"
              :class="{ current: page === k }"
              @click="go(k)"
            >
              {{ n }}
            </button>
          </div>
          <template v-if="page in names"
            ><div class="bar section wrap">
              <div class="row wrap">
                <input
                  class="compact"
                  aria-label="搜索名称"
                  v-model="search"
                  placeholder="搜索名称"
                /><select
                  class="compact"
                  aria-label="筛选来源"
                  v-if="!personal"
                  v-model="sourceFilter"
                >
                  <option value="">全部来源</option>
                  <option>个人</option>
                  <option v-if="page === 'model'">上级共享</option>
                  <template v-else
                    ><option>本组</option>
                    <option>跨组</option>
                    <option>定向分享</option>
                    <option>全组织</option></template
                  >
                </select>
              </div>
              <div class="row">
                <label
                  v-if="page === 'skill'"
                  class="attach"
                  tabindex="0"
                  role="button"
                  @keydown.enter.prevent="
                    $event.currentTarget.querySelector('input').click()
                  "
                  @keydown.space.prevent="
                    $event.currentTarget.querySelector('input').click()
                  "
                  >导入 ZIP<input
                    type="file"
                    accept=".zip"
                    :disabled="busy"
                    @change="importFile($event.target)" /></label
                ><button class="primary" @click="change(page)">
                  <Plus />新建{{ names[page] }}
                </button>
              </div>
            </div>
            <div
              v-if="page === 'skill' && importing"
              class="hint"
              role="status"
            >
              {{ importing }}
            </div>
            <div :class="{ 'library-grid': page in groups }">
              <article
                v-for="x in assets"
                :key="x.id"
                :id="'asset-' + x.id"
                class="assetrow"
                :class="{ 'model-row': page === 'model' }"
              >
                <div v-if="page in groups" class="library-meta">
                  <span :class="page"
                    ><component
                      :is="
                        { team: Users, expert: UserRound, skill: Workflow }[
                          page
                        ]
                      "
                    />{{
                      { team: "团队", expert: "专家", skill: "Skill" }[page]
                    }}</span
                  >
                  <small>{{ x.release_id ? "广场导入" : source(x) }}</small>
                </div>
                <div class="assetbody">
                  <div class="row wrap">
                    <h3>{{ x.name }}</h3>
                    <small
                      v-if="page === 'model' && (x.shared || x.data.grant)"
                      >{{ source(x) }}</small
                    >
                    <span v-if="x.invalid" class="tag amber">已失效</span>
                    <small
                      v-if="x.id === preferredModel || x.id === me.prefs.team"
                      class="default"
                      >默认</small
                    >
                  </div>
                  <p
                    v-if="page === 'skill' && x.data.package && !x.shared"
                    class="native-asset"
                  >
                    <span class="tag">{{
                      adapted(x) ? "适配包" : "Skill 包"
                    }}</span>
                    {{ x.data.package.files }} 个文件
                    <span v-if="x.data.package.executable">含脚本</span>
                  </p>
                  <p
                    v-else-if="describe(x) || x.description"
                    class="desc"
                    :title="describe(x) || x.description"
                  >
                    {{ describe(x) || x.description }}
                  </p>
                  <p
                    v-if="page === 'model' && modelTests[x.id]"
                    role="status"
                    class="model-test"
                    :class="{ danger: modelTests[x.id].failed }"
                  >
                    {{
                      modelTests[x.id].pending
                        ? "正在调用模型…"
                        : modelTests[x.id].message
                    }}
                  </p>
                  <small
                    class="linked-assets"
                    v-if="page === 'team' || page === 'expert'"
                    >{{ page === "team" ? "专家" : "Skill" }} ·
                    {{
                      (x.data.experts || x.data.skills || [])
                        .map((i) => item(i)?.name)
                        .filter(Boolean)
                        .join("、") || "未配置"
                    }}</small
                  >
                  <div
                    class="row"
                    v-for="g in desk.grants.filter((g) => g.asset === x.id)"
                  >
                    <small>{{
                      g.audience === "all"
                        ? "全组织"
                        : g.audience === "user"
                          ? display(g.target)
                          : desk.domains.find((d) => d.id === g.target)?.name
                    }}</small>
                    <button class="text" @click="act(() => revoke(g))">
                      撤销分享
                    </button>
                  </div>
                </div>
                <div
                  class="row controls"
                  v-if="page === 'model' || page === 'team' || !x.shared"
                >
                  <button
                    v-if="page === 'team'"
                    @click="
                      team = x.id;
                      go('new');
                    "
                  >
                    使用团队
                  </button>
                  <button
                    v-else-if="page === 'model' && !x.invalid"
                    :disabled="modelTests[x.id]?.pending"
                    :aria-busy="!!modelTests[x.id]?.pending"
                    @click="ping(x)"
                  >
                    {{ modelTests[x.id]?.pending ? "测试中…" : "测试连接" }}
                  </button>
                  <button
                    v-if="page === 'model' && owned(x) && (modelGroups.length || (canShare(x) && desk.domain))"
                    @click="shareModel(x)"
                  ><Share2 />共享 API</button>
                  <template v-if="page !== 'team' && owned(x)">
                    <button @click="change(page, x)">编辑</button>
                    <button
                      v-if="page === 'model'"
                      class="danger"
                      :disabled="busy"
                      @click="act(() => del(x))"
                    >
                      删除
                    </button>
                  </template>
                  <Actions
                    v-if="
                      canSetDefault(x) ||
                      (page !== 'model' && owned(x))
                    "
                    :name="x.name"
                  >
                    <button
                      v-if="canSetDefault(x)"
                      @click="act(() => useDefault(x))"
                    >
                      设为默认
                    </button>
                    <template v-if="owned(x)">
                      <button
                        v-if="page === 'team'"
                        @click="change(page, x)"
                      >
                        编辑
                      </button>
                      <template v-if="page === 'skill'">
                        <a :href="'/api/zip/' + x.id">下载 ZIP</a>
                        <a
                          v-if="adapted(x)"
                          :href="'/api/zip/' + x.id + '?format=adapter'"
                          >下载适配包</a
                        >
                        <a
                          v-if="!archived(x)"
                          :href="'/api/zip/' + x.id + '?format=4.2'"
                          >导出兼容 4.2</a
                        >
                        <a
                          v-if="!archived(x)"
                          :href="'/api/zip/' + x.id + '?format=4.3'"
                          >导出新版清单</a
                        >
                      </template>
                      <button
                        v-if="page !== 'model' && canShare(x)"
                        @click="
                          share = {
                            id: x.id,
                            audience: 'domain',
                            target: desk.domain || '',
                          }
                        "
                      >
                        分享
                      </button>
                      <button
                        v-if="page !== 'model' && !x.data.package?.extras"
                        @click="publishing = x"
                      >
                        公开发布
                      </button>
                      <button
                        v-if="page !== 'model'"
                        class="danger"
                        @click="act(() => del(x))"
                      >
                        删除
                      </button>
                    </template>
                  </Actions>
                </div>
              </article>
            </div>
            <p v-if="!assets.length" class="empty">
              {{
                get(page).length ? "没有匹配的资源" : "尚未添加" + names[page]
              }}
            </p>
          </template>
          <form
            v-else-if="page === 'settings'"
            class="preferences"
            @submit.prevent="
              act(async () => {
                await api('settings', settings);
                clearPapers();
                await refresh();
                show('已保存');
              })
            "
          >
            <label>默认团队</label
            ><select v-model="settings.team">
              <option value="">自动选取</option>
              <option v-for="a in get('team')" :value="a.id">
                {{ a.name }}
              </option>
            </select>
            <label>默认模型</label
            ><select v-model="settings.model">
              <option value="">每次选择</option>
              <option v-for="m in availableModels" :value="m.id">
                {{ m.name }} · {{ source(m) }}
              </option>
            </select>
            <label>原文缓存</label
            ><select v-model="settings.cache">
              <option value="session">本次登录期间</option>
              <option value="private">私有缓存，每次重验权限</option>
              <option value="off">关闭</option>
            </select>
            <button
              type="button"
              class="text"
              v-if="desk.shares.length"
              @click="go('share')"
            >
              旧版共享记录
            </button>
            <div class="row wrap section">
              <button class="primary">保存设置</button>
            </div>
          </form>
          <Security
            v-else-if="page === 'account'"
            :api="api"
            :me="me"
            :identity="identity"
            @updated="act(refresh)"
            @notify="show"
          />
        </template>
        <div v-if="page === 'share'">
          <h1>共享中心</h1>

          <div v-for="s of desk.shares" class="box card">
            <h3>{{ s.name }} · {{ s.sender }} → {{ display(s.target) }}</h3>
            <p>
              {{ s.state }} · {{ s.cap }} tokens / 连接 · 到期
              {{ dt(s.expiry) }}
            </p>
            <button
              v-for="op of s.state === 'revoked'
                ? []
                : s.owner === me.id
                  ? ['revoked']
                  : s.state === 'offered'
                    ? ['accepted', 'ignored']
                    : []"
              @click="
                act(async () => {
                  await api('share/' + s.id, { op });
                  await refresh();
                })
              "
            >
              {{ { accepted: "采用", revoked: "撤销", ignored: "忽略" }[op] }}
            </button>
          </div>
        </div>
        <Groups v-if="page === 'org'" :me="me" :api="api"
          @switch="g=>changeSpace(g, '#/organization')" @notify="show" @refresh="refresh"
          @invite="openInvitation" />
      </div>
    </main>
    <div class="overlay" v-if="selectShareSpace" @click.self="selectShareSpace = false">
      <div class="box" role="dialog" aria-label="选择共享空间">
        <h2>切换课题组</h2>
        <p>请进入你管理的课题组，再选择要共享的 API。</p>
        <div class="row wrap">
          <button v-for="g in modelGroups" :key="g.id" @click="changeSpace(g.id, '#/models')">{{ g.name }}</button>
        </div>
        <button class="text section" @click="selectShareSpace = false">取消</button>
      </div>
    </div>
    <div class="overlay" v-if="share">
      <form
        class="box"
        @submit.prevent="
          act(async () => {
            await api('grants', share);
            share = null;
            await refresh();
            show('已分享');
          })
        "
      >
        <h2>分享 {{ item(share.id).name }}</h2>
        <label for="share-audience">共享范围</label>
        <select
          id="share-audience"
          v-model="share.audience"
          @change="share.target = ''"
        >
          <option value="domain">本组分享</option>
          <option v-if="me.level < 2" value="user">指定成员</option>
        </select>
        <select
          v-if="share.audience === 'domain'"
          aria-label="选择课题组"
          required
          v-model="share.target"
        >
          <option value="">选择课题组</option>
          <option
            v-for="d in desk.domains.filter((d) => d.id === desk.domain)"
            :value="d.id"
          >
            {{ d.name }}
          </option>
        </select>
        <select
          v-if="share.audience === 'user'"
          aria-label="选择成员"
          required
          v-model="share.target"
        >
          <option value="">选择成员</option>
          <option
            v-for="m in members.filter((m) => m.id !== me.id && m.active)"
            :value="m.id"
          >
            {{ m.display }} · {{ m.name }}
          </option>
        </select>
        <p v-if="item(share.id).kind === 'model'">
          成员可使用此连接，无法查看密钥。调用费用由你承担，可随时撤销共享。
        </p>
        <template v-else>
          <label
            >分享署名
            <input
              v-model="share.publisher"
              maxlength="60"
              placeholder="发布人或团队（可选）"
            />
          </label>
          <label
            >资源简介
            <textarea
              v-model="share.description"
              maxlength="200"
              placeholder="说明用途和适用场景（可选）"
            />
          </label>
          <p>共享当前版本及其依赖，不含模型和会话。</p>
        </template>
        <div class="bar section">
          <button type="button" @click="share = null">取消</button
          ><button class="primary">分享</button>
        </div>
      </form>
    </div>
    <div class="overlay" v-if="edit">
      <form class="box" @submit.prevent="act(save)">
        <h2>{{ edit.id ? "编辑" : "新建" }}{{ names[edit.kind] }}</h2>
        <label for="asset-name">名称</label
        ><input
          id="asset-name"
          required
          v-model="edit.name"
          maxlength="100"
          placeholder="输入名称"
        />
        <template v-if="edit.kind === 'model'">
          <label for="model-protocol">协议</label>
          <select id="model-protocol" v-model="edit.data.protocol">
            <option value="responses">OpenAI Responses</option>
            <option value="chat">OpenAI Chat</option>
            <option value="messages">Anthropic Messages</option>
          </select>
          <label for="model-url">接口地址</label>
          <input
            id="model-url"
            type="url"
            required
            v-model.trim="edit.data.url"
            placeholder="https://example.com/v1"
          />
          <p v-if="/^http:/i.test(edit.data.url)" class="danger" role="status">
            HTTP 会明文传输密钥和内容，建议用 HTTPS
          </p>
          <label for="model-id">模型 ID</label>
          <input id="model-id" v-model.trim="edit.data.model" required />
          <label for="model-key">API Key</label>
          <input
            id="model-key"
            type="password"
            v-model.trim="edit.key"
            :required="keyRequired"
            :placeholder="keyRequired ? '' : '已保存，留空保留原密钥'"
            autocomplete="off"
          />
          <p v-if="endpointChanged" role="status">
            更换接口地址或协议后，请重新填写 API Key。
          </p>
          <label class="check"
            ><input
              type="checkbox"
              v-model="edit.data.vision"
            />支持图片输入</label
          >
          <label class="check"
            ><input
              type="checkbox"
              v-model="edit.data.auto"
            />使用服务端最大上下文</label
          >
          <div
            v-if="!edit.data.auto || edit.data.protocol === 'messages'"
            class="cols"
          >
            <div>
              <label>最大输出 tokens</label
              ><input type="number" v-model="edit.data.limit" />
            </div>
            <div v-if="!edit.data.auto">
              <label>上下文 tokens</label
              ><input type="number" v-model="edit.data.context" />
            </div></div
        ></template>
        <template v-if="edit.kind === 'skill'"
          ><label>SKILL.md{{ archived(edit) ? " · 原包只读" : "" }}</label
          ><textarea
            class="long"
            :required="!archived(edit)"
            :readonly="archived(edit)"
            v-model="edit.data.prompt"
          ></textarea>
        </template>
        <template v-if="edit.kind === 'expert'"
          ><label>角色与职责</label
          ><textarea v-model="edit.data.role" required></textarea
          ><SkillPicker :skills="get('skill')" v-model="edit.data.skills"
        /></template>
        <template v-if="edit.kind === 'team'"
          ><label>主持人</label
          ><select v-model="edit.data.host" required>
            <option v-for="a in get('expert')" :value="a.id">
              {{ a.name }}
            </option></select
          ><label>独立专家</label
          ><label
            class="check"
            v-for="s in get('expert').filter((a) => a.id !== edit.data.host)"
            ><input
              type="checkbox"
              :value="s.id"
              v-model="edit.data.experts"
            />{{ s.name }}</label
          >
          <div class="cols">
            <div>
              <label for="team-rounds">讨论轮次上限</label>
              <input
                id="team-rounds"
                type="number"
                min="1"
                step="1"
                required
                v-model="edit.data.rounds"
              />
            </div>
            <div>
              <label for="team-parallel">专家并发</label>
              <input
                id="team-parallel"
                type="number"
                min="1"
                step="1"
                required
                v-model="edit.data.parallel"
              />
            </div></div
        ></template>
        <div class="bar section">
          <button type="button" @click="edit = null">取消</button
          ><button class="primary" :disabled="busy">保存</button>
        </div>
      </form>
    </div>
  </template>
</template>

<style>
.trace-nav{display:flex;gap:4px 18px;flex-wrap:wrap;border-bottom:1px solid var(--line)}
.trace-nav button{min-width:0;max-width:100%;overflow-wrap:anywhere;white-space:normal;padding:9px 0;border:none;border-radius:0;border-bottom:2px solid transparent;background:none;font-size:14px}
.trace-nav button[aria-pressed=true]{color:var(--ac);border-color:var(--ac);font-weight:600}
.trace-nav small{font-variant-numeric:tabular-nums;margin-left:4px}
.meeting-pulse {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px var(--chat-gutter);
  color: var(--ac);
  background: #f5f8fe;
  border-bottom: 1px solid #e4ecfc;
  font-size: 13px;
}
.meeting-pulse i {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
}
.meeting-pulse span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis }
@media (prefers-reduced-motion: no-preference) {
  .meeting-pulse:not(.paused) i { animation: live-dot 1.6s ease-in-out infinite }
  @keyframes live-dot { 50% { box-shadow: 0 0 0 4px #d7e6ff } }
}
.meeting-pulse.paused { color: var(--sub); background: var(--lite) }
.markdown mark.speaker, .msg .speaker {
  color: #194d9c;
  font-weight: 600;
  background: #edf4ff;
  padding: 1px 4px;
  border-radius: 4px;
}
.rail .skill-history { font-size: 13px; margin-bottom: 12px; overflow-wrap: anywhere }
.skill-history summary { padding: 7px 0; cursor: pointer }
.skill-history summary:hover { color: var(--ac) }
.skill-history > details { border-bottom: 1px solid var(--line) }
.skill-history .step-item { padding: 6px 0 8px 12px; border-left: 2px solid #dce6f7; margin-bottom: 6px }
.skill-history .step-item button { padding: 0; font-size: 13px }
.skill-history .step-item > small { display: block; margin: 3px 0 }
.skill-history .step-item summary { color: var(--sub); font-size: 12px }
.step-events { max-height: 240px; overflow: auto }
</style>
