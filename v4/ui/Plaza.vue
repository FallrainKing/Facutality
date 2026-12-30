<script setup>
import {
  computed,
  ref,
  watch,
  onMounted,
  onBeforeUnmount,
  nextTick,
} from "vue";
import {
  ArrowDownToLine,
  ChevronRight,
  X,
  Search,
  Check,
  Globe2,
  UsersRound,
  UserRound,
  Workflow,
  Building2,
  ArrowRight,
  CircleUserRound,
} from "lucide-vue-next";
const props = defineProps({
  api: Function,
  section: String,
  workspace: String,
  spaces: Array,
  jump: String,
  tasks: Number,
  level: Number,
  syncDesk: Function,
  items: Array,
  outgoing: Array,
  personal: Boolean,
  guest: Boolean,
  publish: Object,
});
const emit = defineEmits([
  "notify",
  "installed",
  "library",
  "login",
  "use",
  "revoke",
  "dismiss",
  "changed",
  "consumed",
  "republish",
]);
const names = { team: "团队", expert: "专家", skill: "Skill" };
const order = Object.keys(names);
const byType = (a, b) => order.indexOf(a.kind) - order.indexOf(b.kind);
const states = {
  pending: "待审核",
  superseded: "已更新",
  public: "已公开",
  withdraw: "已撤回",
  reject: "未通过",
  ban: "已封禁",
};
const icons = { team: UsersRound, expert: UserRound, skill: Workflow };
const scopes = {
  group: "本组",
  public: "公共",
  direct: "定向分享",
  external: "跨组",
  organization: "全组织",
};
const tab = ref(props.section || "browse"),
  category = ref(props.tasks ? "todo" : "mine"),
  reason = ref("");
const categories = computed(() => {
  const result = { mine: "我的发布" };
  if (
    props.tasks ||
    props.spaces.some((g) => g.level === 1) ||
    props.level === 0 ||
    entries.value.some((x) => !x.mine)
  ) {
    result.todo = "待我审核";
    result.processed = "我已处理";
  }
  if (props.level === 0) result.flags = "举报处理";
  return result;
});
const available = computed(() =>
  props.spaces.filter((g) => g.level === 1 || g.level === 2),
);
const group = computed(() =>
  available.value.find((g) => g.id === draft.value.gid),
);
const assigned = (x) =>
  x.mine
    ? "mine"
    : x.flags
      ? "flags"
      : x.state === "pending"
        ? "todo"
        : "processed";

const filters = ref({
  browse: { query: "", kinds: [], scopes: [] },
  manage: { query: "", kinds: [], scopes: [] },
});
const filter = computed(() => filters.value[tab.value]);
const filtered = computed(
  () =>
    !!(
      filter.value.query.trim() ||
      filter.value.kinds.length ||
      filter.value.scopes.length
    ),
);
function clearFilters() {
  filters.value[tab.value] = { query: "", kinds: [], scopes: [] };
}
function toggle(list, value) {
  const at = list.indexOf(value);
  if (at === -1) list.push(value);
  else list.splice(at, 1);
}
const chosenType = computed({
  get() {
    const selected = filter.value.kinds;
    return selected.length > 1 ? "multiple" : selected[0] || "";
  },
  set(kind) {
    filter.value.kinds = kind ? [kind] : [];
  },
});
const entries = ref([]),
  error = ref(""),
  groupError = ref(""),
  loading = ref(false),
  busy = ref(false);
const dlg = ref(),
  detail = ref(),
  agree = ref(false),
  editing = ref(false),
  draft = ref({}),
  dialogError = ref("");
let seq = 0;
async function refresh() {
  const n = ++seq;
  entries.value = [];
  error.value = groupError.value = "";
  loading.value = true;
  // Group grants and reviewed releases have separate visibility rules.
  const [catalog, releases] = await Promise.allSettled([
    props.syncDesk?.(),
    props.api(tab.value === "browse" ? "plaza" : "plaza/manage"),
  ]);
  if (n !== seq) return;
  if (catalog.status === "rejected") groupError.value = catalog.reason.message;
  if (releases.status === "rejected") error.value = releases.reason.message;
  else
    entries.value = releases.value.map((x) => ({
      ...x,
      scope: "public",
      publisher: x.publisher || "匿名发布者",
    }));
  loading.value = false;
}
let request;
watch(
  () => props.tasks,
  () => {
    if (
      tab.value === "manage" &&
      !props.publish &&
      !dlg.value?.open &&
      !busy.value
    )
      request = refresh();
  },
);
watch(
  tab,
  () => {
    request = refresh();
  },
  { flush: "sync" },
);
function onReturn() {
  if (!document.hidden && !loading.value && !dlg.value?.open && !busy.value)
    request = refresh();
}
onMounted(() => {
  if (props.publish) inspect(props.publish, true);
  else {
    request = refresh();
    if (props.jump)
      request.then(() => {
        const x = entries.value.find((x) => x.id === props.jump);
        emit("consumed");
        if (x) {
          category.value = assigned(x);
          inspect(x);
        } else emit("notify", "记录已变更或无权访问");
      });
    document.addEventListener("visibilitychange", onReturn);
  }
});
onBeforeUnmount(() =>
  document.removeEventListener("visibilitychange", onReturn),
);
const added = computed(
  () =>
    new Map(
      (props.items || [])
        .filter((x) => !x.shared && x.release_id)
        .map((x) => [x.release_id, x]),
    ),
);
function viewCopy() {
  const copy = added.value.get(detail.value.id);
  if (!copy) return;
  dlg.value.close();
  emit("library", copy);
}
const shared = computed(() =>
  props.guest || props.personal
    ? []
    : (props.items || [])
        .filter((x) => x.shared && order.includes(x.kind))
        .map((x) => ({
          ...x,
          title: x.name,
          scope:
            x.scope ||
            {
              本域: "group",
              跨域: "external",
              全组织: "organization",
              定向分享: "direct",
            }[x.source] ||
            "external",
          publisher: x.publisher || "共享成员",
        }))
        .sort(byType),
);
const scopeOptions = computed(() =>
  props.guest || props.personal || tab.value !== "browse"
    ? []
    : Object.keys(scopes).filter(
        (k) =>
          k === "group" ||
          k === "public" ||
          filter.value.scopes.includes(k) ||
          shared.value.some((x) => x.scope === k),
      ),
);
const matches = computed(() => {
  const { kinds, scopes: selected, query } = filter.value;
  if (loading.value) return [];
  const internal = groupError.value
    ? []
    : tab.value === "browse"
      ? shared.value
      : props.outgoing || [];
  const common = new Map(
    internal
      .filter((x) => x.scope === "group" && x.publicVersion)
      .map((x) => [x.publicVersion, x]),
  );
  const listedIds = new Set(entries.value.map((x) => x.id));
  const list =
    tab.value === "browse"
      ? [
          ...internal.filter(
            (x) => x.scope !== "group" || !listedIds.has(x.publicVersion),
          ),
          ...entries.value.map((x) => ({ ...x, alsoGroup: common.get(x.id) })),
        ]
      : [
          ...(category.value === "mine" ? internal : []),
          ...entries.value.filter((x) => assigned(x) === category.value),
        ];
  const q = query.trim().toLowerCase();
  return list.filter(
    (x) =>
      (!kinds.length || kinds.includes(x.kind)) &&
      (!selected.length ||
        selected.includes(x.scope) ||
        (x.alsoGroup && selected.includes("group"))) &&
      (!q ||
        [
          x.title,
          x.publisher,
          x.description,
          x.targetName,
          x.group_name,
          x.alsoGroup?.publisher,
        ].some((v) => v?.toLowerCase().includes(q))),
  );
});
function actionText(x) {
  if (x.scope !== "public")
    return x.kind === "team" ? "使用团队" : "在库中查看";
  if (tab.value !== "manage" || x.mine) return "查看内容";
  return x.state === "pending" ? "审核" : x.flags ? "处理举报" : "管理版本";
}
async function perform(fn) {
  if (busy.value) return;
  dialogError.value = "";
  busy.value = true;
  try {
    await fn();
  } catch (e) {
    if (dlg.value?.open) {
      dialogError.value = e.message;
      return;
    }
    emit("notify", e.message);
    emit("dismiss");
  } finally {
    busy.value = false;
  }
}
function inspect(x, preview = false) {
  perform(async () => {
    reason.value = "";
    draft.value = {
      publisher:
        x.previous?.publisher === "匿名发布者"
          ? ""
          : x.previous?.publisher || "",
      description: x.previous?.description || "",
      gid:
        x.previous?.gid ||
        available.value.find((g) => g.id === props.workspace)?.id ||
        (available.value.length === 1 ? available.value[0].id : ""),
    };
    editing.value = preview;
    detail.value = {
      ...x,
      preview,
      body: preview
        ? null
        : await props.api(
            tab.value === "manage"
              ? "plaza/review/" + x.id
              : "plaza/" + x.id + "/download",
          ),
    };
    agree.value = false;
    await nextTick();
    dlg.value?.showModal();
  });
}
watch(
  () => props.publish,
  (x) => {
    if (x) inspect(x, true);
  },
);
function prepare() {
  perform(async () => {
    const fields = {
      gid: draft.value.gid,
      publisher: draft.value.publisher.trim(),
      description: draft.value.description.trim(),
    };
    const a = await props.api("plaza/preview/" + detail.value.id, fields);
    detail.value = { ...detail.value, ...a, fields };
    agree.value = false;
    editing.value = false;
    await nextTick();
    dlg.value.scrollTop = 0;
    dlg.value.querySelector("summary")?.focus({ preventScroll: true });
  });
}
function ban() {
  if (confirm("封禁后不能再运行相关版本，确定继续？")) submit("ban");
}
function submit(action) {
  perform(async () => {
    const x = detail.value;
    if (action === "flag") {
      const reason = prompt("请说明需要复核的问题")?.trim();
      if (!reason) return;
      await props.api("plaza/" + x.id + "/flag", { reason });
      emit("notify", "已提交举报");
    } else if (action === "submit") {
      const released = await props.api("plaza/submit/" + x.id, {
        direct: x.direct,
        replace:
          x.previous?.mode === "legacy" && x.previous.state === "pending"
            ? x.previous.id
            : undefined,
        license: "CC0-1.0",
        digest: x.digest,
        ...x.fields,
      });
      emit(
        "notify",
        released.direct
          ? "已发布到公共广场，已通知本组成员"
          : "已提交本组管理员审核",
      );
    } else if (action === "install") {
      if (props.guest) {
        dlg.value.close();
        emit("login", x.id);
        return;
      }
      const result = await props.api("plaza/" + x.id + "/install", {});
      emit("installed", x.kind, result.id);
    } else {
      await props.api("plaza/" + x.id + "/state", {
        action,
        reason: reason.value.trim(),
      });
      emit("notify", "已更新发布状态");
    }
    emit("changed");
    dlg.value?.close();
    if (!x.preview && action !== "install") await refresh();
  });
}
async function resume(id) {
  tab.value = "browse";
  await request;
  if (error.value) return;
  const x = entries.value.find((a) => a.id === id);
  if (x) inspect(x);
  else emit("notify", "该版本已不可用");
}
defineExpose({ resume });
</script>
<template>
  <section v-if="!publish" class="plaza">
    <div v-if="tab === 'manage'" class="library-switch">
      <button
        v-for="(title, k) in categories"
        :class="{ current: category === k }"
        @click="category = k"
      >
        {{ title }}<span v-if="k === 'todo' && tasks">{{ tasks }}</span>
      </button>
    </div>
    <div class="filters">
      <div class="searches">
        <div class="find">
          <Search aria-hidden="true" /><input
            v-model="filter.query"
            type="search"
            placeholder="搜索名称、发布人或简介"
            aria-label="搜索资源"
          />
        </div>
        <select v-model="chosenType" aria-label="资源类型">
          <option value="">全部类型</option>
          <option v-if="filter.kinds.length > 1" value="multiple" disabled>
            已选 {{ filter.kinds.length }} 种
          </option>
          <option v-for="(name, k) in names" :key="k" :value="k">
            {{ name }}
          </option>
        </select>
      </div>
      <div class="facets">
        <div
          class="tags"
          v-if="scopeOptions.length"
          role="group"
          aria-label="公开范围"
        >
          <button
            v-for="k in scopeOptions"
            :key="k"
            :aria-pressed="filter.scopes.includes(k)"
            @click="toggle(filter.scopes, k)"
          >
            <Check v-if="filter.scopes.includes(k)" aria-hidden="true" />{{
              scopes[k]
            }}
          </button>
        </div>
        <div class="tags" role="group" aria-label="类型多选">
          <button
            v-for="(name, k) in names"
            :key="k"
            :aria-pressed="filter.kinds.includes(k)"
            @click="toggle(filter.kinds, k)"
          >
            <Check v-if="filter.kinds.includes(k)" aria-hidden="true" />{{
              name
            }}
          </button>
        </div>
        <button v-if="filtered" class="text" @click="clearFilters">重置</button>
      </div>
    </div>
    <p v-if="error || groupError" role="alert">
      {{
        groupError && error
          ? "资源"
          : groupError
            ? "组内分享"
            : tab === "browse"
              ? "公共资源"
              : "发布记录"
      }}加载失败，{{ groupError || error }}
      <button @click="refresh">重试</button>
    </p>
    <p class="count" role="status" aria-live="polite">
      {{
        loading
          ? "正在加载…"
          : matches.length + (tab === "browse" ? " 项资源" : " 条发布记录")
      }}
    </p>
    <div
      v-if="!matches.length && !loading && !error && !groupError"
      class="empty"
    >
      <p>
        {{
          filtered
            ? "没有匹配的资源"
            : tab === "manage"
              ? "暂无发布记录"
              : "暂无共享资源"
        }}
      </p>
      <button v-if="filtered" class="text" @click="clearFilters">
        清除筛选
      </button>
    </div>
    <div class="catalog">
      <article v-for="x in matches" :key="x.scope + x.id" class="resource">
        <div class="bar attrs">
          <span class="kind" :class="x.kind"
            ><component :is="icons[x.kind]" aria-hidden="true" />{{
              names[x.kind]
            }}</span
          >
          <span
            ><component
              :is="x.scope === 'public' ? Globe2 : Building2"
              aria-hidden="true"
            />{{ x.alsoGroup ? "本组 · 公共" : scopes[x.scope] }}</span
          >
        </div>
        <h3>{{ x.title }}</h3>
        <small v-if="x.group_name"
          >{{ x.group_name
          }}{{ x.mode === "direct" ? " · 管理员直发" : "" }}</small
        >
        <small v-if="x.reason">审核意见　{{ x.reason }}</small>
        <div class="byline">
          <CircleUserRound aria-hidden="true" /><span>{{ x.publisher }}</span>
        </div>
        <small v-if="x.targetName" class="recipient"
          >分享给 {{ x.targetName }}</small
        >
        <p class="abstract" :title="x.description">
          {{ x.description || "暂无简介" }}
        </p>
        <div class="bar foot">
          <small v-if="tab === 'manage'">{{
            (x.state === "pending" && x.mode === "legacy"
              ? "待本人确认"
              : states[x.state]) || "已分享"
          }}</small>
          <small v-else-if="x.scope !== 'public'">共享可用</small>
          <small v-else-if="!guest && groupError">入库状态未知</small>
          <small v-else-if="!guest && added.has(x.id)" class="added"
            ><Check aria-hidden="true" />已加入我的库</small
          >
          <button
            v-else-if="x.alsoGroup"
            class="text"
            @click="emit('library', x.alsoGroup)"
          >
            本组可用
          </button>
          <small v-else-if="!guest">未加入</small>
          <button
            v-if="tab === 'manage' && x.scope !== 'public'"
            class="text danger"
            @click="emit('revoke', x)"
            :aria-label="'撤销分享 · ' + x.title"
          >
            撤销分享
          </button>
          <button
            v-else
            class="text"
            :aria-label="actionText(x) + ' · ' + x.title"
            :disabled="busy"
            @click="x.scope === 'public' ? inspect(x) : emit('use', x)"
          >
            {{ actionText(x)
            }}<ArrowRight v-if="x.scope !== 'public'" /><ChevronRight v-else />
          </button>
        </div>
      </article>
    </div>
  </section>
  <dialog
    ref="dlg"
    aria-labelledby="package-title"
    @cancel="busy && $event.preventDefault()"
    @close="
      detail = null;
      emit('dismiss');
    "
  >
    <template v-if="detail">
      <div class="bar">
        <h2 id="package-title">
          {{
            editing
              ? "发布到公共广场"
              : detail.preview
                ? "公开预览"
                : detail.title
          }}
        </h2>
        <button
          aria-label="关闭预览"
          class="text"
          :disabled="busy"
          @click="dlg.close()"
        >
          <X />
        </button>
      </div>
      <form v-if="editing" @submit.prevent="prepare">
        <p>{{ names[detail.kind] }} · {{ detail.name }}</p>
        <label
          >提交课题组<select required v-model="draft.gid">
            <option disabled value="">选择课题组</option>
            <option v-for="g in available" :value="g.id">{{ g.name }}</option>
          </select></label
        >
        <p v-if="!available.length">请先加入一个课题组。</p>
        <p v-else-if="group">
          {{
            group.level === 1
              ? "管理员可直接发布，成功后通知本组成员。"
              : "由本组管理员审核，通过后公开。"
          }}
        </p>
        <label
          >公开署名<input
            v-model="draft.publisher"
            maxlength="60"
            placeholder="发布人或团队，留空则匿名"
        /></label>
        <label
          >资源简介<textarea
            v-model="draft.description"
            maxlength="200"
            placeholder="简要说明用途和适用场景，最多 200 字"
          />
        </label>
        <button class="primary" :disabled="busy">预览公开内容</button>
      </form>
      <template v-else>
        <p class="public-author">
          {{ detail.body.publisher || detail.publisher || "匿名发布者" }}
        </p>
        <p v-if="detail.body.description || detail.description">
          {{ detail.body.description || detail.description }}
        </p>
        <p>
          {{ detail.body.resources.length }} 项资源 · {{ detail.body.license }}
        </p>
        <details
          v-for="(n, i) in detail.body.resources.slice().sort(byType)"
          :key="i"
          :open="i === 0"
        >
          <summary>{{ names[n.kind] }} · {{ n.name }}</summary>
          <p v-if="n.spec.prompt || n.spec.role">
            {{ n.spec.prompt || n.spec.role }}
          </p>
          <p v-if="n.kind === 'team'">
            {{
              detail.body.resources[n.spec.host].name === "主持人"
                ? "主持人"
                : detail.body.resources[n.spec.host].name + " 主持"
            }}<br />专家　{{
              n.spec.experts
                .map((i) => detail.body.resources[i].name)
                .join("、")
            }}<br />最多 {{ n.spec.rounds }} 轮 · 并发 {{ n.spec.parallel }}
          </p>
          <p v-if="n.kind === 'expert'">
            Skill　{{
              n.spec.skills.map((i) => detail.body.resources[i].name).join("、")
            }}
          </p>
          <p v-for="m in n.spec.manifest?.plan">
            {{ m.label }} · {{ m.required ? "必查" : "可选" }}
          </p>
        </details>
        <div
          v-if="
            tab === 'manage' &&
            !detail.mine &&
            detail.flags &&
            ['public', 'withdraw'].includes(detail.state)
          "
          class="section"
        >
          <p v-for="reason in detail.body.reports">{{ reason }}</p>
          <button v-if="detail.flags" @click="submit('dismiss')">
            解除举报
          </button>
          <button class="danger" @click="ban">封禁版本</button>
        </div>
        <details>
          <summary>完整发布文件</summary>
          <pre>{{ JSON.stringify(detail.body, null, 2) }}</pre>
        </details>
        <template v-if="detail.preview">
          <p>
            {{ group?.name }} ·
            {{ detail.direct ? "直接发布并通知本组" : "提交审核" }} ·
            全部已登录成员可见
          </p>
          <label class="row"
            ><input type="checkbox" v-model="agree" />我有权将以上全部内容按 CC0
            公开。登录成员可下载和复用，已下载的副本无法收回。</label
          >
          <div class="row">
            <button
              :disabled="busy"
              @click="
                editing = true;
                dialogError = '';
              "
            >
              修改发布信息
            </button>
            <button
              class="primary"
              :disabled="!agree || busy"
              @click="submit('submit')"
            >
              {{ detail.direct ? "直接发布" : "提交审核" }}
            </button>
          </div>
        </template>
        <div v-else-if="tab === 'browse'" class="row wrap section">
          <a
            class="row"
            :href="'/api/plaza/' + detail.id + '/download'"
            download
            ><ArrowDownToLine />下载 JSON</a
          >
          <button v-if="!guest" @click="submit('flag')">举报</button>
          <button
            class="primary"
            v-if="!guest && !groupError && added.has(detail.id)"
            @click="viewCopy"
          >
            在库中查看
          </button>
          <button
            v-else
            class="primary"
            :disabled="busy"
            @click="submit('install')"
          >
            {{ guest ? "登录后添加" : "添加到我的库" }}
          </button>
        </div>
        <div v-else class="section">
          <p v-if="detail.reason">审核意见　{{ detail.reason }}</p>
          <button
            v-if="
              detail.mine &&
              (detail.state === 'reject' ||
                (detail.mode === 'legacy' && detail.state === 'pending'))
            "
            class="primary"
            @click="emit('republish', detail)"
          >
            {{
              detail.state === "pending" ? "确认课题组并重新预览" : "重新提交"
            }}
          </button>
          <button
            class="danger"
            v-if="detail.mine && ['pending', 'public'].includes(detail.state)"
            @click="submit('withdraw')"
          >
            撤回发布
          </button>
          <template v-if="!detail.mine && detail.state === 'pending'"
            ><label
              >审核意见<textarea
                v-model="reason"

                placeholder="退回时请填写修改建议"
              ></textarea></label
            ><button
              :disabled="!reason.trim() || busy"
              @click="submit('reject')"
            >
              退回</button
            ><button class="primary" @click="submit('public')">
              审核通过并公开
            </button></template
          >
        </div>
      </template>
      <p v-if="dialogError" role="alert">{{ dialogError }}</p>
    </template>
  </dialog>
</template>
<style scoped>
.plaza {
  container-type: inline-size;
}
.filters,
.searches,
.facets,
.tags,
.attrs span,
.byline {
  display: flex;
  align-items: center;
}
.filters {
  gap: 16px;
  flex-wrap: wrap;
  margin: 22px 0 16px;
}
.searches {
  flex: 1 1 320px;
  gap: 10px;
  max-width: 540px;
  min-width: 0;
}
.find {
  position: relative;
  flex: 1;
  min-width: 0;
}
.find svg {
  position: absolute;
  left: 12px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--sub);
  pointer-events: none;
}
.find input {
  padding-left: 38px;
  min-width: 0;
}
.find input::placeholder {
  color: var(--sub);
}
.searches select {
  width: auto;
  min-width: 112px;
}
.facets {
  flex-wrap: wrap;
  gap: 8px 16px;
}
.tags {
  gap: 6px;
  flex-wrap: wrap;
}
.tags + .tags {
  border-left: 1px solid var(--line);
  padding-left: 16px;
}
.tags button {
  background: var(--lite);
  color: var(--sub);
  font-size: 13px;
  padding: 6px 12px;
  border-radius: 30px;
  border-color: transparent;
  gap: 4px;
}
.tags button:hover {
  border-color: #bec9da;
  color: var(--ink);
}
.tags button[aria-pressed="true"] {
  background: #e9f1ff;
  color: var(--ac);
  border-color: #afc9f5;
}
.tags svg,
.attrs svg,
.byline svg,
.foot svg {
  width: 16px;
  height: 16px;
}
.count {
  font-size: 13px;
  color: var(--sub);
  margin: 0 0 12px;
}
.catalog {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 268px), 1fr));
  gap: 16px;
}
.resource {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 18px 20px 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow-wrap: anywhere;
}
.resource:hover,
.resource:focus-within {
  border-color: #abbcd2;
}
.attrs,
.byline {
  color: var(--sub);
  font-size: 13px;
}
.attrs span,
.byline {
  gap: 6px;
}
.kind {
  font-weight: 600;
}
.kind.team {
  color: var(--ac);
}
.kind.expert {
  color: #076854;
}
.kind.skill {
  color: #734c92;
}
.resource h3 {
  font-size: 18px;
  line-height: 1.4;
  margin: 16px 0 5px;
}
.byline span {
  overflow-wrap: anywhere;
  min-width: 0;
}
.abstract {
  margin: 14px 0 16px;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  overflow: hidden;
}
.foot {
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px solid var(--line);
}
.foot .added {
  color: #177151;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 550;
}
.foot button {
  margin-left: auto;
  gap: 4px;
  padding: 6px 0 6px 8px;
}
.public-author {
  color: var(--ink);
  font-weight: 550;
  margin-top: 16px;
}
.recipient {
  margin-top: 6px;
}
.foot .text.danger,
[role="alert"] {
  color: #97291d;
}
dialog form input,
dialog form textarea {
  margin-top: 6px;
}
@container (max-width: 760px) {
  .searches {
    flex-basis: 100%;
    max-width: none;
  }
  .filters {
    gap: 12px;
  }
}
@container (max-width: 490px) {
  .filters {
    margin-top: 16px;
  }
  .searches {
    gap: 8px;
  }
  .searches select {
    min-width: 0;
    padding-inline: 6px;
  }
  .find input {
    font-size: 13px;
    padding-right: 6px;
  }
  .tags {
    gap: 4px;
  }
  .tags button {
    padding-inline: 9px;
    min-height: 36px;
  }
  .facets {
    gap: 6px 12px;
  }
  .tags + .tags {
    padding-left: 0;
    border: 0;
  }
}
@media (pointer: coarse) {
  .tags button,
  .foot button {
    min-height: 40px;
  }
}

dialog {
  width: min(610px, 93vw);
  max-height: 85dvh;
  padding: 24px;
  border: 1px solid var(--line);
  border-radius: 12px;
  color: inherit;
}
dialog::backdrop {
  background: #12192752;
}
details {
  padding: 12px 0;
  border-top: 1px solid var(--line);
}
summary {
  font-weight: 550;
  cursor: pointer;
}
p,
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
label {
  margin: 16px 0;
}
input[type="checkbox"] {
  width: 18px;
  height: 18px;
  flex: none;
}
</style>
