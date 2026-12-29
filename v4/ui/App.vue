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
import Groups from "./Groups.vue";
import Security from "./Security.vue";
import Actions from "./Actions.vue";
import Plaza from "./Plaza.vue";
import Composer from "./Composer.vue";
import Dashboard from "./Dashboard.vue";
import { clearPapers } from "./pdfCache.js";
import ExpertCard from "./ExpertCard.vue";
import MarkdownIt from "markdown-it";
const Reader = defineAsyncComponent(() => import("./Reader.vue"));
const Live = defineAsyncComponent(() => import("./Live.vue"));
const md = new MarkdownIt({ html: false, breaks: true }).disable([
  "image",
  "link",
  "autolink",
]);
const fmt = (s) => md.render(s || "");
const desk = ref(),
  page = ref("home"),
  room = ref(),
  tab = ref("room"),
  navOpen = ref(false),
  busy = ref(false),
  toast = ref(""),
  login = ref({
    name: "",
    password: "",
    display: "",
    token: /^#[\w-]{32}$/.test(location.hash) ? location.hash.slice(1) : "",
  }),
  register = ref(!!login.value.token),
  who = ref(""),
  search = ref(""),
  edit = ref(),
  share = ref(),
  test = ref(""),
  settings = ref({}),
  target = ref(""),
  draft = ref(""),
  mode = ref("say"),
  version = ref(0),
  goal = ref(""),
  files = ref([]),
  team = ref(""),
  invite = ref(""),
  feed = ref(),
  paper = ref(0),
  pg = ref(1),
  logs = ref([]),
  authReady = ref(false);
const factorRequired = ref(false),
  security = ref(),
  verifyCode = ref(""),
  identity = ref({}),
  verifyPassword = ref("");
async function externalLogin(link = false, signup = false) {
  const result = await api(
    "identity/" + (link ? "link" : signup ? "register" : "login"),
    link ? { password: verifyPassword.value, code: verifyCode.value } : {},
  );
  verifyPassword.value = "";
  location.assign(result.url);
}
function identityStatus() {
  api("identity")
    .then((x) => (identity.value = x))
    .catch(() => (identity.value = {}));
}
const workspace = ref(sessionStorage.getItem("workspace") || "organization"),
  personal = computed(() => workspace.value === "personal");
const publishing = ref(),
  plaza = ref(),
  guest = ref(location.hash === "#/plaza");
const nav = [
  ["home", "工作看板", PanelsTopLeft],
  ["sessions", "我的会话", MessagesSquare],
  ["team", "专家与团队", Users],
  ["model", "模型连接", Cpu],
  ["plaza", "资源广场", Library],
  ["org", "组织与成员", Network],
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
  revision: "修订报告",
  amend: "合并补充",
};
const captions = {
  note: "原文批注",
  goal: "审查目标",
  dispatch: "主持人分派",
  "expert.started": "独立审查",
  review: "独立审查",
  route: "主持人转交",
  cross: "交叉核查",
  question: "我的问题",
  accepted: "接收插话",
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
      (!who.value || x.owner === who.value) &&
      [
        x.title,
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
const msgs = computed(() =>
  room.value.events.filter((e, i, all) => {
    if (!captions[e.kind]) return false;
    if (e.kind === "review" && room.value.cards?.[e.meta.agent]) return false;
    return (
      e.kind !== "expert.started" ||
      all.findIndex(
        (t) => t.kind === e.kind && t.meta.agent === e.meta.agent,
      ) === i
    );
  }),
);
const revision = (r) =>
  Object.values(r.cards || {}).reduce((n, x) => n + x.rev, 0);

const report = computed(
  () =>
    room.value?.reports.find((a) => a.version === version.value) ||
    room.value?.reports[0],
);
const label = computed(() =>
  page.value === "new"
    ? "新建会话"
    : page.value in cfg
      ? "设置"
      : page.value in groups
        ? "专家与团队"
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
      if (path.startsWith("rooms/") && room.value?.id === path.split("/")[1]) {
        room.value = null;
        go("home");
      }
    }
    if (res.status === 401) {
      guest.value = false;
      clearPapers();
      desk.value = null;
      room.value = null;
      initialized = false;
    }
    throw Error(
      typeof x.detail === "string" ? x.detail : "请求失败 " + res.status,
    );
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
async function refresh() {
  desk.value = await api("desk");
  const m = me.value;
  if (!initialized) {
    workspace.value = m.space || "organization";
    who.value = m.level < 2 ? "" : m.id;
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
  team: "library/teams",
  expert: "library/experts",
  skill: "library/skills",
  model: "models",
  org: "organization",
  plaza: "plaza",
  settings: "settings",
  account: "settings/account",
  share: "settings/legacy",
};
const sourceFilter = ref("");
const defaultModel = computed(
  () =>
    me.value.prefs?.model ||
    (get("model").length === 1 ? get("model")[0].id : ""),
);
function route(save = false) {
  if (!desk.value || restoring) return;
  let path = paths[page.value];
  if (room.value) {
    path =
      "sessions/" +
      room.value.id +
      "/" +
      (tab.value === "room" ? "chat" : tab.value);
    if (tab.value === "reader" && room.value.files[paper.value])
      path += "/" + room.value.files[paper.value].id + "?page=" + pg.value;
    if (tab.value === "report" && report.value)
      path += "/" + report.value.version;
  }
  if (path && location.hash !== "#/" + path)
    history[save ? "replaceState" : "pushState"](null, "", "#/" + path);
}
async function restore() {
  if (!desk.value) return;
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
      version.value = tab.value === "report" ? Number(v) || 0 : 0;
      paper.value = Math.max(
        0,
        room.value.files.findIndex((f) => f.id === v),
      );
      const requested = Number(new URLSearchParams(query).get("page"));
      pg.value = requested || 1;
      mark.value = requested ? { page: pg.value } : null;
    } else go(Object.keys(paths).find((k) => paths[k] === path) || "home");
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
watch([tab, version, paper], () => route());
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
    }
  })
  .catch(() => {})
  .finally(() => (authReady.value = true));
async function sign() {
  if (register.value) {
    await api("register", login.value);
    history.replaceState(null, "", location.pathname);
    register.value = false;
  }
  const auth = await api("login", login.value);
  if (auth.factor) {
    factorRequired.value = true;
    return;
  }
  login.value.code = "";
  factorRequired.value = false;
  login.value.password = "";
  identityStatus();
  await refresh();
  await restore();
  const pending = sessionStorage.getItem("pending-release");
  await nextTick();
  if (pending && plaza.value) {
    sessionStorage.removeItem("pending-release");
    plaza.value.resume(pending);
  }
}
async function logout() {
  clearPapers();
  await api("logout", {});
  sessionStorage.removeItem("workspace");
  location.replace("/");
}
function openPlaza() {
  history.replaceState(null, "", "#/plaza");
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
    sourceFilter.value = "本组";
  }
}
async function installed(k, id) {
  await refresh();
  go(k);
  search.value = item(id)?.name || "";
  show("已添加到我的库");
}
function go(p) {
  if (personal.value && p === "share") p = "home";
  publishing.value = null;
  verifyPassword.value = "";
  page.value = p;
  sourceFilter.value = "";
  navOpen.value = false;
  edit.value = null;
  share.value = null;
  search.value = "";
  test.value = "";
  if (p !== "meeting") room.value = null;
  if (p in cfg)
    settings.value = {
      display: me.value.display,
      team: me.value.prefs.team || "",
      model: me.value.prefs.model || "",
      cache: me.value.prefs.cache || "session",
    };
  if (p === "new") {
    goal.value = "";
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
  room.value = a;
  tab.value = t;
  paper.value = 0;
  pg.value = 1;
  mark.value = null;
  anchor.value = null;
  draft.value = "";
  target.value = "";
  version.value = 0;
  mode.value = "say";
  bottom();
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
setInterval(() => {
  if (!busy.value && active.value) sync().catch(() => {});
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
watch(tab, (v) => {
  if (v === "room") bottom();
});
const send = (x, attachments, reset) =>
  act(async () => {
    if (page.value === "new") {
      if (!team.value) return show("请选择团队");
      await start(x, attachments);
    } else {
      const id = room.value.id,
        form = new FormData();
      form.append(
        "payload",
        JSON.stringify({
          ...x,
          cmd: crypto.randomUUID(),
          version: version.value || room.value.version,
        }),
      );
      for (const f of attachments) form.append("files", f);
      await api("rooms/" + id + "/message", form);
      await sync();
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
function locate(m) {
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
  mark.value = marks.value.at(-1);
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
    text: t,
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
function change(kind, a) {
  test.value = "";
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
          team: { host: "", experts: [], rounds: 2, parallel: 2 },
          skill: { prompt: "" },
        }[kind],
      };
}
async function save() {
  const e = edit.value;
  const r = await api("assets", e);
  await refresh();
  edit.value = null;
  if (e.kind === "team" && !team.value) team.value = r.id;
  show("已保存" + names[e.kind]);
}
async function del(a) {
  if (!confirm("删除「" + a.name + "」？已生成的报告会保留。")) return;
  await api("assets/" + a.id, null, "DELETE");
  await refresh();
  show("已删除「" + a.name + "」");
}
async function upload(f) {
  const form = new FormData();
  form.append("file", f);
  const ids = await api("import", form);
  await refresh();
  show("已导入 " + ids.length + " 个 Skill");
}
async function ping(i) {
  test.value = "正在真实调用…";
  try {
    let x = await api("test/" + i, {});
    test.value =
      "调用成功 · " +
      x.actual +
      " · " +
      (x.tokens || "未知") +
      " tokens · " +
      x.elapsed +
      " ms";
  } catch (e) {
    test.value = e.message;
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
  x.data.grant
    ? "上级共享"
    : { 本域: "本组", 跨域: "跨组" }[x.source] || x.source || "个人";
const domainName = (m) =>
  desk.value.domains.find((d) => d.id === m.domain)?.name || "";
async function renameDomain(m) {
  const name = prompt("课题组名称", domainName(m))?.trim();
  if (name) {
    await api("domain/" + m.domain, { name });
    await refresh();
  }
}
async function revoke(g) {
  if (confirm("撤销后，接收者不能再使用此分享。")) {
    await api("grants/" + g.id, null, "DELETE");
    await refresh();
  }
}
async function useDefault(x) {
  await api("settings", {
    ...me.value.prefs,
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
  <main v-if="!desk && guest && authReady" class="guest">
    <header>
      <strong>Factuality</strong>资源广场
      <div class="push" />
      <button @click="guest = false">登录</button>
    </header>
    <div class="page">
      <Plaza
        :api="api"
        guest
        @login="
          (id) => {
            sessionStorage.setItem('pending-release', id);
            guest = false;
          }
        "
        @notify="show"
      />
    </div>
  </main>
  <div v-else-if="!desk" class="loginbg">
    <form v-if="authReady" class="login box" @submit.prevent="act(sign)">
      <div class="brand">
        <i><Feather /></i>Factuality
      </div>
      <h1>{{ register ? "邀请注册" : "登录" }}</h1>
      <template v-if="register"
        ><label>邀请码</label><input v-model="login.token" required /><label
          >真实姓名</label
        ><input v-model="login.display" required
      /></template>
      <label>账号</label
      ><input
        aria-label="账号"
        v-model="login.name"
        required
        autocomplete="username"
      /><label>密码</label
      ><input
        type="password"
        aria-label="密码"
        v-model="login.password"
        required
        :autocomplete="register ? 'new-password' : 'current-password'"
      />
      <label v-if="factorRequired"
        >动态码或恢复码<input
          required
          v-model.trim="login.code"
          autocomplete="one-time-code"
      /></label>
      <button class="primary" :disabled="busy">
        {{ register ? "加入组织" : "登录" }}
      </button>

      <button
        v-if="identity.enabled && !register"
        type="button"
        class="org-login"
        :disabled="busy"
        @click="act(() => externalLogin())"
      >
        邮箱登录或找回密码
      </button>
      <button
        v-if="identity.signup && !register"
        class="text"
        type="button"
        @click="act(() => externalLogin(false, true))"
      >
        邮箱注册
      </button>
      <button
        type="button"
        class="text"
        @click="
          register = !register;
          factorRequired = false;
        "
      >
        {{ register ? "已有账号，登录" : "使用邀请注册" }}
      </button>
      <button
        type="button"
        class="text"
        @click="
          guest = true;
          register = false;
          openPlaza();
        "
      >
        浏览公开资源
      </button>
    </form>
  </div>
  <template v-else>
    <aside :class="{ open: navOpen }">
      <div class="brand">
        <i><Feather /></i>Factuality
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
        :class="{ sel: page === id || (id === 'team' && page in groups) }"
        @click="go(id)"
      >
        <component :is="icon" />{{ n }}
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
            amber: room.status === 'paused',
            red: room.status === 'failed',
          }"
          >{{ states[room.status] }}</span
        >
        <div class="push" />
        <small v-if="room">{{
          own ? room.team : "只读 · " + display(room.owner)
        }}</small>
        <select
          v-else-if="members.length > 1 && ['home', 'sessions'].includes(page)"
          class="compact"
          aria-label="筛选发起人"
          v-model="who"
        >
          <option value="">全部可见</option>
          <option v-for="m of members" :value="m.id">
            {{ m.display }}{{ me.id === m.id ? " · 我" : "" }}
          </option>
        </select>
      </header>
      <template v-if="room">
        <Live
          v-if="active"
          :key="room.id"
          :room="room.id"
          @update="(e) => sync(e).catch(() => {})"
        />
        <div class="tabs">
          <button
            v-for="(n, k) in tabs"
            :class="{ current: tab === k }"
            @click="tab = k"
          >
            {{ n }}
          </button>
        </div>
        <div class="mainroom" v-show="tab === 'room'">
          <div class="chat">
            <div class="feed" ref="feed">
              <div class="msg" v-for="e of msgs" :key="e.seq">
                <span
                  class="av"
                  :class="{
                    host: e.actor === room.actors[0].name,
                    green: e.kind === 'review',
                  }"
                  >{{ e.actor[0] }}</span
                >
                <div>
                  <strong>{{ e.actor }}</strong><small
                    >{{ captions[e.kind] }} · {{ dt(e.ts) }}</small
                  >
                  <small v-if="e.kind === 'question' && e.meta.model"
                    >{{ e.meta.model }} ·
                    {{
                      [...e.meta.skills, ...e.meta.attachments].join(" · ")
                    }}</small
                  >
                  <ExpertCard
                    v-if="
                      e.kind === 'expert.started' && room.cards?.[e.meta.agent]
                    "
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
                  <button
                    v-if="e.kind === 'report'"
                    class="text"
                    @click="
                      version = e.meta.version;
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
              <div v-if="active" class="hint">
                {{
                  room.status === "paused"
                    ? "已暂停，已发起的请求仍会回传"
                    : room.calls
                        .filter((x) => x.state === "sending")
                        .map(
                          (x) => x.actor + " · " + kinds[x.step.split("-")[0]],
                        )
                        .join("　") || "等待下一步调度…"
                }}
              </div>
              <button
                v-if="own && room.status === 'failed'"
                @click="act(() => command('retry'))"
              >
                从已完成步骤恢复
              </button>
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
          </div>
          <div class="rail">
            <button
              v-if="room.status === 'complete' && room.version"
              class="text"
              @click="tab = 'report'"
            >
              <FileText />综合报告 V{{ room.version }}
            </button>
            <template v-else>
              <h2>会议进度</h2>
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
                      (reviews.size / (room.actors.length - 1)) * 100 + '%',
                  }"
                />
              </div>
              <small
                >已交付 {{ reviews.size }} /
                {{ room.actors.length - 1 }} 份专家意见</small
              >
            </template>
            <div class="sep" />
            <h3>参会成员</h3>
            <div v-for="(a, i) of room.actors" class="row">
              <span class="av" :class="{ host: !i }">{{ a.name[0] }}</span>
              <div>
                {{ a.name }}<br /><small>{{ a.skills.join(" · ") }}</small>
              </div>
              <div class="push" />
              <span class="tag gray">{{
                reviews.has(a.name)
                  ? "已交付"
                  : room.calls.some(
                        (x) => x.actor === a.name && x.state === "sending",
                      )
                    ? "调用中"
                    : i
                      ? "待命"
                      : room.version
                        ? "已总结"
                        : "协调中"
              }}</span>
            </div>
            <div class="sep" />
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
          <h2>模型调用与 Skill 记录</h2>

          <div
            v-for="a of room.actors.filter((a) => room.cards?.[a.id])"
            class="hint"
          >
            {{ a.name }} ·
            {{
              room.cards[a.id].planned
                ? "已评估 " +
                  room.cards[a.id].assessed +
                  " / " +
                  room.cards[a.id].applicable
                : "覆盖范围未统计"
            }}
            · {{ room.cards[a.id].delivered ? "已交付" : "未交付" }} ·
            {{ dt(room.cards[a.id].updated) }}
          </div>
          <div class="list">
            <table>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>执行人</th>
                  <th>任务</th>
                  <th>实际响应模型</th>
                  <th>用量</th>
                  <th>耗时</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in room.calls">
                  <td>{{ dt(c.ts) }}</td>
                  <td>{{ c.actor }}</td>
                  <td>{{ kinds[c.step.split("-")[0]] }}</td>
                  <td>{{ c.actual || c.state }}</td>
                  <td>{{ c.tokens ?? "未知" }}</td>
                  <td>{{ (c.elapsed / 1000).toFixed(1) }} s</td>
                </tr>
              </tbody>
            </table>
          </div>
          <details v-for="c in room.calls" class="field">
            <summary>
              {{ c.actor }} · {{ c.details.protocol }} · {{ c.state }}
            </summary>
            <small
              >{{ c.model }} · 输入 {{ c.details.input ?? "—" }} · 输出
              {{ c.details.output ?? "—" }}</small
            >
          </details>
          <p v-for="e in room.events.filter((e) => e.kind === 'skill.script')">
            {{ e.body }} · {{ e.meta.status === 0 ? "已执行" : "失败" }}
          </p>
        </div>
        <div v-else-if="tab === 'report'" class="page">
          <article class="wide" v-if="report">
            <div class="row tools">
              <select class="compact" v-model="version">
                <option :value="0">最新版本</option>
                <option v-for="v of room.reports" :value="v.version">
                  V{{ v.version }}
                </option>
              </select>
              <div class="push" />
              <a
                class="fullbundle"
                :href="
                  '/api/rooms/' + room.id + '/bundle?version=' + report.version
                "
                download
                ><Download />下载完整报告</a
              >
              <button @click="download">下载 MD</button
              ><button @click="printPDF">导出 PDF</button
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
              v-if="room.cards && Object.keys(room.cards).length"
            >
              <template v-for="a in room.actors.slice(1)" :key="a.id">
                <span class="tag" v-if="room.cards[a.id]"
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
            <div class="box card markdown" v-html="fmt(report.body)" />
          </article>
          <p v-else>主持人尚未交付报告。</p>
        </div>
        <div class="reader" v-else-if="tab === 'reader'">
          <div class="sheetbox">
            <Reader
              v-if="room.files[paper]?.name.toLowerCase().endsWith('.pdf')"
              :key="room.files[paper].id"
              :file="{ ...room.files[paper], url: fileUrl(room.files[paper]) }"
              :account="me.id"
              :policy="me.prefs.cache"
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
          <div class="pad">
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
              <button
                v-for="n in [
                  ...new Set(
                    [...e.body.matchAll(/第\s*(\d+)\s*页/g)].map((m) => m[1]),
                  ),
                ]"
                class="text"
                @click="mark = { page: Number(n) }"
              >
                第 {{ n }} 页</button
              ><button v-if="own" class="text" @click="quote(e.body)">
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
                  <td>{{ display(s.owner) }}</td>
                  <td>
                    <span
                      class="tag"
                      :class="{
                        red: s.status === 'failed',
                        gray: s.status === 'complete',
                      }"
                      >{{ states[s.status] }}</span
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
                        aria-label="重命名会话"
                        @click="rename(s.id)"
                      >
                        <Pencil /></button
                      ><button
                        class="text danger"
                        aria-label="删除会话"
                        @click="act(() => command('delete', '', s.id))"
                      >
                        <Trash2 /></button
                    ></template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else-if="search" class="empty">未找到匹配的会话</div>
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
            :person="who"
            :domains="me.lvl === 0 && !me.space ? desk.domains : []"
            :api="api"
            @open="(id) => act(() => open(id))"
            @notify="show"
          />
        </template>
        <Plaza
          v-if="page === 'plaza' || publishing"
          ref="plaza"
          :key="publishing?.id || 'plaza'"
          :api="api"
          :personal="personal"
          :items="desk.items"
          :publish="publishing"
          @dismiss="publishing = null"
          @notify="show"
          @installed="installed"
          @use="useGroup"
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
          <div class="tabs subnav" v-if="page !== 'model'">
            <button
              v-for="(n, k) in page in groups ? groups : cfg"
              :class="{ current: page === k }"
              @click="go(k)"
            >
              {{ n }}
            </button>
          </div>
          <template v-if="page in names"
            ><div class="bar section">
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
                    @change="
                      act(() => upload($event.target.files[0]))
                    " /></label
                ><button class="primary" @click="change(page)">
                  <Plus />新建{{ names[page] }}
                </button>
              </div>
            </div>
            <div v-if="test" class="hint">{{ test }}</div>
            <article v-for="x in assets" :key="x.id" class="assetrow">
              <div class="assetbody">
                <div class="row wrap">
                  <h3>{{ x.name }}</h3>
                  <small v-if="x.shared || x.data.grant">{{ source(x) }}</small>
                  <span v-if="x.invalid" class="tag amber">已失效</span>
                  <small
                    v-if="x.id === me.prefs.model || x.id === me.prefs.team"
                    class="default"
                    >默认</small
                  >
                </div>
                <p v-if="describe(x)" class="desc">{{ describe(x) }}</p>
                <small v-if="page === 'team' || page === 'expert'">{{
                  (x.data.experts || x.data.skills || [])
                    .map((i) => item(i)?.name)
                    .filter(Boolean)
                    .join("、")
                }}</small>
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
              <div class="row controls">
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
                  @click="act(() => ping(x.id))"
                >
                  测试连接
                </button>
                <button
                  v-else-if="!x.shared && !x.data.grant"
                  @click="change(page, x)"
                >
                  编辑
                </button>
                <Actions
                  v-if="
                    (!x.shared && !x.data.grant) ||
                    (['team', 'model'].includes(page) && !x.invalid)
                  "
                  :name="x.name"
                >
                  <button
                    v-if="['model', 'team'].includes(page) && !x.invalid"
                    @click="act(() => useDefault(x))"
                  >
                    设为默认
                  </button>
                  <template v-if="!x.shared && !x.data.grant">
                    <button
                      v-if="page === 'model' || page === 'team'"
                      @click="change(page, x)"
                    >
                      编辑
                    </button>
                    <template v-if="page === 'skill'">
                      <a :href="'/api/zip/' + x.id">下载 ZIP</a>
                      <a :href="'/api/zip/' + x.id + '?format=4.2'"
                        >导出兼容 4.2</a
                      >
                      <a :href="'/api/zip/' + x.id + '?format=4.3'"
                        >导出新版清单</a
                      >
                    </template>
                    <button
                      v-if="!personal && (page !== 'model' || me.level < 2)"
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
                    <button v-if="page !== 'model'" @click="publishing = x">
                      公开发布
                    </button>
                    <button class="danger" @click="act(() => del(x))">
                      删除
                    </button>
                  </template>
                </Actions>
              </div>
            </article>
            <p v-if="!assets.length" class="empty">
              {{
                get(page).length ? "没有匹配的资源" : "尚未添加" + names[page]
              }}
            </p>
          </template>
          <form
            class="preferences"
            v-else
            @submit.prevent="
              act(async () => {
                await api('settings', settings);
                clearPapers();
                if (settings.password) location.reload();
                else {
                  await refresh();
                  show('已保存');
                }
              })
            "
          >
            <template v-if="page === 'settings'"
              ><label>默认团队</label
              ><select v-model="settings.team">
                <option value="">自动选取</option>
                <option v-for="a in get('team')" :value="a.id">
                  {{ a.name }}
                </option>
              </select>
              <label>默认模型</label
              ><select v-model="settings.model">
                <option value="">每次选择</option>
                <option v-for="m in get('model')" :value="m.id">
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
              </button></template
            >
            <template v-else
              ><label>真实姓名</label
              ><input v-model="settings.display" /><template
                v-if="security?.local"
                ><label>原密码</label
                ><input type="password" v-model="settings.old" /><label
                  >新密码 · 留空保留</label
                ><input type="password" v-model="settings.password" />
                <label v-if="security?.mfa && settings.password"
                  >动态码<input
                    autocomplete="one-time-code"
                    v-model="settings.code"
                    required
                /></label> </template
            ></template>
            <div class="row wrap section">
              <button class="primary">保存设置</button>
              <button
                v-if="page === 'account'"
                type="button"
                @click="
                  act(async () => {
                    await api('logout-others', {});
                    show('其他设备已退出登录');
                  })
                "
              >
                退出其他设备
              </button>
            </div>
          </form>
          <Security
            v-if="page === 'account'"
            :api="api"
            :info="security"
            :identity="identity"
            @update="(v) => (security = v)"
            @notify="show"
          />
          <form
            v-if="page === 'account' && identity.enabled && security?.local"
            class="preferences"
            @submit.prevent="act(() => externalLogin(true))"
          >
            <h2>绑定邮箱登录</h2>
            <p v-if="identity.bound">已绑定</p>
            <template v-else>
              <label for="confirm-link">验证当前账号密码</label>
              <input
                id="confirm-link"
                type="password"
                autocomplete="current-password"
                v-model="verifyPassword"
                required
              />
              <label v-if="security.mfa"
                >动态码<input v-model="verifyCode" required /></label
              ><button class="section" :disabled="busy">绑定邮箱账号</button>
            </template>
          </form>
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
        <Groups
          v-if="page === 'org'"
          :me="me"
          :api="api"
          @switch="(g) => changeSpace(g)"
          @notify="show"
          @refresh="refresh"
        />
        <details
          class="section"
          v-if="
            page === 'org' &&
            me.lvl < 2 &&
            !personal &&
            (!me.space || me.space === me.id)
          "
        >
          <summary>组织账号与注册邀请</summary>
          <div class="bar">
            <input
              class="compact"
              v-model="search"
              placeholder="搜索课题组、姓名或账号"
            />
            <button
              v-if="me.lvl < 2"
              class="primary"
              @click="
                act(
                  async () =>
                    (invite =
                      location.origin + '/#' + (await api('invite', {})).token),
                )
              "
            >
              邀请{{ roles[me.lvl + 1] }}
            </button>
          </div>
          <div v-if="invite" class="hint">
            24 小时一次性注册链接<input
              readonly
              :value="invite"
              @click="$event.target.select()"
            />
          </div>
          <div
            class="box card"
            v-for="parent of members.filter(
              (m) =>
                (m.lvl === 1 || m.id === me.id) &&
                (!search ||
                  [
                    m.display,
                    m.name,
                    domainName(m),
                    ...members
                      .filter((x) => x.parent === m.id)
                      .map((x) => x.display + x.name),
                  ]
                    .join(' ')
                    .includes(search)),
            )"
          >
            <div class="bar">
              <button
                class="text"
                v-if="parent.lvl === 1"
                @click="act(() => renameDomain(parent))"
              >
                {{ domainName(parent) }} <Pencil />
              </button>
              <b>{{ parent.display }} · {{ parent.name }}</b
              ><small>{{ roles[parent.lvl] }}</small
              ><button
                class="text"
                @click="
                  who = parent.id;
                  go('sessions');
                "
              >
                查看会话</button
              ><button
                v-if="parent.id !== me.id && me.lvl === 0"
                @click="
                  act(async () => {
                    await api('member/' + parent.id, {});
                    await refresh();
                  })
                "
              >
                {{ parent.active ? "停用" : "启用" }}
              </button>
            </div>
            <div
              class="field bar indent"
              v-for="m of members.filter(
                (m) => m.parent === parent.id && m.lvl === 2,
              )"
            >
              {{ m.display }} · {{ m.name }} <small>普通用户</small
              ><button
                class="text"
                @click="
                  who = m.id;
                  go('sessions');
                "
              >
                查看会话</button
              ><button
                v-if="me.lvl === 0"
                @click="
                  act(async () => {
                    await api('member/' + m.id, {});
                    await refresh();
                  })
                "
              >
                {{ m.active ? "停用" : "启用" }}
              </button>
            </div>
          </div>
        </details>
      </div>
    </main>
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
        <label>共享范围</label
        ><select v-model="share.audience" @change="share.target = ''">
          <option value="domain">指定课题组</option>
          <option v-if="me.level < 2" value="user">指定成员</option>
          <option
            v-if="
              item(share.id).kind !== 'model' &&
              me.original &&
              (!me.space || me.space === me.id || me.space === me.parent)
            "
            value="all"
          >
            全组织
          </option>
        </select>
        <select
          v-if="share.audience === 'domain'"
          required
          v-model="share.target"
        >
          <option value="">选择课题组</option>
          <option
            v-for="d in desk.domains.filter(
              (d) =>
                item(share.id).kind !== 'model' ||
                me.lvl === 0 ||
                d.id === desk.domain,
            )"
            :value="d.id"
          >
            {{ d.name }}
          </option>
        </select>
        <select
          v-if="share.audience === 'user'"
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
          你承担调用费用，授权不限量，直到撤销。
        </p>
        <p v-else>共享当前版本及其依赖，不含模型和会话。</p>
        <div class="bar section">
          <button type="button" @click="share = null">取消</button
          ><button class="primary">分享</button>
        </div>
      </form>
    </div>
    <div class="overlay" v-if="edit">
      <form class="box" @submit.prevent="act(save)">
        <h2>{{ edit.id ? "编辑" : "新建" }}{{ names[edit.kind] }}</h2>
        <label>名称</label
        ><input
          required
          v-model="edit.name"
          maxlength="100"
          placeholder="输入名称"
        />
        <template v-if="edit.kind === 'model'"
          ><label>协议</label
          ><select v-model="edit.data.protocol">
            <option value="responses">OpenAI Responses</option>
            <option value="chat">OpenAI Chat</option>
            <option value="messages">Anthropic Messages</option>
          </select>
          <label>HTTPS 地址</label
          ><input required v-model="edit.data.url" /><label>模型 ID</label
          ><input v-model="edit.data.model" required /><label>API Key</label
          ><input
            type="password"
            v-model="edit.key"
            :placeholder="edit.saved ? '•••••••• 已保存，留空保留' : ''"
            autocomplete="off" />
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
          ><label>SKILL.md</label
          ><textarea
            class="long"
            required
            v-model="edit.data.prompt"
          ></textarea>
        </template>
        <template v-if="edit.kind === 'expert'"
          ><label>角色与职责</label
          ><textarea v-model="edit.data.role" required></textarea
          ><label>绑定 Skill · 可多选</label
          ><label class="check" v-for="s in get('skill')"
            ><input
              type="checkbox"
              :value="s.id"
              v-model="edit.data.skills"
            />{{ s.name }}</label
          ></template
        >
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
              <label>讨论轮次上限</label
              ><input
                type="number"
                min="1"
                max="3"
                v-model="edit.data.rounds"
              />
            </div>
            <div>
              <label>专家并发</label
              ><input
                type="number"
                min="1"
                max="5"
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
