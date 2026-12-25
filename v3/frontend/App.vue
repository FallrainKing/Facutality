<script setup>
import {
  ref,
  computed,
  onMounted,
  onBeforeUnmount,
  nextTick,
  watch,
} from "vue";
import {
  Feather,
  Search,
  Plus,
  Settings2,
  Network,
  ChartColumn,
  LogOut,
  Menu,
  X,
  ArrowUpRight,
  LayoutDashboard,
  Folder,
  MessageSquareText,
  BookOpen,
  ChevronDown,
  ArrowUpRight as Arrow,
} from "lucide-vue-next";
import { api, toast, notify, safe, roles, states, ai, date } from "./net";
import Tree from "./Tree.vue";
import Settings from "./Settings.vue";
import Thread from "./Thread.vue";
import Paper from "./Paper.vue";
import Metrics from "./Metrics.vue";
const register = location.pathname === "/register",
  linked = new URLSearchParams(location.search).get("invite") || "";
const auth = ref({ invite: linked, name: "", password: "" }),
  me = ref(),
  ready = ref(false),
  busy = ref(false),
  drawer = ref(false);
const items = ref([]),
  messages = ref([]),
  tabs = ref([]),
  active = ref("home"),
  query = ref(""),
  filter = ref(""),
  domain = ref(""),
  spaces = ref([]),
  views = {};
const reviewer = computed(() => me.value?.level < 2);
const nav = computed(() => ({
  home: ["工作看板", LayoutDashboard],
  ...(reviewer.value
    ? {
        tree: [me.value.level ? "成员管理" : "用户树", Network],
        stats: ["统计分析", ChartColumn],
      }
    : {}),
  settings: ["设置", Settings2],
}));
const scoped = computed(() =>
  items.value.filter((x) => !domain.value || domain.value == x.domain),
);
const unread = (x) => x.activity > x.seen;
const chosen = (x, f) =>
  !f ||
  (f === "new"
    ? unread(x)
    : f === "failed"
      ? x.ai === "failed"
      : f === "closed"
        ? ["approved", "rejected", "archived"].includes(x.state)
        : f === "pending"
          ? ["pending", "replied"].includes(x.state)
          : f === x.state);
const filtered = computed(() =>
  scoped.value.filter(
    (x) =>
      [x.title, x.space, x.manager, x.author, x.login]
        .join(" ")
        .toLowerCase()
        .includes(query.value.toLowerCase()) && chosen(x, filter.value),
  ),
);
const folders = computed(() => {
  const groups = new Map();
  for (let x of [...filtered.value].sort(
    (a, b) => b.submitted - a.submitted || a.id.localeCompare(b.id),
  )) {
    if (!groups.has(x.domain))
      groups.set(x.domain, {
        space: x.space,
        manager: x.manager,
        id: x.domain,
        members: new Map(),
      });
    let members = groups.get(x.domain).members;
    if (!members.has(x.owner)) members.set(x.owner, []);
    members.get(x.owner).push(x);
  }
  return [...groups.values()];
});
const visible = computed(() =>
  Object.fromEntries(filtered.value.map((x) => [x.id, x])),
);
const feed = computed(() =>
  messages.value.filter((m) => visible.value[m.submission]).slice(0, 35),
);
const filters = {
  "": "全部投稿",
  new: "未读",
  pending: "待评审",
  questioned: "待回复",
  failed: "审查失败",
  closed: "已结案",
};
const current = computed(() => tabs.value.find((x) => x.key === active.value));
function login() {
  busy.value = true;
  safe(async () => {
    await api("auth/" + (register ? "register" : "login"), auth.value);
    location.replace(
      !register && location.pathname.startsWith("/inbox/")
        ? location.pathname + location.search
        : "/",
    );
  }).finally(() => (busy.value = false));
}
function logout() {
  safe(async () => {
    await api("auth/logout", {});
    location.assign("/");
  });
}
function go(key, push = true) {
  active.value = key;
  drawer.value = false;
  const t = current.value;
  if (push)
    history.pushState(
      {},
      "",
      t?.id
        ? "/inbox/" + t.id + (t.job ? "?review=" + t.job : "")
        : key === "home"
          ? "/"
          : "/" + key,
    );
}
function open(id, job = "", post = "", push = true) {
  const s = items.value.find((x) => x.id === id);
  if (!s || (job && !reviewer.value)) return go("home");
  const key = job || id;
  if (!tabs.value.some((t) => t.key === key))
    tabs.value.push({ key, id, job, label: (job ? "论文 · " : "") + s.title });
  go(key, push);
  if (post) nextTick(() => views[key]?.focusPost(post));
}
function close(key, force = false) {
  if (
    !force &&
    views[key]?.dirty() &&
    !confirm("关闭后会丢弃未发送的草稿，继续？")
  )
    return;
  tabs.value = tabs.value.filter((t) => t.key !== key);
  if (active.value === key) go("home");
}
function create() {
  if (!tabs.value.some((x) => x.key === "new"))
    tabs.value.push({ key: "new", label: "新建投稿" });
  go("new");
}
async function sent(id) {
  await refresh();
  if (active.value === "new") close("new", true);
  open(id);
}
async function quote(id, text, num) {
  open(id);
  await nextTick();
  views[id]?.insert(text, num);
}
function route() {
  const [, k, i] = location.pathname.split("/");
  if (k === "inbox" && i)
    return open(
      i,
      new URLSearchParams(location.search).get("review") || "",
      "",
      false,
    );
  if (k === "new" && !reviewer.value) return create();
  go(nav.value[k] ? k : "home", false);
}
let poll,
  tick = 0;
async function refresh(data) {
  const nonce = ++tick;
  const x = data || (await api("home"));
  if (nonce !== tick) return;
  if (
    me.value &&
    (me.value.id !== x.me.id ||
      me.value.level !== x.me.level ||
      me.value.domain !== x.me.domain)
  )
    return location.replace("/");
  me.value = x.me;
  items.value = x.items;
  messages.value = x.messages;
  for (const t of tabs.value)
    if (t.id && !items.value.some((y) => y.id === t.id)) close(t.key, true);
  if (!me.value.level) spaces.value = await api("stats");
}
function mark(id, stamp) {
  const s = items.value.find((x) => x.id === id);
  if (s) s.seen = stamp;
}
onMounted(async () => {
  if (!register)
    await safe(async () => {
      const r = await fetch("/api/home");
      if (!r.ok) return;
      await refresh(await r.json());
      route();
      poll = setInterval(() => {
        if (!document.hidden) safe(() => refresh());
      }, 8000);
      window.onpopstate = route;
    });
  ready.value = true;
});
onBeforeUnmount(() => clearInterval(poll));
</script>
<template>
  <div v-if="toast" class="toast">{{ toast }}</div>
  <div v-if="ready && !me" class="welcome">
    <form class="stack" @submit.prevent="login">
      <div class="brand">
        <i><Feather /></i>Facutality
      </div>
      <h1>{{ register ? "注册投稿账号" : "登录工作区" }}</h1>
      <label v-if="register && !linked"
        >管理员邀请码<input required v-model="auth.invite"
      /></label>
      <label
        >用户名<input required autocomplete="username" v-model.trim="auth.name"
      /></label>
      <template v-if="register"
        ><label
          >真实姓名<input
            v-model.trim="auth.real_name"
            maxlength="128" /></label
        ><label
          >显示姓名<input
            v-model.trim="auth.display_name"
            maxlength="128" /></label
      ></template>
      <label
        >密码<input
          required
          type="password"
          :autocomplete="register ? 'new-password' : 'current-password'"
          :placeholder="register ? '至少 10 位' : ''"
          v-model="auth.password"
      /></label>
      <button class="primary" :disabled="busy">
        {{ register ? "注册并进入" : "登录" }} <ArrowUpRight /></button
      ><a :href="register ? '/' : '/register'">{{
        register ? "返回登录" : "注册投稿账号"
      }}</a>
    </form>
  </div>
  <div v-if="me" class="shell" :class="{ reading: current?.job }">
    <aside :class="{ drawer }">
      <div class="brand">
        <i><Feather /></i>Facutality <small>3.1</small
        ><button class="mobile" @click="drawer = false"><X /></button>
      </div>
      <button v-if="!reviewer" class="primary" @click="create">
        <Plus />新建投稿
      </button>
      <button
        v-for="([label, Icon], k) in nav"
        @click="go(k)"
        :class="{ active: active === k }"
      >
        <component :is="Icon" />{{ label }}
      </button>
      <label class="search"
        ><Search /><input
          type="search"
          placeholder="搜索投稿、姓名或账号"
          v-model.trim="query"
      /></label>
      <div class="bar cap">
        最近会话<select v-model="filter">
          <option v-for="(name, k) in filters" :value="k">{{ name }}</option>
        </select>
      </div>
      <div class="threads">
        <button
          class="thread"
          v-for="x in filtered.slice(0, 5)"
          :class="{ active: x.id === current?.id }"
          @click="open(x.id)"
          :title="x.title"
        >
          <strong
            ><i v-if="unread(x)" class="dot pending" />{{ x.title }}</strong
          ><small
            >{{ reviewer ? x.author : ai[x.ai] }} · {{ states[x.state] }}</small
          >
        </button>
        <div class="cap">
          {{
            me.level === 0
              ? "管理员与投稿人"
              : reviewer
                ? "按投稿人"
                : "我的投稿"
          }}
        </div>
        <details
          v-if="reviewer"
          v-for="g in folders"
          :open="!!me.level || !!query || !!domain || folders.length === 1"
          :key="g.id"
        >
          <summary v-if="!me.level">
            <Folder /> {{ g.manager }} · {{ g.space }}
          </summary>
          <summary v-else class="invisible"></summary>
          <details v-for="[k, files] in g.members" :key="k" :open="!!query">
            <summary :title="files[0].login">
              <Folder /> {{ files[0].author }}<small>{{ files.length }}</small>
            </summary>
            <button class="thread nest" v-for="x in files" @click="open(x.id)">
              <strong>{{ x.title }}</strong>
            </button>
          </details>
        </details>
        <button class="thread" v-else v-for="x in filtered" @click="open(x.id)">
          <strong>{{ x.title }}</strong>
        </button>
        <small v-if="!filtered.length" class="cap">暂无会话</small>
      </div>
      <div class="bar user">
        <span class="avatar">{{ (me.display_name || me.name)[0] }}</span>
        <div class="grow">
          <strong>{{ me.display_name || me.name }}</strong><small
            >{{ roles[me.level] }} {{ me.space }}</small
          >
        </div>
        <button title="退出登录" @click="logout"><LogOut /></button>
      </div>
    </aside>
    <main>
      <div class="bar strip">
        <button class="mobile" @click="drawer = true"><Menu /></button
        ><button :class="{ active: active === 'home' }" @click="go('home')">
          <LayoutDashboard />看板
        </button>
        <div
          class="bar tabItem"
          v-for="t in tabs"
          :class="{ active: active === t.key }"
        >
          <button :title="t.label" @click="go(t.key)">
            <component :is="t.job ? BookOpen : MessageSquareText" /><span>{{
              t.label
            }}</span></button
          ><button title="关闭标签" @click="close(t.key)"><X /></button>
        </div>
      </div>
      <div class="grow scroll" v-if="nav[active]">
        <div class="page">
          <div class="bar wrap">
            <h1 class="grow">{{ nav[active][0] }}</h1>
            <select
              aria-label="切换域"
              v-if="me.level === 0 && ['home', 'stats'].includes(active)"
              v-model="domain"
            >
              <option value="">全部管理员域</option>
              <option v-for="d in spaces" :value="d.domain">
                {{ d.space }}
              </option>
            </select>
          </div>
          <template v-if="active === 'home'">
            <div class="cards">
              <button
                v-for="k in ['pending', 'questioned', 'new', 'closed']"
                class="panel metric"
                :class="{ active: filter === k }"
                @click="filter = filter === k ? '' : k"
              >
                <small>{{ filters[k] }}</small>
                <h1>{{ scoped.filter((x) => chosen(x, k)).length }}</h1>
              </button>
            </div>
            <div class="bar">
              <h2 class="grow">最近消息</h2>
              <button
                v-if="filter || query"
                @click="
                  filter = '';
                  query = '';
                "
              >
                清除筛选</button
              ><small>{{ filtered.length }} 篇投稿</small>
            </div>
            <div class="panel feed">
              <button
                v-for="m in feed"
                class="row entry"
                @click="open(m.submission, '', m.id)"
              >
                <span class="avatar">{{ m.author[0] }}</span>
                <div class="grow">
                  <b>{{ m.author }}</b>
                  <span class="muted">
                    ·
                    {{ m.kind === "internal" ? "内部留言" : states[m.kind] }} ·
                    V{{ m.version }}</span
                  >
                  <strong>{{ visible[m.submission].title }}</strong><small
                    v-if="m.body"
                    >{{ m.body }}</small
                  >
                </div>
                <span class="tag" :class="visible[m.submission].state">{{
                  states[visible[m.submission].state]
                }}</span><small
                  >{{ date(m.created) }}
                  <i
                    v-if="m.created > visible[m.submission].seen"
                    class="dot pending" /></small
                ><Arrow />
              </button>
              <div class="empty" v-if="!feed.length">暂无消息</div>
            </div></template
          >
          <Tree v-if="active === 'tree'" :me="me" /><Settings
            v-if="active === 'settings'"
            :me="me"
            @saved="refresh()"
          /><Metrics
            v-if="active === 'stats'"
            :items="scoped"
            :domain="domain"
          />
        </div>
      </div>
      <component
        v-for="t in tabs"
        :key="t.key"
        :is="t.job ? Paper : Thread"
        :ref="(el) => (views[t.key] = el)"
        v-show="active === t.key"
        :live="active === t.key"
        :me="me"
        :id="t.id"
        :jobId="t.job"
        @mark="mark"
        @read="(j) => open(t.id, j)"
        @sent="sent"
        @quote="quote"
        @back="open(t.id)"
      />
    </main>
  </div>
</template>
