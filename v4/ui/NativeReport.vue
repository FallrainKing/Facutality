<script setup>
import { computed, ref, shallowRef, watch } from "vue";
import { ArrowUpRight, Download, FileText, RefreshCw } from "lucide-vue-next";
import NativeRun from "./NativeRun.vue";
const props = defineProps({
  room: String,
  run: Object,
  api: Function,
  fmt: Function,
});
const emit = defineEmits(["locate"]);
const data = shallowRef(null);
const failure = ref("");
const busy = ref(false);
const view = ref("");
const filter = ref("");
const rule = ref("");
const current = ref("");
const scope = computed(
  () => "rooms/" + props.room + "/native/" + encodeURIComponent(props.run.id),
);
// The API returns relative archive paths. Keep each directory boundary and
// never treat a filename as a URL or render untrusted HTML in the application.
const files = computed(() =>
  (data.value?.files || []).filter(
    (name) =>
      typeof name === "string" &&
      name
        .split("/")
        .every(
          (part) =>
            part && part !== "." && part !== ".." && !part.includes("\\"),
        ),
  ),
);
const download = (file) =>
  "/api/" +
  scope.value +
  "/download/" +
  file.split("/").map(encodeURIComponent).join("/");
const html = computed(() => files.value.find((name) => /\.html?$/i.test(name)));
const finished = computed(() => ["partial", "done"].includes(props.run.state));
const states = {
  verified: "已核验",
  partial: "部分核验",
  blocked: "受阻",
  not_run: "未执行",
  not_applicable: "不适用",
};
const categories = {
  clarification: "待澄清",
  confirmed_error: "可证错误",
  risk: "高风险疑点",
  error: "可证错误",
  high_risk: "高风险疑点",
  concern: "高风险疑点",
};
let refresh = 0;
async function load() {
  const id = ++refresh;
  busy.value = true;
  try {
    const latest = await props.api(scope.value);
    if (id !== refresh) return;
    data.value = latest;
    failure.value = "";
  } catch (error) {
    if (id === refresh) failure.value = error.message;
  } finally {
    if (id === refresh) busy.value = false;
  }
}
watch(
  () =>
    [
      props.run.id,
      props.run.state,
      props.run.progress?.length,
      props.run.progress?.at(-1)?.ts,
      props.run.report_version,
      props.run.stage,
    ].join("/"),
  load,
  { immediate: true },
);
const items = computed(() => data.value?.findings || []);
// A user binding can duplicate the generated link for the same evidence label.
// Keep the user-defined caption. Never merge distinct evidence identifiers.
const fields = computed(() => {
  const rows = data.value?.fields || [];
  const generic = (x) => /^\/evidence\/[^/]+\/label$/.test(x.source);
  const key = (x) => JSON.stringify([x.evidence_ids, x.value]);
  const custom = new Set(rows.filter((x) => !generic(x)).map(key));
  return rows.filter((x) => !generic(x) || !custom.has(key(x)));
});
const rules = computed(() => data.value?.rules || []);
const counts = computed(() => {
  const out = Object.create(null);
  for (const r of rules.value) out[r.status] = (out[r.status] || 0) + 1;
  return out;
});
const selectedRules = computed(() =>
  rules.value.filter(
    (r) =>
      (!filter.value || r.status === filter.value) &&
      (!rule.value || r.id === rule.value),
  ),
);
const byId = computed(
  () => new Map((data.value?.evidence || []).map((e) => [e.id, e])),
);
// Associate each explicit evidence field with its finding(s) by ID. A
// title mapping replaces the heading link, never a repeated display value.
const sections = computed(() => {
  const entries = items.value.map((f) => ({
    key: "finding." + f.id,
    f,
    title: null,
    fields: [],
    refs: targets(f),
  }));
  const byFinding = new Map(entries.map((e) => [e.f.id, e]));
  const byEvidence = new Map();
  for (const entry of entries) {
    for (const ref of entry.refs) {
      if (!byEvidence.has(ref.id)) byEvidence.set(ref.id, []);
      byEvidence.get(ref.id).push(entry);
    }
  }
  const other = { key: "unattached", fields: [], refs: [] };
  for (const x of fields.value) {
    const parent = byFinding.get(x.finding_id);
    if (parent && /^\/findings\/[^/]+\/title$/.test(x.source)) {
      parent.title = x;
      continue;
    }
    if (
      !parent &&
      x.source?.startsWith("/evidence/") &&
      x.evidence_ids?.length === 1
    ) {
      const id = x.evidence_ids[0],
        matches = byEvidence.get(id);
      if (matches) {
        for (const entry of matches) {
          entry.fields.push(x);
          entry.refs = entry.refs.filter((ref) => ref.id !== id);
        }
        continue;
      }
    }
    (parent || other).fields.push(x);
  }
  if (other.fields.length) entries.push(other);
  return entries;
});
const ruleIds = computed(() => new Set(rules.value.map((r) => r.id)));
// Only explicit JSON references may initiate an anchor request. Neither the
// label, the Markdown body nor the field value is ever scanned for numbers.
function targets(source) {
  if (!Array.isArray(source.evidence_ids)) return [];
  return [...new Set(source.evidence_ids)]
    .map((id) => byId.value.get(id))
    .filter((e) => e && Number.isInteger(e.page) && e.page > 0);
}
function locate(source, label, id) {
  const evidence = targets(source);
  if (!evidence.length) return;
  current.value = id;
  emit("locate", {
    room: props.room,
    run: props.run.id,
    field: id,
    label,
    value: source.value,
    derivation: source.derivation,
    evidence,
  });
}
function inspect(code) {
  view.value = "rules";
  filter.value = "";
  rule.value = code;
}
const tabs = computed(() =>
  [
    [
      "issues",
      items.value.length ? "问题与证据" : "报告字段",
      items.value.length || fields.value.length,
    ],
    ["rules", "规则覆盖", rules.value.length],
    ["markdown", "原文报告", data.value?.markdown],
    ["files", "交付文件", files.value.length],
    ["receipt", "执行回执", true],
  ].filter(([, , enabled]) => enabled),
);
const active = computed(
  () => tabs.value.find(([key]) => key === view.value)?.[0] || tabs.value[0][0],
);
const receiptLabels = {
  exec: "执行脚本",
  list: "列出文件",
  read: "读取资料",
  write: "写入文件",
  view: "查看材料",
  fetch: "请求网页",
  delegate: "委派子任务",
  entry: "入口脚本",
  model: "调用模型",
  collect: "收集文件",
  network: "网络连接",
};
const receiptStatus = { done: "成功", failed: "失败", partial: "部分完成" };
const chosenTool = ref("");
const errorsOnly = ref(false);
const receipts = computed(() => data.value?.receipts || []);
// Transport events attest to establishing a connection, never to retrieving
// content. Count them separately from the tools that requested the connection.
const totals = computed(() => {
  let connections = 0,
    actions = 0,
    connected = 0,
    succeeded = 0;
  for (const r of receipts.value) {
    if (r.tool === "network") {
      connections++;
      if (r.status === "done" && r.code === 200) connected++;
    } else if (r.tool !== "model") {
      actions++;
      if (r.status === "done") succeeded++;
    }
  }
  return { connections, actions, connected, succeeded };
});
const delegates = computed(
  () =>
    new Map(
      receipts.value
        .filter((r) => r.tool === "delegate" && r.session && r.detail)
        .map((r) => [r.session, r.detail]),
    ),
);
const toolTypes = computed(() => [
  ...new Set(receipts.value.map((e) => e.tool)),
]);
const visibleReceipts = computed(() =>
  receipts.value
    .map((e, i) => ({ ...e, index: i }))
    .reverse()
    .filter(
      (e) =>
        (!chosenTool.value || chosenTool.value === e.tool) &&
        (!errorsOnly.value || e.status === "failed"),
    ),
);
function outcome(entry) {
  if (entry.tool === "network") {
    if (entry.status === "done" && entry.code === 200) return "隧道已建立";
    if (entry.status === "failed") return "连接失败";
    return "连接记录";
  }
  if (entry.tool === "fetch" && entry.status === "done") {
    return entry.bytes === 0
      ? "未取得内容"
      : entry.bytes > 0
        ? "已取回内容"
        : "请求完成";
  }
  return receiptStatus[entry.status] || entry.status;
}
const selectedStatuses = computed(() => ({
  ...states,
  ...Object.fromEntries(
    Object.keys(counts.value)
      .filter((s) => !Object.hasOwn(states, s))
      .map((s) => [s, s]),
  ),
}));
</script>
<template>
  <section class="native-report" :data-native-id="run.id">
    <div v-if="failure" class="row wrap hint" role="alert">
      {{ failure }}
      <button @click="load" :disabled="busy"><RefreshCw />重新读取</button>
    </div>
    <div v-else-if="busy && !data" class="hint" role="status">
      正在读取 Skill 记录…
    </div>
    <template v-if="data">
      <div class="native-head">
        <div>
          <h2>{{ data.paper?.title || run.skill }}</h2>
          <p>
            {{ run.actor }} · {{ data.paper?.title ? run.skill + " · " : ""
            }}{{ finished ? "Skill 生成的报告" : "Skill 执行记录" }}
          </p>
        </div>
        <div class="row wrap tools" v-if="files.length || finished">
          <a v-if="html" :href="download(html)" class="native-html" download
            ><FileText />下载 HTML</a
          >
          <a :href="download('all.zip')" class="native-download" download
            ><Download />全部文件 ZIP</a
          >
        </div>
      </div>
      <details v-if="data.summary?.length > 360" class="lead">
        <summary>展开执行摘要</summary>
        <div class="markdown" v-html="fmt(data.summary)" />
      </details>
      <p v-else-if="data.summary" class="lead">{{ data.summary }}</p>
      <div v-if="rules.length" class="counts">
        <strong>已核验 {{ counts.verified || 0 }} / {{ rules.length }}</strong>
        <span
          v-for="status in Object.keys(counts).filter((k) => k !== 'verified')"
          :key="status"
        >
          {{ selectedStatuses[status] }} {{ counts[status] }}
        </span>
      </div>
      <details v-if="data.limitations?.length" class="bounds">
        <summary>范围与限制 · {{ data.limitations.length }}</summary>
        <p v-for="line in data.limitations">{{ line }}</p>
      </details>
      <nav class="tools">
        <button
          v-for="[key, label] in tabs"
          :key="key"
          :data-view="key"
          :aria-pressed="active === key"
          @click="view = key"
        >
          {{ label }}
        </button>
      </nav>
      <section v-if="active === 'issues'">
        <article
          v-for="{ key, f, title, fields: linked, refs } in sections"
          :key="key"
        >
          <template v-if="f">
            <div class="row wrap">
              <small>{{ f.id }}</small>
              <span v-if="f.category" class="tag gray">{{
                categories[f.category] || f.category
              }}</span>
              <button
                v-for="code in (f.rule_ids || []).filter((s) => ruleIds.has(s))"
                :key="code"
                class="text"
                @click="inspect(code)"
              >
                {{ code }}
              </button>
            </div>
            <h3>
              <button
                v-if="targets(title || f).length"
                class="native-finding"
                :class="{ 'native-field': !!title, selected: current === key }"
                :data-finding-id="f.id"
                :data-field-id="title?.id"
                @click="locate(title || f, title?.label || f.title, key)"
              >
                {{ f.title }} <ArrowUpRight />
              </button>
              <template v-else>{{ f.title }}</template>
            </h3>
          </template>
          <h3 v-else-if="items.length">报告字段</h3>
          <dl class="field-grid" v-if="linked.length">
            <div v-for="x in linked" :key="x.id">
              <dt>
                {{ x.label
                }}<template v-if="targets(x).length === 1">
                  · 第 {{ targets(x)[0].page }} 页</template
                >
              </dt>
              <dd>
                <button
                  v-if="targets(x).length"
                  class="native-field"
                  :class="{ selected: current === key + '.' + x.id }"
                  :data-field-id="x.id"
                  @click="locate(x, x.label, key + '.' + x.id)"
                >
                  {{ x.value ?? x.label }} <ArrowUpRight />
                </button>
                <template v-else>{{ x.value }}</template>
                <small v-if="x.derivation">{{ x.derivation }}</small>
              </dd>
            </div>
          </dl>
          <p v-if="f" class="explain">{{ f.question }}</p>
          <div v-if="refs.length" class="refs row wrap">
            <button
              v-for="e in refs"
              :key="e.id"
              class="text"
              @click="
                locate({ evidence_ids: [e.id] }, e.label, 'evidence.' + e.id)
              "
            >
              第 {{ e.page }} 页 · {{ e.label || e.id }}
            </button>
          </div>
        </article>
      </section>
      <section v-else-if="active === 'rules'">
        <div class="bar tools rule-tools">
          <select
            class="compact"
            v-model="filter"
            aria-label="筛选核验状态"
            @change="rule = ''"
          >
            <option value="">全部状态</option>
            <option
              v-for="(name, key) in selectedStatuses"
              :key="key"
              :value="key"
            >
              {{ name }} · {{ counts[key] || 0 }}
            </option>
          </select>
          <button v-if="rule" class="text" @click="rule = ''">
            查看全部规则
          </button>
          <small>{{ selectedRules.length }} 项</small>
        </div>
        <div
          v-for="r in selectedRules"
          :key="r.id"
          class="native-rule"
          :data-rule-id="r.id"
        >
          <div class="row wrap">
            <span :class="['tag', r.status]">{{
              states[r.status] || r.status
            }}</span>
            <b>{{ r.id }} · {{ r.title }}</b>
            <small v-if="r.required">必查</small>
            <button
              v-if="targets(r).length"
              class="text"
              @click="locate(r, r.title, 'rule.' + r.id)"
            >
              {{ targets(r).length }} 处依据 <ArrowUpRight />
            </button>
          </div>
          <p>{{ r.reason }}</p>
        </div>
      </section>
      <section v-else-if="active === 'markdown'">
        <div class="row wrap tools" v-if="files.includes('report.md')">
          <a :href="download('report.md')" download><Download />下载原文 MD</a>
        </div>
        <div class="markdown" v-html="fmt(data.markdown)" />
      </section>
      <section v-else-if="active === 'files'" class="native-files">
        <small>{{ files.length }} 个文件</small>
        <a
          v-for="file in files"
          :key="file"
          class="native-file"
          :data-file="file"
          :href="download(file)"
          download
        >
          <FileText /><span>{{ file }}</span
          ><Download />
        </a>
      </section>
      <section v-else>
        <NativeRun
          :run="
            data.progress?.length > (run.progress?.length || 0)
              ? { ...run, progress: data.progress }
              : run
          "
          :expanded="!finished"
          v-if="!finished || run.progress?.length || data.progress?.length"
          class="receipt-run"
        />
        <div class="row wrap receipt-tools" v-if="receipts.length">
          <h3>工具回执</h3>
          <small>{{ visibleReceipts.length }} / {{ receipts.length }}</small>
          <small v-if="totals.actions"
            >动作成功 {{ totals.succeeded }} / {{ totals.actions }}</small
          >
          <small v-if="totals.connections"
            >连接建立 {{ totals.connected }} / {{ totals.connections }}</small
          >
          <div class="push" />
          <select class="compact" v-model="chosenTool" aria-label="筛选工具">
            <option value="">全部工具</option>
            <option v-for="name of toolTypes" :key="name" :value="name">
              {{ receiptLabels[name] || name }}
            </option>
          </select>
          <label class="check"
            ><input type="checkbox" v-model="errorsOnly" />仅失败</label
          >
        </div>
        <p class="empty" v-if="!visibleReceipts.length">
          {{ receipts.length ? "没有匹配的记录" : "暂无工具回执" }}
        </p>
        <div
          v-else
          class="receipt-history"
          :key="[chosenTool, errorsOnly].join(':')"
          role="region"
          tabindex="0"
          aria-label="工具回执记录"
        >
          <div
            v-for="entry in visibleReceipts"
            :key="entry.index"
            class="receipt"
            :data-tool="entry.tool"
            :data-state="entry.status"
          >
            <div class="row wrap">
              <b :title="entry.tool">{{
                receiptLabels[entry.tool] || entry.tool
              }}</b>
              <small v-if="entry.session && entry.tool !== 'delegate'">{{
                delegates.get(entry.session) || "子任务"
              }}</small>
              <span v-if="entry.host" class="host">{{ entry.host }}</span>
              <span :class="{ error: entry.status === 'failed' }">{{
                outcome(entry)
              }}</span>
              <div class="push" />
              <small v-if="entry.ts">{{
                new Date(entry.ts).toLocaleTimeString("zh-CN", {
                  hour12: false,
                })
              }}</small>
            </div>
            <p v-if="entry.detail && entry.tool !== 'network'">
              {{ entry.detail }}
            </p>
            <div class="row wrap">
              <small v-if="entry.code != null"
                >{{
                  entry.tool === "network"
                    ? "连接状态"
                    : entry.tool === "fetch" && entry.code >= 100
                      ? "HTTP"
                      : "返回码"
                }}
                {{ entry.code }}</small
              >
              <small v-if="entry.bytes != null"
                >{{
                  entry.tool === "network"
                    ? "传输"
                    : entry.tool === "fetch"
                      ? "正文"
                      : "输出"
                }}
                {{ Number(entry.bytes).toLocaleString("zh-CN") }} 字节</small
              >
              <small v-if="entry.elapsed_ms != null"
                >{{ entry.elapsed_ms }} ms</small
              >
            </div>
          </div>
        </div>
      </section>
    </template>
  </section>
</template>
<style scoped>
.native-report {
  margin-top: 19px;
  overflow-wrap: anywhere;
}
.native-head,
.counts,
.native-report a,
nav {
  display: flex;
  align-items: center;
  gap: 7px 17px;
  flex-wrap: wrap;
}
.native-head {
  justify-content: space-between;
}
.native-head p {
  font-size: 13px;
  color: var(--sub);
}
.lead {
  margin: 12px 0;
  font-size: 16px;
  color: var(--ink);
}
.native-report a {
  gap: 5px;
  font-size: 13px;
}
.native-report a:hover {
  text-decoration: underline;
}
.native-report svg {
  width: 16px;
  height: 16px;
}
.counts {
  font-size: 13px;
  color: var(--sub);
  margin: 15px 0 7px;
}
.counts strong {
  color: var(--ac);
}
.bounds {
  font-size: 13px;
  color: var(--sub);
  margin: 8px 0;
}
nav {
  padding-top: 10px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 17px;
}
nav button {
  padding: 8px 0;
  border: 0;
  border-bottom: 2px solid transparent;
  border-radius: 0;
  color: var(--sub);
}
nav button[aria-pressed="true"] {
  color: var(--ac);
  border-color: currentColor;
  font-weight: 600;
}
article {
  padding: 5px 0 18px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 18px;
}
h3 {
  font-size: 17px;
  margin: 7px 0;
}
.explain {
  white-space: pre-wrap;
  line-height: 1.9;
  color: var(--ink);
  margin: 13px 0;
}
.field-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr));
  gap: 14px 20px;
  margin: 15px 0 12px;
  padding: 14px 17px;
  background: #f5f8fc;
  border-radius: 8px;
}
dt {
  font-size: 13px;
  color: var(--sub);
}
dd {
  margin: 2px 0 0;
}
dd small {
  display: block;
}
.native-field,
.native-finding {
  display: inline;
  padding: 0;
  border: 0;
  border-radius: 0;
  text-align: left;
  color: var(--ac);
  font-weight: 600;
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.6;
  background: none;
}
.native-field:hover,
.native-finding:hover {
  text-decoration: underline;
}
.selected {
  background: #e3effc;
  outline: 3px solid #e3effc;
}
.native-field svg,
.native-finding svg {
  vertical-align: -2px;
}
.refs {
  gap: 3px 16px;
}
.refs button {
  text-align: left;
  white-space: normal;
  padding: 2px 0;
  font-size: 13px;
}
.rule-tools {
  justify-content: flex-start;
  margin-bottom: 9px;
}
.native-rule,
.receipt {
  border-bottom: 1px solid var(--line);
  padding: 15px 0;
}
.native-rule .text {
  padding: 0;
  margin-left: auto;
  font-size: 13px;
}
.tag.verified {
  background: #e6f5ed;
  color: #126545;
}
.tag.blocked,
.tag.partial {
  background: #fff1df;
  color: #925112;
}
.tag.not_run,
.tag.not_applicable {
  color: var(--sub);
}
.markdown {
  font-size: 15px;
  line-height: 1.85;
}
.native-files .native-file {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  padding: 14px 0;
  gap: 12px;
  font-size: 14px;
  border-bottom: 1px solid var(--line);
}
.receipt-tools {
  margin-top: 20px;
}
.receipt-tools .check {
  margin: 0;
}
.receipt-history {
  max-height: min(55dvh, 560px);
  overflow: auto;
  scrollbar-gutter: stable;
}
.receipt .host {
  color: var(--ink);
  background: none;
  font-family: ui-monospace, monospace;
}
.receipt .error {
  color: #ae2a36;
}
.receipt p {
  white-space: pre-wrap;
}
.receipt-run :deep(.native-open) {
  display: none;
}
@media (max-width: 500px) {
  nav {
    gap: 12px;
  }
  nav button {
    font-size: 13px;
  }
  .native-report {
    margin-top: 12px;
  }
}
@media print {
  .native-run,
  .tools {
    display: none;
  }
}
</style>
