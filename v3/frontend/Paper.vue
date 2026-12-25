<script setup>
import {
  ref,
  computed,
  onMounted,
  onBeforeUnmount,
  watch,
  nextTick,
} from "vue";
import {
  ArrowLeft,
  BookOpen,
  Copy,
  Printer,
  Download,
  MessageSquareText,
  SlidersHorizontal,
} from "lucide-vue-next";
import MarkdownIt from "markdown-it";
import Reader from "./Reader.vue";
import Selection from "./Selection.vue";
import { api, ai, date, notify, safe } from "./net";
const props = defineProps(["id", "jobId", "me", "live"]),
  emit = defineEmits(["back", "quote"]);
const s = ref(),
  job = ref(),
  result = ref({}),
  tab = ref("report"),
  file = ref(),
  selection = ref(),
  q = ref(""),
  policy = ref(false),
  pick = ref({}),
  busy = ref(false),
  mobilePaper = ref(false),
  text = ref(),
  child = ref(),
  childLog = ref();
const md = new MarkdownIt({ html: false, breaks: true }).disable([
  "link",
  "image",
  "autolink",
]);
const card = computed(() => result.value.card || {}),
  paper = computed(() => card.value.paper);
const files = computed(
  () =>
    s.value?.posts
      .filter((p) => p.kind === "upload" && p.version === job.value?.num)
      .flatMap((p) => p.files) || [],
);
const marks = computed(() =>
  [
    ...(card.value.evidence || []).map((x) => ({
      ...x,
      attachment: card.value.attachment,
    })),
    ...(result.value.annotations || []).map((x) => ({ ...x, manual: true })),
  ].filter((x) => x.attachment === file.value?.id),
);
const report = computed(() => {
  let t = result.value.report || "";
  files.value.forEach((f, i) => {
    const alias =
      String(i + 1).padStart(2, "0") +
      "." +
      f.name.split(".").at(-1).toLowerCase();
    t = t.replaceAll(alias, () => f.name.replace(/[^\p{L}\p{N} ._-]/gu, "_"));
  });
  return md.render(t);
});
const events = computed(() => result.value.events || []),
  calls = computed(() => events.value.filter((x) => x.cli_completed));
const total = (k) =>
  calls.value.length && calls.value.every((x) => x[k] != null)
    ? calls.value.reduce((t, x) => t + x[k], 0).toLocaleString()
    : "未知";
let timer,
  serial = 0,
  first = true,
  token = crypto.randomUUID();
async function load() {
  if (!props.live || document.hidden) return;
  const n = ++serial;
  const [a, b] = await Promise.all([
    api("thread/" + props.id),
    api("run/" + props.jobId),
  ]);
  if (n !== serial) return;
  s.value = a;
  job.value = a.jobs.find((x) => x.id === props.jobId);
  result.value = b;
  if (first) {
    file.value =
      files.value.find((x) => x.id === card.value.attachment) ||
      files.value.find((x) => /\.pdf$/i.test(x.name)) ||
      files.value[0];
    if (!b.report) tab.value = "logs";
    first = false;
  }
}
onMounted(() => {
  safe(load);
  timer = setInterval(() => {
    if (
      !result.value.report ||
      result.value.follow?.some((x) => ["queued", "running"].includes(x.state))
    )
      safe(load);
  }, 4800);
});
onBeforeUnmount(() => clearInterval(timer));
watch(
  () => props.live,
  (x) => {
    if (x) safe(load);
  },
);
function request(op, extra = {}) {
  return api("work/" + props.id + "/" + op, { job: props.jobId, ...extra });
}
function run(op) {
  if (
    busy.value ||
    !confirm(
      (op === "ask" ? "发送追问" : "重新审查全文") +
        "将使用本域额度，原报告保留。继续？",
    )
  )
    return;
  busy.value = true;
  safe(async () => {
    await request(op, { token, question: q.value, ...pick.value });
    token = crypto.randomUUID();
    q.value = "";
    await load();
    if (op === "rerun") emit("back");
  }).finally(() => (busy.value = false));
}
function select(m) {
  selection.value = { ...m };
  tab.value = "issues";
  if (m.attachment) file.value = files.value.find((x) => x.id === m.attachment);
  else file.value = files.value.find((x) => x.id === card.value.attachment);
  mobilePaper.value = true;
  nextTick(() =>
    document
      .getElementById("e-" + props.jobId + "-" + m.id)
      ?.scrollIntoView({ block: "center" }),
  );
}
function annotate(v) {
  safe(async () => {
    await request("annotate", v);
    tab.value = "issues";
    await load();
  });
}
function unmark(x) {
  safe(async () => {
    await request("unmark", { id: x.id });
    await load();
  });
}
function quote(t) {
  if (!t) {
    const range = window.getSelection();
    if (
      !range?.rangeCount ||
      !text.value?.contains(range.getRangeAt(0).commonAncestorContainer)
    )
      return notify("请先选中报告段落");
    t = range.toString();
  }
  if (!t?.trim()) return notify("请选择需要引用的文字");
  emit("quote", props.id, t, job.value.num);
}
function ask(f) {
  q.value = [
    f.id,
    f.title,
    f.question,
    ...card.value.evidence
      .filter((x) => f.evidence_ids.includes(x.id))
      .map((x) => "第 " + x.page + " 页 " + x.label),
  ].join(" · ");
  tab.value = "agent";
}
function copy() {
  safe(async () => {
    await navigator.clipboard.writeText(text.value.innerText);
    notify("已复制");
  });
}
function print() {
  window.print();
}
function trace(i) {
  safe(async () => {
    child.value = i;
    childLog.value = await api("run/" + i);
  });
}
defineExpose({ dirty: () => !!q.value });
</script>
<template>
  <div v-if="job" class="grow column readerPage">
    <header class="bar">
      <button @click="emit('back')"><ArrowLeft />会话</button
      ><strong class="grow">{{ s.title }}</strong
      ><span class="tag"
        >V{{ job.num }}{{ s.latest !== job.num ? " · 旧版" : "" }}</span
      ><button class="mobile" @click="mobilePaper = !mobilePaper">
        {{ mobilePaper ? "报告" : "原件" }}
      </button>
    </header>
    <div class="work">
      <div class="column grow manuscript" :class="{ hideSmall: !mobilePaper }">
        <div class="bar sub">
          <BookOpen /><select
            class="grow"
            v-model="file"
            @change="selection = null"
          >
            <option v-for="f in files" :value="f">{{ f.name }}</option>
          </select>
        </div>
        <Reader
          v-if="file && /\.pdf$/i.test(file.name)"
          :key="file.id"
          :live="live"
          :file="file"
          :marks="marks"
          :selection="selection"
          @select="select"
          @add="annotate"
        />
        <a v-else-if="file" :href="'/api/files/' + file.id"
          >下载 {{ file.name }}</a
        >
      </div>
      <div class="review" :class="{ hideSmall: mobilePaper }">
        <div class="bar tabs">
          <button
            v-for="(label, k) in {
              report: '报告',
              issues: '问题与批注',
              agent: '智能体',
              logs: '执行记录',
            }"
            :class="{ active: tab === k }"
            @click="tab = k"
          >
            {{ label }}
          </button>
        </div>
        <template v-if="tab === 'report'">
          <div class="bar wrap sub" v-if="result.report">
            <button @click="quote()">引入选段</button
            ><button @click="copy"><Copy />复制</button
            ><button @click="print"><Printer />PDF</button
            ><a v-if="job.bundle" :href="'/api/bundle/' + job.id"
              ><Download />产物</a
            >
          </div>
          <div class="scroll grow report">
            <div v-if="paper" class="reviewcard">
              <h2>{{ paper.title }}</h2>
              <span v-for="a in paper.authors"
                >{{ a.name
                }}<sup>{{
                  a.affiliation_ids
                    .map(
                      (id) =>
                        paper.affiliations.findIndex((x) => x.id === id) + 1,
                    )
                    .join(",")
                }}</sup
                >　</span
              >
              <small v-for="(a, i) in paper.affiliations"
                >{{ i + 1 }}. {{ a.name }}</small
              >
              <details v-if="paper.abstract">
                <summary>原文摘要</summary>
                {{ paper.abstract }}
              </details>
              <small v-if="card.fields_to_check?.length"
                >待核实 {{ card.fields_to_check.join("、") }}</small
              >
            </div>
            <p v-if="!result.report">{{ ai[job.state] }} {{ job.detail }}</p>
            <div v-html="report" ref="text" /></div
        ></template>
        <div v-if="tab === 'issues'" class="scroll grow pad">
          <p v-for="w in card.warnings">{{ w }}</p>
          <p v-if="!card.findings" class="muted">
            Skill 未交付有效的结构化问题，规则覆盖未知。请查阅原报告。
          </p>
          <details v-if="card.rules">
            <summary>
              规则明细 · {{ card.rule_counts.verified }} /
              {{ card.rules.length }} 项自报已核验
            </summary>
            <p v-for="r in card.rules">
              {{ r.id }} · {{ r.status }} · {{ r.reason }}
            </p>
          </details>
          <div v-for="f in card.findings" class="reviewcard">
            <b>{{ f.id }} · {{ f.title }}</b>
            <p>{{ f.question }}</p>
            <div
              v-for="e in card.evidence.filter((x) =>
                f.evidence_ids.includes(x.id),
              )"
              :id="'e-' + jobId + '-' + e.id"
            >
              <button
                class="outline"
                :class="{ active: e.id === selection?.id }"
                @click="select(e)"
              >
                P{{ e.page }} · {{ e.label }}</button
              ><small>{{ e.quote }}</small>
            </div>
            <button @click="quote(f.question)">引入回复</button
            ><button v-if="me.level === 1" @click="ask(f)">追问此项</button>
          </div>
          <h3>手工批注</h3>
          <p v-if="!result.annotations?.length" class="muted">
            点击原件上方的荧光笔，在页面上标记位置。
          </p>
          <div
            v-for="x in result.annotations"
            class="bar"
            :id="'e-' + jobId + '-' + x.id"
          >
            <button @click="select(x)">P{{ x.page }} · {{ x.label }}</button
            ><button @click="unmark(x)">撤回本人批注</button>
          </div>
        </div>
        <div v-if="tab === 'agent'" class="scroll grow pad">
          <h2>内部追问</h2>
          <p>{{ job.model }} · {{ job.skill }} · V{{ job.num }}</p>
          <article v-for="f in result.follow">
            <b>{{ f.question }}</b>
            <div
              class="rich"
              v-html="md.render(f.answer || f.error || ai[f.state])"
            />
            <button @click="trace(f.id)">追问记录</button>
            <div v-if="child === f.id" v-for="e in childLog?.events">
              <small>{{ e.stage }} {{ e.returned }}</small>
            </div>
          </article>
          <template v-if="me.level === 1 && result.report">
            <textarea
              rows="4"
              placeholder="针对原报告或原文追问…"
              v-model.trim="q" /><small
              >计入 {{ me.space }} ·
              {{ pick.model ? "已指定单次配置" : "沿用原任务配置" }}</small
            >
            <div class="bar wrap">
              <button
                class="primary"
                :disabled="!q || busy"
                @click="run('ask')"
              >
                发送追问</button
              ><button @click="policy = !policy">选择组合</button
              ><button :disabled="busy" @click="run('rerun')">重新审查</button>
            </div>
            <Selection
              v-if="policy"
              :thread="s"
              :job="job"
              @change="
                (x) => {
                  pick = x;
                  policy = false;
                }
              "
          /></template>
        </div>
        <div v-if="tab === 'logs'" class="grow scroll log pad">
          <h2>
            {{ job.engine || "执行器待确认" }}
            {{ events.find((x) => x.cli_version)?.cli_version }} ·
            {{ job.protocol }}
          </h2>
          <p>{{ job.model }} · {{ job.skill }}</p>
          <p>请求型号　{{ job.requested }}</p>
          <p>返回型号　{{ job.returned || "未知" }}</p>
          <span
            class="tag"
            :class="job.returned === job.requested ? 'done' : 'questioned'"
            >{{
              !job.returned
                ? "未确认"
                : job.returned === job.requested
                  ? "型号一致"
                  : calls.every((e) => e.identity === "已配置别名")
                    ? "已配置别名"
                    : "型号存在差异"
            }}</span
          >
          <p>
            {{ calls.length }} 次有效响应 · 输入 {{ total("input_tokens") }} /
            输出 {{ total("output_tokens") }}
          </p>
          <small>用量与型号由服务商返回，未对账</small
          ><small class="hash" v-if="result.digest"
            >报告 SHA-256 {{ result.digest }}</small
          >
          <p v-if="job.detail">{{ job.detail }}</p>
          <div class="row" v-for="e in [...events].reverse()">
            <small>{{ date(e.created) }}</small>
            <div class="grow">
              {{ e.stage }} {{ e.http ? "HTTP " + e.http : "" }}
              {{ e.ms != null ? e.ms + " ms" : "" }}
              <small v-if="e.tool">退出码 {{ e.tool_exit ?? "未知" }}</small
              ><small v-if="e.returned"
                >{{ e.returned }} · {{ e.input_tokens ?? "?" }} /
                {{ e.output_tokens ?? "?" }}</small
              ><small v-if="e.call_id"
                >{{ e.call_id.slice(0, 10) }} {{ e.requested }}</small
              ><small v-if="e.package">Skill SHA-256 {{ e.package }}</small>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
