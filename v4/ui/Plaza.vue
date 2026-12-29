<script setup>
import { computed, ref, watch, onMounted, nextTick } from "vue";
import { ArrowDownToLine, ChevronRight, X } from "lucide-vue-next";
const props = defineProps({
  api: Function,
  items: Array,
  personal: Boolean,
  guest: Boolean,
  publish: Object,
});
const emit = defineEmits(["notify", "installed", "login", "use", "dismiss"]);
const names = { team: "团队", expert: "专家", skill: "Skill" };
const order = Object.keys(names);
const byType = (a, b) => order.indexOf(a.kind) - order.indexOf(b.kind);
const states = {
  pending: "待审核",
  public: "已公开",
  withdraw: "已撤回",
  reject: "未通过",
  ban: "已封禁",
};
const scope = ref(props.guest || props.personal ? "public" : "group"),
  kind = ref(""),
  query = ref("");
const entries = ref([]),
  error = ref(""),
  loading = ref(false),
  busy = ref(false);
const dlg = ref(),
  detail = ref(),
  agree = ref(false);
let seq = 0;
async function refresh() {
  const n = ++seq;
  entries.value = [];
  error.value = "";
  if (scope.value === "group") {
    loading.value = false;
    return;
  }
  loading.value = true;
  try {
    const result = await props.api(
      scope.value === "public" ? "plaza" : "plaza/manage",
    );
    if (n === seq) entries.value = result;
  } catch (e) {
    if (n === seq) error.value = e.message;
  } finally {
    if (n === seq) loading.value = false;
  }
}
watch(scope, refresh);
onMounted(() => (props.publish ? inspect(props.publish, true) : refresh()));
const matches = computed(() => {
  const list =
    scope.value === "group"
      ? (props.items || [])
          .filter((x) => x.shared && x.kind in names && x.source === "本域")
          .map((x) => ({ ...x, title: x.name, version: x.rev }))
          .sort(byType)
      : entries.value;
  return list.filter(
    (x) =>
      (!kind.value || x.kind === kind.value) &&
      x.title.toLowerCase().includes(query.value.trim().toLowerCase()),
  );
});
async function perform(fn) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
  } catch (e) {
    if (dlg.value?.open) dlg.value.close();
    emit("notify", e.message);
    emit("dismiss");
  } finally {
    busy.value = false;
  }
}
function inspect(x, preview = false) {
  perform(async () => {
    const a = preview
      ? await props.api("plaza/preview/" + x.id)
      : {
          body: await props.api(
            scope.value === "manage"
              ? "plaza/review/" + x.id
              : "plaza/" + x.id + "/download",
          ),
        };
    detail.value = { ...x, ...a, preview };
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
      await props.api("plaza/submit/" + x.id, {
        license: "CC0-1.0",
        digest: x.digest,
      });
      emit("notify", "已提交公开审核");
    } else if (action === "install") {
      if (props.guest) {
        dlg.value.close();
        emit("login", x.id);
        return;
      }
      const result = await props.api("plaza/" + x.id + "/install", {});
      emit("installed", x.kind, result.id);
    } else {
      await props.api("plaza/" + x.id + "/state", { action });
      emit("notify", "已更新发布状态");
    }
    dlg.value?.close();
    if (!x.preview && action !== "install") await refresh();
  });
}
async function resume(id) {
  scope.value = "public";
  await nextTick();
  await refresh();
  const x = entries.value.find((a) => a.id === id);
  if (x) inspect(x);
  else emit("notify", "该版本已不可用");
}
defineExpose({ resume });
</script>
<template>
  <section v-if="!publish" class="plaza">
    <div class="tabs subnav" v-if="!guest">
      <button
        v-if="!personal"
        @click="scope = 'group'"
        :class="{ current: scope === 'group' }"
      >
        本组
      </button>
      <button
        @click="scope = 'public'"
        :class="{ current: scope === 'public' }"
      >
        公开
      </button>
      <button
        @click="scope = 'manage'"
        :class="{ current: scope === 'manage' }"
      >
        发布管理
      </button>
    </div>
    <div class="row wrap section">
      <input
        v-model="query"
        type="search"
        class="compact"
        placeholder="搜索资源"
        aria-label="搜索资源"
      />
      <select v-model="kind" class="compact" aria-label="资源类型">
        <option value="">全部类型</option>
        <option v-for="(name, k) in names" :value="k">{{ name }}</option>
      </select>
    </div>
    <p v-if="loading" role="status">正在加载…</p>
    <p v-else-if="error" role="alert">
      {{ error }} <button @click="refresh">重试</button>
    </p>
    <p class="empty" v-else-if="!matches.length">
      {{
        query || kind
          ? "没有匹配的资源"
          : scope === "group"
            ? "本组还没有共享资源"
            : scope === "manage"
              ? "暂无发布记录"
              : "暂无已审核的公开资源"
      }}
    </p>
    <article v-for="x in matches" :key="x.id" class="assetrow">
      <div>
        <h3>{{ x.title }}</h3>
        <small
          >{{ names[x.kind] }} · v{{ x.version }} {{ states[x.state] }}</small
        >
      </div>
      <button v-if="scope === 'group'" @click="emit('use', x)">
        {{ x.kind === "team" ? "使用团队" : "在库中查看" }}
      </button>
      <button v-else class="text" @click="inspect(x)">
        {{
          scope === "manage" && !x.mine
            ? x.state === "pending"
              ? "审核"
              : x.flags
                ? "处理举报"
                : "管理版本"
            : "查看内容"
        }}<ChevronRight />
      </button>
    </article>
  </section>
  <dialog
    ref="dlg"
    aria-labelledby="package-title"
    @close="
      detail = null;
      emit('dismiss');
    "
  >
    <template v-if="detail">
      <div class="bar">
        <h2 id="package-title">
          {{ detail.preview ? "公开预览" : detail.title }}
        </h2>
        <button aria-label="关闭预览" class="text" @click="dlg.close()">
          <X />
        </button>
      </div>
      <p>
        {{ detail.body.resources.length }} 项资源 · {{ detail.body.license }}
      </p>
      <details
        v-for="(n, i) in detail.body.resources.slice().sort(byType)"
        :key="i"
        :open="i === 0"
      >
        <summary>
          {{ names[n.kind] }} · {{ n.name }} · v{{ n.revision }}
        </summary>
        <p v-if="n.spec.prompt || n.spec.role">
          {{ n.spec.prompt || n.spec.role }}
        </p>
        <p v-if="n.kind === 'team'">
          {{
            detail.body.resources[n.spec.host].name === "主持人"
              ? "主持人"
              : detail.body.resources[n.spec.host].name + " 主持"
          }}<br />专家　{{
            n.spec.experts.map((i) => detail.body.resources[i].name).join("、")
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
          scope === 'manage' &&
          !detail.mine &&
          ['public', 'withdraw'].includes(detail.state)
        "
        class="section"
      >
        <p v-for="reason in detail.body.reports">{{ reason }}</p>
        <button v-if="detail.flags" @click="submit('dismiss')">解除举报</button>
        <button class="danger" @click="ban">封禁版本</button>
      </div>
      <details>
        <summary>完整发布文件</summary>
        <pre>{{ JSON.stringify(detail.body, null, 2) }}</pre>
      </details>
      <template v-if="detail.preview">
        <label class="row"
          ><input type="checkbox" v-model="agree" />我有权将以上全部内容按 CC0
          公开。任何人均可下载和复用，已下载的副本无法收回。</label
        >
        <button
          class="primary"
          :disabled="!agree || busy"
          @click="submit('submit')"
        >
          提交审核
        </button>
      </template>
      <div v-else-if="scope === 'public'" class="row wrap section">
        <a class="row" :href="'/api/plaza/' + detail.id + '/download'" download
          ><ArrowDownToLine />下载 JSON</a
        >
        <button v-if="!guest" @click="submit('flag')">举报</button>
        <button class="primary" :disabled="busy" @click="submit('install')">
          {{ guest ? "登录后添加" : "添加到我的库" }}
        </button>
      </div>
      <div v-else class="row section">
        <button
          class="danger"
          v-if="detail.mine && ['pending', 'public'].includes(detail.state)"
          @click="submit('withdraw')"
        >
          撤回发布
        </button>
        <template v-if="!detail.mine && detail.state === 'pending'"
          ><button @click="submit('reject')">退回</button
          ><button class="primary" @click="submit('public')">
            审核通过并公开
          </button></template
        >
      </div>
    </template>
  </dialog>
</template>
<style scoped>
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
