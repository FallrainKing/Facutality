<script setup>
import { ref, watch, onBeforeUnmount, onMounted } from "vue";
const p = defineProps([
  "page",
  "pdf",
  "width",
  "near",
  "mode",
  "marks",
  "current",
  "thumb",
  "query",
  "canAsk",
]);
const emit = defineEmits(["add", "select", "quote", "ask"]);
const root = ref(),
  layer = ref(),
  canvas = ref(),
  err = ref(false),
  range = ref(),
  drag = ref();
let seq = 0,
  render,
  layout,
  start;
const base = p.page.getViewport({ scale: 1 });
function stop() {
  seq++;
  render?.cancel();
  layout?.cancel();
  render = layout = null;
}
async function draw() {
  stop();
  if (!p.near || !canvas.value) return;
  const n = seq,
    v = p.page.getViewport({ scale: p.width / base.width });
  const d = p.thumb
    ? 1
    : Math.min(
        2,
        Math.max(1.4, devicePixelRatio),
        Math.sqrt(10000000 / (v.width * v.height)),
      );
  const c = canvas.value;
  c.width = Math.round(d * v.width);
  c.height = Math.round(d * v.height);
  err.value = false;
  try {
    render = p.page.render({
      canvasContext: c.getContext("2d"),
      viewport: v,
      transform: [d, 0, 0, d, 0, 0],
    });
    await render.promise;
    if (p.thumb || seq !== n || !layer.value) return;
    const el = layer.value;
    el.replaceChildren();
    el.style.setProperty(
      "--total-scale-factor",
      v.scale * base.userUnit || v.scale,
    );
    layout = new p.pdf.TextLayer({
      container: el,
      viewport: v,
      textContentSource: p.page.streamTextContent(),
    });
    await layout.render();
    if (n === seq) paintSearch();
  } catch (e) {
    if (n === seq) err.value = true;
  }
}
function paintSearch() {
  const spans = [
    ...(layer.value?.querySelectorAll("span[role=presentation]") || []),
  ];
  let x = 0;
  const all = spans
    .map((s) => s.textContent)
    .join("")
    .toLowerCase();
  const key = p.query?.toLowerCase() || "";
  const intervals = [];
  if (key)
    for (let i = all.indexOf(key); i >= 0; i = all.indexOf(key, i + key.length))
      intervals.push([i, i + key.length]);
  for (const s of spans) {
    const end = x + s.textContent.length;
    s.classList.toggle(
      "found",
      intervals.some(([a, b]) => b > x && a < end),
    );
    x = end;
  }
}
watch(() => p.query, paintSearch);
watch(
  () => [p.near, p.width],
  () => {
    range.value = null;
    draw();
  },
  { flush: "post" },
);
onMounted(draw);
onBeforeUnmount(stop);
function rectStyle([x, y, w, h]) {
  return {
    left: x * 100 + "%",
    top: y * 100 + "%",
    width: w * 100 + "%",
    height: h * 100 + "%",
  };
}
function clamp(x) {
  return Math.max(0, Math.min(1, x));
}
function pos(e) {
  const b = root.value.getBoundingClientRect();
  return [
    clamp((e.clientX - b.left) / b.width),
    clamp((e.clientY - b.top) / b.height),
  ];
}
function down(e) {
  range.value = null;
  if (!p.mode || p.thumb || e.button !== 0) return;
  e.preventDefault();
  root.value.setPointerCapture(e.pointerId);
  start = pos(e);
  drag.value = null;
}
function move(e) {
  if (!start) return;
  const [x, y] = pos(e),
    [a, b] = start;
  drag.value = [
    Math.min(x, a),
    Math.min(y, b),
    Math.abs(x - a),
    Math.abs(y - b),
  ];
}
function add(rects, quote = "") {
  emit("add", { page: p.page.pageNumber, rects, quote });
  range.value = null;
}
function up(e) {
  if (p.thumb) return;
  if (!start) {
    setTimeout(selectText, 0);
    return;
  }
  move(e);
  const [x, y] = start,
    r = drag.value;
  drag.value = null;
  start = null;
  if (r[2] > 0.003 && r[3] > 0.003) add([r]);
  else
    add([
      [
        Math.min(0.986, Math.max(0, x - 0.007)),
        Math.min(0.99, Math.max(0, y - 0.005)),
        0.014,
        0.01,
      ],
    ]);
}
function selectText() {
  if (!root.value || p.mode) return;
  const sel = window.getSelection();
  if (!sel?.rangeCount || sel.isCollapsed) return;
  const r = sel.getRangeAt(0);
  if (!layer.value?.contains(r.commonAncestorContainer)) return;
  const b = root.value.getBoundingClientRect(),
    rects = [];
  for (const m of r.getClientRects()) {
    const x = clamp((m.left - b.left) / b.width),
      y = clamp((m.top - b.top) / b.height);
    const w = clamp((m.right - b.left) / b.width) - x,
      h = clamp((m.bottom - b.top) / b.height) - y;
    if (w * b.width > 1 && h * b.height > 1) rects.push([x, y, w, h]);
  }
  if (rects.length && sel.toString().trim())
    range.value = { rects, quote: sel.toString().trim() };
}
function take(k) {
  emit(k, { page: p.page.pageNumber, quote: range.value.quote });
  range.value = null;
}
</script>
<template>
  <div
    class="pdfpage"
    :class="{ penMode: mode, miniSheet: thumb }"
    ref="root"
    :data-page="page.pageNumber"
    :style="{
      width: width + 'px',
      height: (width * base.height) / base.width + 'px',
    }"
    @pointerdown="down"
    @pointermove="move"
    @pointerup="up"
    @pointercancel="
      start = null;
      drag = null;
    "
  >
    <template v-if="near">
      <canvas ref="canvas" />
      <div v-if="!thumb" ref="layer" class="pdfText" />
      <template v-for="m in marks" :key="m.id"
        ><button
          v-for="r in m.rects"
          class="highlight"
          :class="{ focused: m.id === current, manual: m.manual }"
          :data-mark="m.id"
          :title="m.label"
          :style="rectStyle(r)"
          @pointerdown.stop
          @pointerup.stop
          @click.stop="emit('select', m)"
        ></button
      ></template>
      <div class="dragRect" v-if="drag" :style="rectStyle(drag)"></div>
      <div
        v-if="range && canAsk"
        class="rangeTools"
        :style="{
          left:
            Math.max(0, Math.min(width - 252, range.rects[0][0] * width)) +
            'px',
          top: 'max(0px, calc(' + range.rects[0][1] * 100 + '% - 48px))',
        }"
        @pointerdown.stop.prevent
        @pointerup.stop
      >
        <button @click="add(range.rects, range.quote)">添加批注</button>
        <button @click="take('quote')">引用选段</button>
        <button v-if="canAsk" @click="take('ask')">追问</button>
        <button @click="range = null">×</button>
      </div>
      <small v-if="err" class="pageErr"
        >第 {{ page.pageNumber }} 页渲染异常，可下载原件</small
      >
    </template>
  </div>
</template>
<style>
.pdfpage {
  position: relative;
  background: white;
  box-shadow: 0 2px 8px #0002;
  margin: 0 auto 16px;
  text-align: left;
}
.pdfpage canvas {
  display: block;
  width: 100%;
  height: 100%;
  box-shadow: none;
}
.pdfText {
  position: absolute;
  inset: 0;
  overflow: clip;
  line-height: 1;
  text-size-adjust: none;
  transform-origin: 0 0;
  --scale-round-x: 1px;
  --scale-round-y: 1px;
  --text-scale-factor: calc(var(--total-scale-factor) * var(--min-font-size));
  --min-font-size-inv: calc(1 / var(--min-font-size));
  color: transparent;
  user-select: text;
}
.pdfText span,
.pdfText br {
  position: absolute;
  white-space: pre;
  cursor: text;
  transform-origin: 0 0;
  color: transparent;
}
.pdfText span[role="presentation"] {
  font-size: calc(var(--text-scale-factor) * var(--font-height));
  transform: rotate(var(--rotate, 0deg)) scaleX(var(--scale-x, 1))
    scale(var(--min-font-size-inv));
}
.pdfText span::selection {
  background: #5287e45c;
}
.pdfText .found {
  background: #ffc60055;
}
.pdfText[data-main-rotation="90"] {
  transform: rotate(90deg) translateY(-100%);
}
.pdfText[data-main-rotation="180"] {
  transform: rotate(180deg) translate(-100%, -100%);
}
.pdfText[data-main-rotation="270"] {
  transform: rotate(270deg) translateX(-100%);
}
.penMode {
  cursor: crosshair;
  touch-action: none;
}
.penMode .pdfText,
.penMode button.highlight {
  pointer-events: none;
}
.rangeTools {
  position: absolute;
  padding: 3px;
  display: flex;
  background: #10294b;
  color: white;
  z-index: 3;
  box-shadow: 0 3px 14px #0002;
  border-radius: 8px;
  white-space: nowrap;
}
.rangeTools button:hover {
  background: #444;
}
.dragRect,
.pdfpage .manual {
  position: absolute;
  outline: 1px solid #2372e4;
  background: #2372e429;
}
.dragRect {
  pointer-events: none;
}
.pageErr {
  position: absolute;
  left: 10px;
  top: 10px;
}
</style>
