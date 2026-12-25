<script setup>
import {
  ref,
  computed,
  nextTick,
  onMounted,
  onBeforeUnmount,
  watch,
} from "vue";
import {
  BookOpen,
  FileText,
  Download,
  LockKeyhole,
  ArrowUpRight,
  SlidersHorizontal,
} from "lucide-vue-next";
import { generateHTML } from "@tiptap/vue-3";
import StarterKit from "@tiptap/starter-kit";
import { api, date, states, roles, ai, safe, notify } from "./net";
import Editor from "./Editor.vue";
import Selection from "./Selection.vue";
const props = defineProps(["me", "id", "live"]),
  emit = defineEmits(["read", "mark", "sent"]);
const s = ref(),
  reviewer = props.me.level < 2,
  admin = props.me.level === 1,
  composer = ref(),
  list = ref(),
  mode = ref("reply"),
  title = ref(""),
  busy = ref(false),
  note = ref(""),
  policy = ref(false),
  reset = ref(0),
  draftVersion = ref(null);
const locked = computed(() =>
  ["approved", "rejected", "archived"].includes(s.value?.state),
);
const job = computed(() => s.value?.jobs[0]);
const pending = computed(() =>
  ["running", "queued"].includes(job.value?.state),
);
const timeline = computed(() =>
  [
    ...(s.value?.posts || []),
    ...(s.value?.notes || []),
    ...(reviewer ? s.value?.jobs || [] : []),
  ].sort((a, b) => a.created - b.created),
);
const choices = reviewer
  ? {
      reply: "回复",
      questioned: "提出问题",
      approved: "允许投稿",
      rejected: "拒绝投稿",
      note: "内部留言",
    }
  : { reply: "回复", upload: "提交修订稿" };
function rich(body) {
  try {
    return generateHTML(body, [StarterKit.configure({ link: false })]);
  } catch {
    return "无法显示此消息";
  }
}
let timer,
  focus = "",
  token = crypto.randomUUID(),
  serial = 0;
async function load() {
  if (!props.id || !props.live || document.hidden) return;
  const n = ++serial,
    data = await api("thread/" + props.id);
  if (n !== serial || !props.live) return;
  const bottom =
    !s.value ||
    list.value?.scrollHeight -
      list.value?.scrollTop -
      list.value?.clientHeight <
      75;
  if (s.value && s.value.latest !== data.latest && composer.value?.dirty())
    draftVersion.value = s.value.latest;
  s.value = data;
  await nextTick();
  if (focus) locate();
  else if (bottom && list.value) list.value.scrollTop = list.value.scrollHeight;
  const stamp = Math.max(
    data.updated,
    data.jobs[0]?.updated || 0,
    ...(data.notes || []).map((x) => x.created),
  );
  if (stamp > last && props.live && !document.hidden) {
    await api("work/" + props.id + "/read", { stamp });
    last = stamp;
    emit("mark", props.id, stamp);
  }
}
let last = 0;
function locate() {
  const el = list.value?.querySelector('[data-post="' + focus + '"]');
  if (el) {
    el.scrollIntoView({ block: "center" });
    focus = "";
  }
}
onMounted(() => {
  safe(load);
  timer = setInterval(() => safe(load), 4500);
});
onBeforeUnmount(() => clearInterval(timer));
watch(
  () => props.live,
  (x) => {
    if (x) safe(load);
  },
);
function control(op) {
  if (
    ["retry", "cancel"].includes(op) &&
    !confirm(op === "retry" ? "使用当前配置创建新任务并计费？" : "取消此任务？")
  )
    return;
  safe(async () => {
    await api("control/" + job.value.id + "/" + op, {});
    await load();
  });
}
async function insert(text, num) {
  await load();
  if (num !== s.value.latest || locked.value)
    return notify("版本已变更或已结案，未引入旧版本内容");
  mode.value = "questioned";
  await nextTick();
  composer.value?.insert(text);
  notify("已引入公开草稿，尚未发送");
}
function send({ body, files }) {
  if (busy.value) return;
  if (draftVersion.value || mode.value === "note") return;
  const kind = props.id ? mode.value : "upload";
  if (kind === "upload" && !files.length) return notify("请先添加稿件");
  if (
    ["approved", "rejected", "questioned"].includes(kind) &&
    !confirm(
      "向 " +
        s.value.posts[0].author +
        " 发布「" +
        states[kind] +
        "」 · V" +
        s.value.latest +
        "，" +
        (kind === "questioned" ? "请确认公开内容。" : "发布后将结案。"),
    )
  )
    return;
  const f = new FormData();
  for (const [k, v] of Object.entries({
    kind,
    token,
    title: title.value || files[0]?.name || "",
    body: JSON.stringify(body),
    ...(props.id ? { id: props.id, version: s.value.latest } : {}),
  }))
    f.append(k, v);
  files.forEach((x) => f.append("files", x));
  busy.value = true;
  safe(async () => {
    const x = await api("submit", f);
    reset.value++;
    mode.value = "reply";
    title.value = "";
    token = crypto.randomUUID();
    if (props.id) {
      await load();
      if (list.value) list.value.scrollTop = list.value.scrollHeight;
    }
    emit("sent", x.id);
  }).finally(() => (busy.value = false));
}
function internal() {
  safe(async () => {
    await api("work/" + props.id + "/note", { body: note.value });
    note.value = "";
    await load();
  });
}
defineExpose({
  dirty: () => !!(note.value || title.value || composer.value?.dirty()),
  insert,
  focusPost: (x) => {
    focus = x;
    locate();
  },
});
</script>
<template>
  <div v-if="!id" class="grow scroll">
    <div class="page">
      <h1>新建投稿</h1>
      <input
        class="title"
        placeholder="稿件标题，留空使用文件原名"
        v-model.trim="title"
      /><Editor
        ref="composer"
        label="提交审查"
        placeholder="投稿说明（选填）"
        :busy="busy"
        @send="send"
      />
    </div>
  </div>
  <div v-else-if="s" class="conversation">
    <header class="bar">
      <strong class="grow">{{ s.title }}</strong><small>V{{ s.latest }}</small
      ><span class="tag" :class="s.state">{{ states[s.state] }}</span
      ><button v-if="admin" @click="policy = !policy">
        <SlidersHorizontal />审查配置
      </button>
    </header>
    <Selection
      v-if="policy"
      :thread="s"
      @done="
        policy = false;
        load();
      "
    />
    <div class="messages" ref="list">
      <article v-for="p in timeline" :data-post="p.id" :key="p.id">
        <template v-if="p.kind">
          <div class="bar">
            <span class="avatar">{{ p.author[0] }}</span><b>{{ p.author }}</b
            ><small
              >{{ roles[p.level] }} · {{ states[p.kind] }} · V{{
                p.version
              }}</small
            ><span class="grow" /><small>{{ date(p.created) }}</small>
          </div>
          <div class="content">
            <div class="rich" v-html="rich(p.body)" />
            <a v-for="f in p.files" class="file" :href="'/api/files/' + f.id"
              ><FileText />{{ f.name }}<Download
            /></a>
            <p
              v-if="
                !reviewer &&
                p.kind === 'upload' &&
                p.version === s.latest &&
                job
              "
            >
              <span class="tag" :class="job.state">{{ ai[job.state] }}</span>
              {{ job.error }}
            </p>
          </div>
        </template>
        <div v-else-if="p.state" class="panel reviewcard">
          <div class="bar wrap">
            <LockKeyhole /><b>内部审查 · V{{ p.num }}</b
            ><span class="tag" :class="p.state">{{
              p.paused
                ? "已暂停"
                : p.state === "done"
                  ? "报告已交付"
                  : ai[p.state]
            }}</span
            ><span class="grow" /><small>{{ date(p.created) }}</small>
          </div>
          <p>
            {{ p.model || "未配置接口" }} · {{ p.skill || "未配置 Skill" }} ·
            {{ p.engine || "执行器待确认" }} · {{ p.calls }} 次有效响应
          </p>
          <small v-if="p.requested"
            >请求 {{ p.requested }} → 返回 {{ p.returned || "未确认" }}</small
          >
          <span
            v-if="p.returned && p.requested !== p.returned"
            class="tag questioned"
            >返回型号与请求不同</span
          >
          <p v-if="p.summary">{{ p.summary }}</p>
          <small v-if="p.state === 'done'"
            >{{ p.mode === "enhanced" ? "增强展示" : "普通报告" }} ·
            {{
              p.coverage === "declared"
                ? "已提交规则明细"
                : p.coverage === "limited"
                  ? "规则覆盖有限"
                  : "规则覆盖未知"
            }}
            {{
              p.findings != null ? " · " + p.findings + " 项发现" : ""
            }}</small
          >
          <p v-if="p.error">{{ p.error }} {{ p.detail }}</p>
          <div class="bar wrap">
            <button class="primary" @click="emit('read', p.id)">
              <BookOpen />{{ p.state === "done" ? "查看报告" : "查看执行记录"
              }}<ArrowUpRight />
            </button>
            <template v-if="admin && p.id === job?.id && !locked"
              ><button v-if="p.state === 'failed'" @click="control('retry')">
                重试</button
              ><button
                v-if="p.state === 'running'"
                @click="control(p.paused ? 'resume' : 'pause')"
              >
                {{ p.paused ? "继续" : "暂停" }}</button
              ><button v-if="pending" @click="control('cancel')">
                取消
              </button></template
            >
          </div>
        </div>
        <div v-else class="reviewcard">
          <small
            ><LockKeyhole /> 内部留言 · {{ p.author }} ·
            {{ date(p.created) }}</small
          >{{ p.body }}
        </div>
      </article>
    </div>
    <div v-if="locked" class="closed">已结案 · {{ states[s.state] }}</div>
    <div v-else class="composer">
      <div class="bar choices wrap">
        <button
          v-for="(label, k) in choices"
          @click="mode = k"
          :class="{ active: mode === k }"
          :disabled="pending && !['reply', 'note'].includes(k)"
        >
          {{ label }}</button><small class="grow" style="text-align: right">{{
          mode === "note" ? "仅管理员可见" : "公开 · V" + s.latest
        }}</small>
      </div>
      <div v-if="mode === 'note'">
        <textarea
          rows="3"
          v-model="note"
          placeholder="内部留言，仅管理员可见"
        /><button @click="internal">发送内部留言</button>
      </div>
      <button v-if="draftVersion" @click="draftVersion = null">
        新版本已提交，确认将 V{{ draftVersion }} 草稿用于当前版本
      </button>
      <Editor
        v-show="mode !== 'note'"
        ref="composer"
        :key="reset"
        :label="mode === 'reply' ? '发送' : choices[mode]"
        :busy="busy || !!draftVersion"
        placeholder="撰写公开回复…"
        @send="send"
      />
    </div>
  </div>
</template>
