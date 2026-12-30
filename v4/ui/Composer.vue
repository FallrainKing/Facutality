<script setup>
import {
  ref,
  computed,
  nextTick,
  watch,
  onBeforeUnmount,
  onMounted,
} from "vue";
import {
  Paperclip,
  ArrowUp,
  ChevronsUpDown,
  Cpu,
  Slash,
  AtSign,
  X,
  RefreshCw,
  FileText,
  Upload,
  Pause,
  Play,
  Square,
} from "lucide-vue-next";
const props = defineProps([
  "workspace",
  "room",
  "items",
  "busy",
  "defaultModel",
  "team",
  "tab",
]);
const emit = defineEmits(["send", "notify", "control"]);
const text = defineModel("text"),
  target = defineModel("target");
const box = ref(),
  picker = ref(),
  pop = ref(""),
  index = ref(0),
  needle = ref(""),
  over = ref(false),
  wrap = ref();
const picked = ref([]),
  files = ref([]),
  model = ref(""),
  mode = ref("say"),
  keep = ref(false);
const get = (k) => props.items.filter((x) => x.kind === k);
const item = (id) => props.items.find((x) => x.id === id);
const current = computed(() => item(model.value));
const resetModel = () => {
  model.value = props.room?.connection || props.defaultModel || "";
  keep.value = false;
};
watch(
  () => [props.room?.id, props.room?.connection, props.defaultModel].join(),
  resetModel,
  { immediate: true },
);
const actors = computed(() => props.room?.actors || []);
const person = computed(
  () => actors.value.find((a) => a.id === target.value) || item(target.value),
);
const action = computed(() =>
  mode.value === "say" && (picked.value.length || files.value.length)
    ? "check"
    : mode.value,
);
const labels = { say: "仅追问", check: "单次核查", supplement: "补查并修订" };
const methods = ["对照材料", "列出缺口"];
const options = computed(() => {
  let list = [];
  if (pop.value === "skill")
    list = [
      ...get("skill").map((x) => ({
        ...x,
        info: { 本域: "本组", 跨域: "跨组" }[x.source] || x.source || "个人",
      })),
      ...methods.map((name) => ({ id: name, name, info: "内置方法" })),
    ];
  if (pop.value === "model")
    list = get("model")
      .filter((m) => !m.invalid)
      .map((x) => ({
        ...x,
        info:
          (x.data.grant ? "共享" : "个人") +
          (x.data.vision ? " · 支持图片" : " · 文字"),
      }));
  if (pop.value === "mode")
    list = Object.entries(labels).map(([id, name]) => ({
      id,
      name,
      info: id === "supplement" ? "生成新版" : "保留原报告",
    }));
  if (pop.value === "expert")
    list = [
      ...actors.value.map((x) => ({ ...x, info: "当前团队" })),
      ...get("expert")
        .filter((x) => !actors.value.some((a) => a.id === x.id))
        .map((x) => ({ ...x, info: "临时参与 · " + (x.source || "个人") })),
    ];
  return list.filter((a) =>
    a.name.toLowerCase().includes(needle.value.toLowerCase()),
  );
});
let trigger = -1,
  replace = -1,
  history = [],
  cursor = -1;
function toggle(k) {
  pop.value = pop.value === k ? "" : k;
  trigger = -1;
  needle.value = "";
  index.value = 0;
  box.value.focus();
}
function typed(e) {
  const pos = e.target.selectionStart,
    m = e.target.value.slice(0, pos).match(/(?:^|\s)([/@])([^/@\s]*)$/);
  pop.value = m ? (m[1] === "/" ? "skill" : props.room ? "expert" : "") : "";
  needle.value = m?.[2] || "";
  index.value = 0;
  trigger = m ? pos - needle.value.length - 1 : -1;
  cursor = -1;
}
function choose(o) {
  if (!o) return;
  if (trigger >= 0)
    text.value =
      text.value.slice(0, trigger) + text.value.slice(box.value.selectionStart);
  if (pop.value === "model") model.value = o.id;
  if (pop.value === "expert") target.value = o.id;
  if (pop.value === "mode") mode.value = o.id;
  if (pop.value === "skill" && !picked.value.includes(o.id))
    picked.value.push(o.id);
  trigger = -1;
  pop.value = "";
  box.value.focus();
}
function keys(e) {
  if (e.isComposing || e.keyCode === 229) return;
  if (e.key === "Escape") {
    pop.value = "";
    return;
  }
  if (pop.value && ["Enter", "ArrowDown", "ArrowUp"].includes(e.key)) {
    e.preventDefault();
    const l = options.value.length;
    if (!l) return;
    if (e.key === "Enter") choose(options.value[index.value]);
    else {
      index.value = (index.value + (e.key === "ArrowUp" ? -1 : 1) + l) % l;
      nextTick(() =>
        wrap.value?.querySelector(".hot")?.scrollIntoView({ block: "nearest" }),
      );
    }
  } else if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    send();
  } else if (e.key === "ArrowUp" && (!text.value || cursor >= 0)) {
    e.preventDefault();
    if (!history.length)
      history = (props.room?.events || [])
        .filter((e) => ["question", "goal"].includes(e.kind))
        .reverse()
        .map((e) => e.body.replace(/^@\S+\s/, ""));
    cursor = Math.min(cursor + 1, history.length - 1);
    text.value = history[cursor] || "";
  }
}
function remove(i) {
  const f = files.value.splice(i, 1)[0];
  if (f?.url) URL.revokeObjectURL(f.url);
}
function pick(i) {
  replace = i;
  picker.value.multiple = i < 0;
  picker.value.click();
}
function add(list, at = -1) {
  for (const f of list) {
    if (
      !/\.(pdf|txt|md|csv|docx|pptx|xlsx|png|jpe?g|webp)$/i.test(f.name) ||
      !f.size ||
      f.size > 30000000
    ) {
      emit("notify", "请使用支持的格式，单文件最大 30 MB");
      continue;
    }
    let img = /\.(png|jpe?g|webp)$/i.test(f.name);
    if (img && f.size > 8000000) {
      emit("notify", "图片最大 8 MB");
      continue;
    }
    if (files.value.length >= 8 && at < 0)
      return emit("notify", "单次最多 8 份材料");
    const a = { file: f, url: img ? URL.createObjectURL(f) : "" };
    if (at >= 0) {
      remove(at);
      files.value.splice(at, 0, a);
      break;
    }
    files.value.push(a);
  }
  pop.value = "";
  box.value.focus();
}
function drop(e) {
  if (props.tab && props.tab !== "room") return;
  e.preventDefault();
  over.value = false;
  add(e.dataTransfer.files);
}
function drag(e) {
  if (props.tab && props.tab !== "room") return;
  e.preventDefault();
  over.value = true;
}
function outside(e) {
  if (!wrap.value?.contains(e.target)) pop.value = "";
}
function paste(e) {
  if (e.clipboardData.files.length) {
    e.preventDefault();
    add(e.clipboardData.files);
  }
}
onMounted(() => {
  window.addEventListener("dragover", drag);
  window.addEventListener("drop", drop);
  window.addEventListener("pointerdown", outside);
});
onBeforeUnmount(() => {
  window.removeEventListener("dragover", drag);
  window.removeEventListener("drop", drop);
  window.removeEventListener("pointerdown", outside);
  while (files.value.length) remove(0);
});
const size = computed(() => Array.from(text.value || "").length);
const ready = computed(
  () =>
    size.value <= 131072 && !props.busy &&
    props.room?.status !== "answering" &&
    !!(text.value.trim() || files.value.length || picked.value.length),
);
function send() {
  if (!ready.value) return;
  if (!current.value || current.value.invalid)
    return emit("notify", "请选择可用模型");
  if (files.value.some((f) => f.url) && !current.value.data.vision)
    return emit("notify", "当前模型不能读图，请切换视觉模型");
  let body =
    text.value.trim() ||
    (props.room
      ? "请核查所选材料并给出依据。"
      : "全面审查附件，提供依据、分歧与建议。");
  if (picked.value.includes("对照材料"))
    body += "\n请对照材料列出一致和冲突之处，并标注原文。";
  if (picked.value.includes("列出缺口"))
    body += "\n请列出未核实事项和缺少的材料。";
  if (Array.from(body).length > 131072) return emit("notify","加入所选方法后超过 131,072 字，请分段发送");
  const payload = {
    op: action.value,
    text: body,
    target: target.value,
    skills: picked.value.filter((k) => !methods.includes(k)),
    connection: model.value,
    keep: keep.value,
  };
  emit(
    "send",
    payload,
    files.value.map((f) => f.file),
    () => {
      history = [body, ...history];
      cursor = -1;
      text.value = "";
      target.value = "";
      picked.value = [];
      pop.value = "";
      mode.value = "say";
      while (files.value.length) remove(0);
      resetModel();
    },
  );
}
</script>
<template>
  <div
    ref="wrap"
    class="compose42"
    :class="{ opening: !room, dragging: over }"
    @dragleave="over = false"
  >
    <button type="button" v-if="!room" class="drop42" @click="pick(-1)">
      <Upload />拖入文件或点击上传 <small>PDF、Office、表格、文本、图片</small>
    </button>
    <div class="edit42">
      <div
        v-if="pop"
        class="menu42"
        :class="{ right: pop === 'model' || pop === 'mode' }"
      >
        <small>{{
          {
            model: "本次模型",
            expert: "指定专家",
            skill: "技能与方法",
            mode: "回复方式",
          }[pop]
        }}</small>
        <button
          v-for="(o, i) in options"
          :key="o.id"
          type="button"
          :class="{ hot: index === i }"
          @mouseenter="index = i"
          @mousedown.prevent
          @click="choose(o)"
        >
          {{ o.name
          }}<small>{{
            pop === "skill" && picked.includes(o.id) ? "已选" : o.info
          }}</small>
        </button>
        <small v-if="!options.length">暂无匹配</small>
        <label class="check" v-if="room && pop === 'model'"
          ><input type="checkbox" v-model="keep" />设为本会话默认</label
        >
      </div>
      <div class="row wrap selections">
        <button type="button" v-if="target" @click="target = ''">
          @{{ person?.name || "专家失效" }} <X />
        </button>
        <button
          type="button"
          v-for="id in picked"
          @click="picked = picked.filter((k) => k !== id)"
        >
          / {{ item(id)?.name || id }} <X />
        </button>
        <div class="row attached" v-for="(x, i) of files">
          <img v-if="x.url" :src="x.url" /><FileText v-else /><small>{{
            x.file.name
          }}</small
          ><button type="button" title="替换附件" @click="pick(i)">
            <RefreshCw /></button
          ><button type="button" title="移除附件" @click="remove(i)">
            <X />
          </button>
        </div>
      </div>
      <small v-if="size>4096" :class="{danger:size>131072}">{{ size.toLocaleString() }} / 131,072 字{{ size>131072 ? "，请分段发送" : "" }}</small>
      <small v-if="room && ['running','paused'].includes(room.status)">{{ room.events.some(e=>e.kind==='summary.start') ? '报告生成后答复' : room.events.some(e=>e.kind==='discussion.open') ? '排入讨论队列' : '独审交齐后答复' }}</small>
      <textarea
        rows="2"
        ref="box"
        :aria-label="room ? '会话消息' : '审查目标'"
        v-model="text"
        @keydown="keys"
        @input="typed"
        @paste="paste"
        :placeholder="
          room
            ? '输入消息，/ 技能，@ 专家，↑ 历史'
            : '输入目标，留空则全面审查附件'
        "
      ></textarea>
      <input
        type="file"
        hidden
        ref="picker"
        @change="
          add($event.target.files, replace);
          $event.target.value = '';
        "
      />
      <div class="row wrap tools42">
        <button type="button" title="添加材料" @click="pick(-1)">
          <Paperclip />
        </button>
        <button type="button" title="技能与方法" @click="toggle('skill')">
          <Slash />
        </button>
        <button
          type="button"
          v-if="room"
          title="指定专家"
          @click="toggle('expert')"
        >
          <AtSign />
        </button>
        <div class="push" />
        <template v-if="room && !room.version">
          <button
            type="button"
            title="暂停或继续"
            @click="
              emit('control', room.status === 'paused' ? 'resume' : 'pause')
            "
          >
            <Play v-if="room.status === 'paused'" /><Pause v-else />
          </button>
          <button type="button" title="停止" @click="emit('control', 'stop')">
            <Square /></button
        ></template>
        <button type="button" v-if="room?.version" @click="toggle('mode')">
          {{ labels[action] }} <ChevronsUpDown />
        </button>
        <button type="button" @click="toggle('model')">
          <Cpu /><span class="truncate">{{ current?.name || "选择模型" }}</span
          ><ChevronsUpDown />
        </button>
        <button
          type="button"
          class="primary send42"
          :disabled="!ready"
          title="发送"
          @click="send"
        >
          <ArrowUp />{{ room ? "" : "开始会议" }}
        </button>
      </div>
    </div>
    <small v-if="!room && workspace" class="owner"
      >{{ workspace
      }}{{
        current ? (current.data.grant ? " · 共享方付费" : " · 自有连接") : ""
      }}</small
    >
  </div>
</template>
<style scoped>
.owner {
  display: block;
  margin-top: 10px;
  text-align: right;
}
.compose42 {
  margin: 10px auto 18px;
  position: relative;
}
.compose42:not(.opening) {
  width: min(var(--chat-max), 100% - 2 * var(--chat-gutter));
}
.compose42 .selections {
  max-height: min(100px, 12dvh);
  overflow-y: auto;
}
.selections > button {
  white-space: normal;
  overflow-wrap: anywhere;
}
.compose42:not(.opening) textarea {
  max-height: 25dvh;
}
.opening {
  margin: 18px 0;
}
.edit42 {
  border: 1px solid #c8ced6;
  border-radius: 13px;
  background: white;
  padding: 10px 12px;

  position: relative;
}
.edit42:focus-within,
.dragging .edit42 {
  border-color: #6194e6;
  outline: 1px solid var(--ac);
}
.compose42 textarea {
  resize: vertical;
  padding: 6px;
  border: none;
  box-shadow: none;
  outline: none;
  min-height: 48px;
  font-size: 16px;
  width: 100%;
}
.compose42 button {
  padding: 6px;
  border: none;
  color: var(--sub);
  max-width: 100%;
}
.tools42 {
  gap: 4px;
}
.tools42 .truncate {
  max-width: 164px;
}
.tools42 button svg {
  width: 17px;
}
.compose42 .send42 {
  border-radius: 23px;
  height: 38px;
  min-width: 38px;
  background: var(--ink);
  color: white;
}
.opening .send42 {
  background: var(--ink);
  padding: 0 17px;
}
.compose42 input[hidden] {
  display: none;
}
.attached {
  border: 1px solid #dce6f3;
  border-radius: 9px;
  padding: 4px;
  max-width: 100%;
  gap: 3px;
}
.attached small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 160px;
}
.attached img {
  height: 41px;
  width: 46px;
  object-fit: cover;
  border-radius: 6px;
}
.attached svg {
  width: 15px;
}
.compose42 .drop42 {
  width: 100%;
  border: 1px dashed #b4cbea;
  background: #f8f9fa;
  padding: 22px;
  flex-wrap: wrap;
  white-space: normal;
  color: var(--ac);
  margin-bottom: 16px;
}
.dragging .drop42 {
  background: #dfedff;
}
.menu42 {
  position: absolute;
  z-index: 10;
  bottom: calc(100% + 7px);
  left: 0;
  width: min(420px, 100%);
  max-height: min(320px, 40vh);
  overflow: auto;
  box-shadow: 0 6px 20px #0002;
  padding: 9px;
  background: white;
  border: 1px solid #dfe7f3;
  border-radius: 15px;
}
.menu42.right {
  right: 0;
  left: auto;
}
.menu42 button {
  width: 100%;
  justify-content: space-between;
  white-space: normal;
  text-align: left;
}
.menu42 .hot {
  background: #eef5ff;
  color: var(--ac);
}
.menu42 small {
  font-size: 12px;
  padding: 2px 5px;
}
.menu42 .check {
  margin: 6px;
}
.compose42 .send42:disabled {
  opacity: 0.38;
}
@container (max-width: 550px) {
  .compose42:not(.opening) {
    margin-block: 6px 10px;
  }
  .tools42 {
    gap: 2px;
  }
  .tools42 .truncate {
    max-width: clamp(64px, 100cqw - 322px, 140px);
  }
  .tools42 button {
    padding: 4px;
    font-size: 12px;
    gap: 3px;
  }
  .edit42 {
    padding: 8px;
  }
}
@media (max-width: 700px) {
  .opening {
    margin: 6px;
  }
  .tools42 {
    gap: 1px;
  }
  .tools42 .truncate {
    max-width: 95px;
  }
  .compose42 button {
    padding: 4px;
    font-size: 12px;
    gap: 3px;
  }
  .tools42 button svg {
    width: 15px;
  }
  .edit42 {
    padding: 8px;
  }
  .menu42 {
    max-height: 34vh;
  }
}
</style>
