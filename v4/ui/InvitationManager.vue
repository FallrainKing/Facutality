<script setup>
import { ref, computed, onMounted } from "vue";
import { Copy, Link2, Search, RefreshCw, Plus } from "lucide-vue-next";
import OrgDialog from "./OrgDialog.vue";
import Actions from "./Actions.vue";
const p = defineProps({
  group: Object,
  api: Function,
  me: Object,
  admin: Boolean,
  visible: Boolean,
});
const emit = defineEmits(["notify"]);
const root = computed(() =>
  p.admin ? "invite" : "groups/" + p.group.id + "/invite",
);
const items = ref([]),
  state = ref(""),
  query = ref(""),
  busy = ref(false),
  err = ref(""),
  draft = ref(),
  dialog = ref(""),
  detail = ref(),
  history = ref([]),
  token = ref(""),
  copied = ref("");
const states = {
  active: "有效",
  used: "已用完",
  revoked: "已停用",
  expired: "已过期",
};
const filtered = computed(() =>
  items.value.filter(
    (i) =>
      (!state.value || state.value === i.state) &&
      (i.label + i.sender).toLowerCase().includes(query.value.toLowerCase()),
  ),
);
const date = (n) =>
  n
    ? new Date(n).toLocaleString("zh-CN", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : "长期有效";
function title(i) {
  return (
    i.label ||
    (p.admin
      ? "管理员邀请"
      : i.legacy
        ? "旧版注册邀请"
        : i.unified
          ? "成员邀请"
          : "旧版邀请")
  );
}
async function act(fn) {
  if (busy.value) return;
  err.value = copied.value = "";
  busy.value = true;
  try {
    await fn();
  } catch (e) {
    err.value = e.message;
  } finally {
    busy.value = false;
  }
}
async function load() {
  const list = (await p.api(root.value)).map((i) => ({
    ...i,
    path: root.value,
  }));
  if (!p.admin && p.me.lvl === 1 && p.group.id === p.me.id) {
    const old = await p.api("invite");
    list.push(...old.map((i) => ({ ...i, path: "invite", legacy: true })));
  }
  items.value = list.sort((a, b) => b.created - a.created);
}
onMounted(() => act(load));
const count = computed(
  () => items.value.filter((i) => i.state === "active").length,
);
function open() {
  draft.value = { single: !!p.admin, days: p.admin ? 1 : 30, label: "" };
  err.value = copied.value = "";
  dialog.value = "new";
}
function close() {
  dialog.value = token.value = copied.value = err.value = "";
}
defineExpose({ open, count, refresh: () => act(load) });
async function create() {
  const result = await p.api(root.value, draft.value);
  token.value = result.token;
  detail.value = {
    sender: p.me.display,
    expiry: draft.value.days ? Date.now() + draft.value.days * 86400000 : null,
    unified: !p.admin,
  };
  dialog.value = "link";
  query.value = state.value = "";
  await load();
  detail.value = items.value.find((i) => i.id === result.id) || detail.value;
}
async function show(i, mode) {
  detail.value = i;
  if (mode === "history")
    history.value = await p.api(i.path + "/" + i.id + "/history");
  else token.value = (await p.api(i.path + "/" + i.id + "/copy", {})).token;
  dialog.value = mode;
}
async function revoke(i) {
  if (!confirm("停用「" + title(i) + "」？已加入的成员不受影响。")) return;
  await p.api(i.path + "/" + i.id, null, "DELETE");
  await load();
  emit("notify", "邀请已停用");
}
const link = computed(() => location.origin + "/#/invite/" + token.value);
async function copy(type) {
  const action = p.admin
    ? "注册 Factuality 管理员账号"
    : "加入「" + p.group.name + "」";
  const note = detail.value.legacy
    ? "仅限新用户注册。"
    : !detail.value.unified && !p.admin
      ? "仅限已有账号登录。"
      : "";
  const info =
    detail.value.sender +
    " 邀请你" +
    action +
    "。" +
    note +
    "\n" +
    link.value +
    "\n邀请码：" +
    token.value +
    "\n" +
    (detail.value.expiry
      ? "有效期至 " + date(detail.value.expiry)
      : "长期有效");
  try {
    await navigator.clipboard.writeText(
      type === "链接" ? link.value : type === "邀请码" ? token.value : info,
    );
    copied.value = type + "已复制";
  } catch {
    err.value = "请选中链接或邀请码手动复制";
  }
}
</script>
<template>
  <div v-show="visible">
    <div v-if="admin" class="bar wrap">
      <h2>管理员邀请</h2>
      <button class="primary" @click="open"><Plus />邀请管理员</button>
    </div>
    <div class="tools">
      <label class="lookup"
        ><Search /><input
          type="search"
          v-model.trim="query"
          placeholder="搜索备注或邀请人"
          aria-label="搜索邀请"
      /></label>
      <select v-model="state" aria-label="邀请状态">
        <option value="">全部状态</option>
        <option v-for="(name, k) in states" :value="k">{{ name }}</option>
      </select>
      <button :disabled="busy" @click="act(load)" aria-label="刷新邀请">
        <RefreshCw />
      </button>
    </div>
    <div class="gridline invites headings">
      <span>邀请名称 / 邀请人</span><span>已加入</span><span>有效期</span
      ><span>状态</span><span>操作</span>
    </div>
    <div class="gridline invites" v-for="i in filtered" :key="i.id">
      <div>
        <button class="text record" @click="act(() => show(i, 'history'))">
          {{ title(i) }}</button><small
          >{{ i.sender }} · {{ i.single_use ? "单次" : "多人"
          }}{{
            i.legacy ? " · 仅注册" : !i.unified && !admin ? " · 仅已有账号" : ""
          }}</small
        >
      </div>
      <span>{{ i.used_count }} 人</span
      ><span class="expiry">{{ date(i.expiry) }}</span>
      <span :class="{ live: i.state === 'active' }">{{ states[i.state] }}</span>
      <div class="row action">
        <button
          v-if="i.state === 'active' && i.copyable"
          class="text"
          @click="act(() => show(i, 'link'))"
        >
          分享
        </button>
        <Actions :name="title(i)"
          ><button @click="act(() => show(i, 'history'))">查看详情</button>
          <button
            v-if="i.state === 'active'"
            class="danger"
            @click="act(() => revoke(i))"
          >
            停用邀请
          </button></Actions
        >
      </div>
    </div>
    <p v-if="!filtered.length && !busy" class="blank">
      {{ items.length ? "没有匹配的邀请" : "暂无邀请" }}
    </p>
  </div>
  <p v-if="visible && !dialog && err" role="alert">{{ err }}</p>
  <OrgDialog
    v-if="dialog"
    :title="
      {
        new: admin ? '邀请管理员' : '邀请成员',
        link: '分享邀请',
        history: '邀请详情',
      }[dialog]
    "
    @close="close"
  >
    <p class="destination">
      {{
        admin ? "新账号将获得管理员权限，仅限一人，24 小时有效。" : group.name
      }}
    </p>
    <form v-if="dialog === 'new'" @submit.prevent="act(create)">
      <template v-if="!admin">
        <fieldset
          v-for="(options, key) in {
            single: [
              [false, '多人使用'],
              [true, '单次使用'],
            ],
            days: [
              [1, '24 小时'],
              [7, '7 天'],
              [30, '30 天'],
              [0, '长期有效'],
            ],
          }"
        >
          <legend>{{ key === "days" ? "有效期" : "使用方式" }}</legend>
          <div class="choices">
            <button
              type="button"
              v-for="[v, label] in options"
              :aria-pressed="draft[key] === v"
              @click="draft[key] = v"
            >
              {{ label }}
            </button>
          </div>
        </fieldset>
      </template>
      <label
        >备注（可选）<input
          v-model.trim="draft.label"
          maxlength="60"
          placeholder="例如：秋季新成员"
      /></label>
      <div class="end">
        <button type="button" @click="close">取消</button
        ><button class="primary" :disabled="busy">生成邀请链接</button>
      </div>
    </form>
    <div v-if="dialog === 'link'" data-sensitive>
      <p class="sub">
        {{
          detail.legacy
            ? "仅限新账号注册"
            : !detail.unified && !admin
              ? "仅限已有账号登录"
              : admin
                ? "管理员注册"
                : "新用户和已有账号均可使用"
        }}
        · {{ date(detail.expiry) }}{{ detail.expiry ? " 到期" : "" }}
      </p>
      <label
        >邀请链接
        <div class="row">
          <input
            readonly
            :value="link"
            @focus="$event.target.select()"
          /><button aria-label="复制链接" @click="copy('链接')">
            <Link2 />
          </button></div
      ></label>
      <label
        >邀请码
        <div class="row">
          <input
            readonly
            :value="token"
            @focus="$event.target.select()"
          /><button aria-label="复制邀请码" @click="copy('邀请码')">
            <Copy />
          </button></div
      ></label>
      <button class="primary wide" @click="copy('邀请信息')">
        复制邀请信息
      </button>
      <p role="status">{{ copied }}</p>
    </div>
    <div v-if="dialog === 'history'">
      <h3>{{ title(detail) }} · {{ states[detail.state] }}</h3>
      <p class="sub">{{ detail.sender }} 于 {{ date(detail.created) }} 创建</p>
      <p class="sub">
        {{ detail.single_use ? "单次使用" : "多人使用" }} ·
        {{ date(detail.expiry) }}{{ detail.expiry ? " 到期" : "" }}
      </p>
      <h3 class="history">已加入 {{ detail.used_count }} 人</h3>
      <div v-for="person in history" class="bar receipt">
        <div>
          {{ person.display }} <small>{{ person.name }}</small>
        </div>
        <small
          >{{ person.via === "register" ? "注册加入" : "登录加入" }} ·
          {{ date(person.ts) }}</small
        >
      </div>
      <p v-if="detail.used_count > history.length" class="sub">
        旧版的 {{ detail.used_count - history.length }} 条记录仅保留使用次数。
      </p>
    </div>
    <p v-if="err" role="alert">{{ err }}</p>
  </OrgDialog>
</template>
<style scoped>
.invites {
  grid-template-columns: minmax(120px, 1fr) 62px minmax(102px, 145px) 54px 82px;
}
fieldset {
  padding: 0;
  border: 0;
  margin: 18px 0;
}
legend {
  padding: 0;
  margin-bottom: 7px;
}
.choices {
  display: flex;
  gap: 6px;
}
.choices button {
  flex: 1;
  padding: 7px 4px;
  font-size: 13px;
}
.choices [aria-pressed="true"] {
  border-color: #5982c9;
  color: var(--ac);
  background: #f1f6ff;
}
.record {
  text-align: left;
  white-space: normal;
  padding: 0;
}
.live,
[role="status"] {
  color: #166746;
}
.wide {
  margin: 22px 0 8px;
  width: 100%;
}
.history {
  margin: 20px 0 10px;
}
.receipt {
  padding: 10px 0;
  border-top: 1px solid var(--line);
}
@media (max-width: 1060px) {
  .invites {
    grid-template-columns: minmax(0, 1fr) auto auto;
  }
  .expiry {
    grid-row: 2;
    grid-column: 1/3;
    font-size: 12px;
    color: var(--sub);
  }
  .action {
    grid-column: 3;
    grid-row: 2;
  }
}
</style>
