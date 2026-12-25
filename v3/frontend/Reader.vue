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
  ChevronLeft,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  Download,
  Highlighter,
  Search,
} from "lucide-vue-next";
import { notify } from "./net";
const props = defineProps(["file", "marks", "selection", "live"]),
  emit = defineEmits(["select", "add"]);
let task,
  doc,
  render,
  observer,
  serial = 0;
const number = ref(1),
  count = ref(0),
  canvas = ref(),
  area = ref(),
  zoom = ref(1),
  err = ref(""),
  query = ref(""),
  pen = ref(false);
const visible = computed(() =>
  props.marks.filter((m) => m.page === number.value),
);
async function draw() {
  if (!doc || !props.live || !area.value?.clientWidth) return;
  const n = ++serial;
  try {
    const p = await doc.getPage(number.value);
    if (n !== serial || !canvas.value) return;
    render?.cancel();
    const w = Math.min(
      3200,
      Math.max(250, area.value.clientWidth - 34) * zoom.value,
    );
    const v = p.getViewport({
      scale: (w * 1.5) / p.getViewport({ scale: 1 }).width,
    });
    const el = canvas.value;
    el.width = v.width;
    el.height = v.height;
    el.style.width = w + "px";
    render = p.render({ canvasContext: el.getContext("2d"), viewport: v });
    await render.promise;
    area.value.scrollTop = 0;
    highlight();
  } catch (e) {
    if (e.name !== "RenderingCancelledException")
      err.value = "渲染失败，请下载原件";
  }
}
function highlight() {
  area.value
    ?.querySelector(".focused")
    ?.scrollIntoView({ block: "center", inline: "center" });
}
function jump(n) {
  if (!Number.isInteger(n) || n < 1 || n > count.value)
    return notify("页码超出原件范围");
  number.value = n;
}
function follow() {
  if (props.selection && doc) {
    jump(props.selection.page);
    nextTick(highlight);
  }
}
async function find() {
  const key = query.value.trim().toLowerCase();
  if (!key || !doc) return;
  for (let i = 1; i <= count.value; i++) {
    const n = ((number.value + i - 1) % count.value) + 1;
    const text = await (await doc.getPage(n)).getTextContent();
    if (
      text.items
        .map((t) => t.str)
        .join(" ")
        .toLowerCase()
        .includes(key)
    ) {
      number.value = n;
      return;
    }
  }
  notify("未找到可搜索的文字");
}
function annotate(e) {
  if (!pen.value) return;
  const box = canvas.value.getBoundingClientRect();
  const x = Math.max(0, Math.min(0.88, (e.clientX - box.left) / box.width)),
    y = Math.max(0, Math.min(0.96, (e.clientY - box.top) / box.height));
  const body = prompt("在第 " + number.value + " 页添加内部批注");
  if (body?.trim())
    emit("add", {
      file: props.file.id,
      page: number.value,
      rect: [x, y, 0.11, 0.033],
      body,
    });
  pen.value = false;
}
onMounted(async () => {
  try {
    const src = "/pdfjs/legacy/build/pdf.mjs";
    const pdf = await import(/* @vite-ignore */ src);
    pdf.GlobalWorkerOptions.workerSrc = "/pdfjs/legacy/build/pdf.worker.mjs";
    task = pdf.getDocument({
      url: "/api/files/" + props.file.id + "?inline=true",
      cMapUrl: "/pdfjs/cmaps/",
      cMapPacked: true,
      standardFontDataUrl: "/pdfjs/standard_fonts/",
      wasmUrl: "/pdfjs/wasm/",
      isEvalSupported: false,
    });
    doc = await task.promise;
    count.value = doc.numPages;
    observer = new ResizeObserver(draw);
    observer.observe(area.value);
    follow();
    draw();
  } catch {
    err.value = "预览失败，请下载原件。";
  }
});
watch([number, zoom], draw);
watch(() => props.selection, follow);
onBeforeUnmount(() => {
  observer?.disconnect();
  render?.cancel();
  task?.destroy();
});
</script>
<template>
  <div class="bar wrap sub readerTools">
    <button :disabled="number <= 1" @click="number--"><ChevronLeft /></button>
    <input
      type="number"
      aria-label="页码"
      :value="number"
      @change="jump(+$event.target.value)"
      min="1"
      :max="count"
    />
    / {{ count }}
    <button :disabled="number >= count" @click="number++">
      <ChevronRight />
    </button>
    <button @click="zoom = Math.max(0.6, zoom - 0.2)"><ZoomOut /></button
    ><button @click="zoom = Math.min(3, zoom + 0.2)"><ZoomIn /></button>
    <input
      class="grow"
      aria-label="查找原文"
      v-model="query"
      @keydown.enter="find"
      placeholder="查找原文"
    /><button @click="find"><Search /></button>
    <button
      title="点击原文添加手工批注"
      :class="{ active: pen }"
      @click="pen = !pen"
    >
      <Highlighter /></button
    ><a :href="'/api/files/' + file.id"><Download /></a>
  </div>
  <div class="pdf grow" ref="area">
    {{ err }}
    <div
      class="sheet"
      :style="{ cursor: pen ? 'crosshair' : '' }"
      @click="annotate"
    >
      <canvas ref="canvas" />
      <template v-for="m in visible"
        ><button
          v-for="[x, y, w, h] in m.rects"
          class="highlight"
          :class="{ focused: m.id === selection?.id }"
          :title="m.label"
          @click.stop="emit('select', m)"
          :style="{
            left: x * 100 + '%',
            top: y * 100 + '%',
            width: w * 100 + '%',
            height: h * 100 + '%',
          }"
      /></template>
    </div>
  </div>
</template>
