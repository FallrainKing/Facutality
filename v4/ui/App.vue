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
  Files,
  Users,
  Share2,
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
    token: location.hash.slice(1),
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
const nav = [
  ["home", "工作看板", PanelsTopLeft],
  ["sessions", "我的会话", MessagesSquare],
  ["files", "文件与成果", Files],
  ["expert", "专家与团队", Users],
  ["share", "共享中心", Share2],
  ["stats", "统计分析", ChartNoAxesCombined],
  ["org", "组织与成员", Network],
];
const names = {
    skill: "Skill",
    team: "团队",
    model: "模型连接",
    expert: "专家",
  },
  roles = ["超级管理员", "管理员", "普通用户"];
const groups = { expert: "专家库", team: "我的团队", skill: "Skill 库" },
  cfg = { settings: "执行默认值", model: "模型连接", account: "账户与安全" };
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
      x.title.toLowerCase().includes(search.value.toLowerCase()),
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
const totals = computed(() =>
  desk.value.stats
    .filter((x) => !who.value || who.value === x.owner)
    .reduce(
      (a, b) =>
        a.map(
          (v, i) => v + Number(b[["n", "ok", "tokens", "missing"][i]] || 0),
        ),
      [0, 0, 0, 0],
    ),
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
      headers:
        data && !(data instanceof FormData)
          ? { "Content-Type": "application/json" }
          : {},
      body:
        data instanceof FormData
          ? data
          : data
            ? JSON.stringify(data)
            : undefined,
    });
  let x = await res.json().catch(() => ({}));
  console.info(
    "Facutality",
    method || (data ? "POST" : "GET"),
    path.replace(/[a-f0-9]{24}/g, "…"),
    res.status,
    Date.now() - t,
  );
  if (!res.ok) {
    if (res.status === 401) desk.value = null;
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
  if (!who.value) who.value = m.id;
  if (!item(team.value))
    team.value = item(m.prefs.team)?.id || get("team")[0]?.id || "";
}
api("session")
  .then((s) => s && refresh())
  .catch(() => {})
  .finally(() => (authReady.value = true));
async function sign() {
  if (register.value) {
    await api("register", login.value);
    history.replaceState(null, "", location.pathname);
    register.value = false;
  }
  await api("login", login.value);
  login.value.password = "";
  await refresh();
  go("home");
}
async function logout() {
  await api("logout", {});
  location.replace("/");
}
function go(p) {
  page.value = p;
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
    };
  if (p === "new") who.value = me.value.id;
}
async function open(id, t = "room") {
  const a = await api("rooms/" + id);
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
async function start() {
  const form = new FormData();
  form.append(
    "goal",
    goal.value.trim() || "按团队技能全面审查附件，提供依据、分歧与建议。",
  );
  form.append("team", team.value);
  form.append("cmd", crypto.randomUUID());
  for (let f of files.value) form.append("files", f);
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
  if (op === "delete") go("sessions");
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
            context: 131072,
            limit: 16384,
          },
          expert: { role: "", skills: [], model: get("model")[0]?.id || "" },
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
      ? d.prompt.slice(0, 130)
      : x.kind === "team"
        ? "主持人 " +
          item(d.host)?.name +
          "　·　" +
          d.experts.length +
          " 位专家　·　最多 " +
          d.rounds +
          " 轮"
        : d.model +
          " · " +
          d.protocol +
          (d.grant ? " · 授权使用" : " · 密钥已保存");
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
</script>
<template>
  <div v-if="toast" id="toast" role="status">{{ toast }}</div>
  <div v-if="!desk" class="loginbg">
    <form v-if="authReady" class="login box" @submit.prevent="act(sign)">
      <div class="brand">
        <i><Feather /></i>Facutality <small>4.1</small>
      </div>
      <h1>{{ register ? "邀请注册" : "登录工作空间" }}</h1>
      <template v-if="register"
        ><label>邀请码</label><input v-model="login.token" required /><label
          >真实姓名</label
        ><input v-model="login.display" required
      /></template>
      <label>账号</label
      ><input v-model="login.name" required autocomplete="username" /><label
        >密码</label
      ><input
        type="password"
        v-model="login.password"
        required
        autocomplete="current-password"
      />
      <button class="primary" :disabled="busy">
        {{ register ? "加入组织" : "登录" }}
      </button>
      <p>工作会话和报告对组织上级可见。</p>
      <button type="button" class="text" @click="register = !register">
        {{ register ? "已有账号，登录" : "使用邀请注册" }}
      </button>
    </form>
  </div>
  <template v-else>
    <aside :class="{ open: navOpen }">
      <div class="brand">
        <i><Feather /></i>Facutality <small>4.1</small>
      </div>
      <button class="primary" @click="go('new')"><Plus /> 新建会话</button>
      <button
        v-for="[id, n, icon] of nav"
        :key="id"
        class="nav"
        :class="{ sel: page === id || (id === 'expert' && page in groups) }"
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
          {{ me.display }}<br /><small>{{ roles[me.lvl] }}</small>
        </div>
        <div class="push" />
        <button class="text" title="退出" @click="act(logout)">
          <LogOut />
        </button>
      </div>
    </aside>
    <main @click="navOpen = false">
      <header>
        <button class="phone" @click.stop="navOpen = true"><Menu /></button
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
        <select v-else-if="members.length > 1" class="compact" v-model="who">
          <option value="">全部可见</option>
          <option v-for="m of members" :value="m.id">
            {{ m.display }}{{ me.id === m.id ? " · 我" : "" }}
          </option>
        </select>
        <button class="text" title="最近动态" @click="go('home')">
          <Bell />
        </button>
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
        <div class="mainroom" v-if="tab === 'room'">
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
                        target = e.meta.agent;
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
                        target = e.meta.agent || '';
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
            <form
              v-if="own && !['stopped', 'failed'].includes(room.status)"
              class="composer"
              @submit.prevent="act(() => command(mode, draft))"
            >
              <textarea
                v-model="draft"
                :placeholder="
                  room.version
                    ? '基于报告继续追问…'
                    : '向主持人插话，或选择指定专家…'
                "
                @keydown.ctrl.enter.prevent="$event.target.form.requestSubmit()"
              ></textarea>
              <div class="row">
                <select class="compact" v-model="target">
                  <option value="">@ 主持人</option>
                  <option v-for="a of room.actors.slice(1)" :value="a.id">
                    @ {{ a.name }}
                  </option>
                </select>
                <select class="compact" v-if="room.version" v-model="mode">
                  <option value="say">仅追问</option>
                  <option value="supplement">补查并修订</option>
                </select>
                <div class="push" />
                <button
                  type="button"
                  v-if="!room.version"
                  @click="
                    act(() =>
                      command(room.status === 'paused' ? 'resume' : 'pause'),
                    )
                  "
                >
                  {{ room.status === "paused" ? "继续" : "暂停" }}
                </button>
                <button
                  type="button"
                  v-if="active"
                  @click="act(() => command('stop'))"
                >
                  停止
                </button>
                <button
                  class="primary"
                  :disabled="
                    busy || !draft.trim() || room.status === 'answering'
                  "
                >
                  <ArrowUp />发送
                </button>
              </div>
            </form>
          </div>
          <div class="rail">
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
                  width: (reviews.size / (room.actors.length - 1)) * 100 + '%',
                }"
              />
            </div>
            <small
              >已交付 {{ reviews.size }} /
              {{ room.actors.length - 1 }} 份专家意见</small
            >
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
        <div v-else-if="tab === 'logs'" class="page">
          <h2>模型调用与 Skill 记录</h2>
          <p>请求用量来自接口回执。未返回的用量单独标记。</p>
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
          <details class="field" v-for="c in room.calls">
            <summary>
              {{ c.actor }} · {{ c.details.protocol }} · {{ c.state }} ·
              {{ c.details.skills?.join(" / ") }}
            </summary>
            请求模型 {{ c.model }} · ID {{ c.receipt || "未返回" }}
            <p>
              输入 {{ c.details.input }} · 输出 {{ c.details.output }} ·
              请求摘要 {{ c.details.hash }}
            </p>
          </details>
          <div
            v-for="e in room.events.filter((e) => e.kind === 'skill.script')"
            class="hint"
          >
            脚本 {{ e.body }} · 退出码 {{ e.meta.status }}
          </div>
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
              :can-ask="own"
              :marks="marks"
              :selection="mark"
              live
              @notify="show"
              @quote="fromPaper"
              @ask="fromPaper"
              @add="(v) => act(() => annotate(v))"
              @select="(m) => (mark = m)"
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
        <div v-else class="page">
          <h2>原始材料</h2>
          <div v-for="(f, i) of room.files" class="bar field">
            <div>
              {{ f.name }}
              <p>
                {{ f.pages }} 页 / 段 · {{ f.characters }} 字符 · SHA256
                {{ f.hash.slice(0, 12) }}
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
        <template v-if="['home', 'sessions', 'files', 'stats'].includes(page)">
          <div class="bar">
            <h1>{{ label }}</h1>
            <input
              v-if="['sessions', 'files'].includes(page)"
              class="compact"
              placeholder="搜索会话或文件"
              v-model="search"
            /><button
              v-else-if="page === 'home'"
              class="primary"
              @click="go('new')"
            >
              <Plus />发起圆桌
            </button>
          </div>
          <div class="metric" v-if="page === 'home' || page === 'stats'">
            <div
              class="box"
              v-for="(v, k) in page === 'stats'
                ? {
                    模型请求: totals[0],
                    已响应: totals[1],
                    '已知 tokens': totals[2],
                    用量未知: totals[3],
                  }
                : {
                    审查中: list.filter((x) => x.status === 'running').length,
                    需处理: list.filter((x) =>
                      ['failed', 'paused'].includes(x.status),
                    ).length,
                    已交付报告: list.reduce((s, x) => s + x.version, 0),
                    我的团队: get('team').length,
                  }"
            >
              {{ k }}<b>{{ v.toLocaleString() }}</b>
            </div>
          </div>
          <h2 v-if="page === 'home'">最近会话</h2>
          <div class="list" v-if="list.length">
            <table>
              <thead>
                <tr>
                  <th>会话 / 文件</th>
                  <th>发起人</th>
                  <th>状态</th>
                  <th>报告</th>
                  <th>最近活动</th>
                  <th>操作</th>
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
                  <td>
                    <button
                      class="text"
                      @click="
                        act(() =>
                          open(s.id, page === 'stats' ? 'logs' : 'room'),
                        )
                      "
                    >
                      {{
                        page === "stats" ? "执行记录" : "查看"
                      }}</button><template
                      v-if="page === 'sessions' && me.id === s.owner"
                      ><button class="text" @click="rename(s.id)">
                        <Pencil /></button
                      ><button
                        class="text danger"
                        @click="act(() => command('delete', '', s.id))"
                      >
                        <Trash2 /></button
                    ></template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="box card empty">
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
          <template v-if="page === 'home'"
            ><h2 class="section">最近动态</h2>
            <div
              class="field bar"
              v-for="s of desk.shares.filter(
                (s) => s.target === me.id && s.state === 'offered',
              )"
            >
              {{ s.sender }} 分享了 {{ s.name
              }}<button class="text" @click="go('share')">查看分享</button>
            </div>
            <div class="field bar" v-for="s of list.slice(0, 4)">
              <span>{{ s.title }} · {{ states[s.status] }}</span
              ><button
                class="text"
                @click="act(() => open(s.id, s.version ? 'report' : 'room'))"
              >
                {{ s.version ? "打开报告" : "查看进度" }}
              </button>
            </div>
            <p v-if="!list.length">暂无任务消息</p></template
          >
        </template>
        <form v-if="page === 'new'" class="wide" @submit.prevent="act(start)">
          <h1>新建会话</h1>
          <div class="box card">
            <h3>本次目标</h3>
            <textarea
              class="card"
              v-model="goal"
              placeholder="描述希望专家完成的任务，留空则全面审查上传的材料"
            ></textarea
            ><label>材料</label
            ><label class="attach"
              ><Paperclip />选择文件 · PDF、Office、CSV、Markdown、TXT<input
                type="file"
                multiple
                @change="files = [...$event.target.files]"
            /></label>
            <div class="chip" v-for="f of files">{{ f.name }}</div>
            <div class="bar section">
              <h3>参会团队</h3>
              <button type="button" class="text" @click="go('team')">
                管理团队
              </button>
            </div>
            <select v-model="team" required>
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
                <b>{{ j ? "专家" : "主持人" }} · {{ item(i)?.name }}</b
                ><span>{{
                  item(i)
                    ?.data.skills.map((k) => item(k)?.name)
                    .join(" · ")
                }}</span
                ><small>{{ item(item(i)?.data.model)?.name }}</small>
              </div>
            </div>
            <div class="bar section">
              <small>文字层审查 · 模型将收到所选材料。扫描页请先 OCR。</small
              ><button
                class="primary"
                :disabled="busy || !team || (!goal.trim() && !files.length)"
              >
                <Play />开始会议
              </button>
            </div>
          </div>
        </form>
        <template v-if="page in groups || page in cfg">
          <div class="bar">
            <h1>{{ label }}</h1>
            <button
              class="text"
              @click="go(page in groups ? 'model' : 'expert')"
            >
              {{ page in groups ? "模型连接" : "专家与团队" }}<ChevronRight />
            </button>
          </div>
          <div class="tabs subnav">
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
              <h2>
                {{ names[page] }} <small>{{ get(page).length }}</small>
              </h2>
              <div class="row">
                <label v-if="page === 'skill'" class="attach"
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
            <div v-for="x in get(page)" class="box card">
              <div class="bar">
                <h3>
                  {{ x.name }} <small>V{{ x.rev }}</small>
                </h3>
                <div class="row wrap">
                  <button
                    v-if="page === 'model'"
                    class="text"
                    @click="act(() => ping(x.id))"
                  >
                    测试连接
                  </button>
                  <a v-if="page === 'skill'" :href="'/api/zip/' + x.id"
                    >下载 ZIP</a
                  >
                  <button
                    v-if="page === 'team'"
                    class="text"
                    @click="
                      team = x.id;
                      go('new');
                    "
                  >
                    使用团队
                  </button>
                  <button
                    v-if="me.lvl < 2 && !x.data.grant"
                    class="text"
                    @click="share = { id: x.id, target: '', cap: 200000 }"
                  >
                    分享
                  </button>
                  <button v-if="!x.data.grant" @click="change(page, x)">
                    编辑</button
                  ><button class="danger" @click="act(() => del(x))">
                    删除
                  </button>
                </div>
              </div>
              <p class="desc">{{ describe(x) }}</p>
              <div v-if="page === 'expert'">
                <span class="chip">{{ item(x.data.model)?.name }}</span><span
                  v-for="id in x.data.skills"
                  class="chip"
                  >{{ item(id)?.name }}</span
                >
              </div>
              <div v-if="page === 'team'">
                <span class="chip" v-for="i of x.data.experts">{{
                  item(i)?.name
                }}</span>
              </div>
            </div>
            <div v-if="!get(page).length" class="box card empty">
              尚未添加{{ names[page] }}
              <p>先配置模型与 Skill，再创建专家并组建团队。</p>
            </div></template
          >
          <form
            class="box card"
            v-else
            @submit.prevent="
              act(async () => {
                await api('settings', settings);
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
              <p>
                在团队中设置讨论轮次和并发，在专家中选择模型与 Skill。
              </p></template
            >
            <template v-else
              ><label>真实姓名</label><input v-model="settings.display" /><label
                >原密码</label
              ><input type="password" v-model="settings.old" /><label
                >新密码 · 留空保留</label
              ><input type="password" v-model="settings.password"
            /></template>
            <button class="primary card">保存设置</button>
          </form>
        </template>
        <div v-if="page === 'share'">
          <h1>共享中心</h1>
          <p>采用后创建独立副本，共享模型按授权调用。不会自动更换默认团队。</p>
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
        <div v-if="page === 'org'">
          <div class="bar">
            <h1>组织与成员</h1>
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
              (m) => m.lvl === 1 || m.id === me.id,
            )"
          >
            <div class="bar">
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
                v-if="parent.id !== me.id"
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
        </div>
      </div>
    </main>
    <div class="overlay" v-if="share">
      <form
        class="box"
        @submit.prevent="
          act(async () => {
            await api('share', share);
            share = null;
            await refresh();
            show('已分享');
          })
        "
      >
        <h2>分享 {{ item(share.id).name }}</h2>
        <label>接收人</label
        ><select required v-model="share.target">
          <option
            v-for="m in members.filter((m) => m.id !== me.id)"
            :value="m.id"
          >
            {{ m.display }}
          </option></select
        ><label>每个模型授权用量阈值 · 七天有效，单次请求可能超过剩余额度</label
        ><input type="number" min="1" v-model="share.cap" />
        <p>团队将连同 Skill、专家及模型调用权一起分享。费用由分享人承担。</p>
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
          <div class="cols">
            <div>
              <label>最大输出 tokens</label
              ><input type="number" v-model="edit.data.limit" />
            </div>
            <div>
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
          <p>保存后新会话使用新版本，历史会话保留启动时的指令。</p></template
        >
        <template v-if="edit.kind === 'expert'"
          ><label>角色与职责</label
          ><textarea v-model="edit.data.role" required></textarea
          ><label>模型连接</label
          ><select v-model="edit.data.model" required>
            <option v-for="a in get('model')" :value="a.id">
              {{ a.name }}
            </option></select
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
