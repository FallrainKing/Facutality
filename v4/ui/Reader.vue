<script setup>
import {
  ref,
  computed,
  shallowRef,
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
  PanelLeft,
} from "lucide-vue-next";
import { acquire } from "./pdfCache.js";
import Sheet from "./Sheet.vue";
const notify = (message) => emit("notify", message);
const props = defineProps([
  "file",
  "marks",
  "selection",
  "live",
  "canAsk",
  "policy",
  "account",
]);
const emit = defineEmits(["select", "add", "quote", "ask", "notify", "page"]);
const num = ref(1),
  zoom = ref(1),
  area = ref(),
  pages = shallowRef([]),
  pdf = shallowRef(),
  err = ref(""),
  width = ref(600),
  pen = ref(false),
  query = ref(""),
  keyword = ref(""),
  thumbs = ref(false),
  thumblist = ref();
const count = computed(() => pages.value.length);
const size = computed(() =>
  Math.min(3200, Math.max(220, width.value - 32) * zoom.value),
);
const key = "fac4-reader:" + props.account + props.file.id;
let ticket;
let task,
  doc,
  observer,
  dead = false,
  scrollFrame = 0,
  ready = false,
  findIndex = -1;
function sheet(n) {
  return area.value?.children[n - 1];
}
function offset(el) {
  return (
    el.getBoundingClientRect().top -
    area.value.getBoundingClientRect().top +
    area.value.scrollTop
  );
}
let anchor = { page: 1, fraction: 0 };
try {
  const old = JSON.parse(sessionStorage.getItem(key));
  if (old?.page) {
    anchor = old;
    zoom.value = old.zoom || 1;
  }
} catch {}
function record() {
  if (!ready || !area.value?.clientWidth || !props.live || !count.value) return;
  const a = area.value;
  let l = 1,
    r = count.value;
  while (l < r) {
    let m = (l + r + 1) >> 1;
    if (offset(sheet(m)) <= a.scrollTop + a.clientHeight * 0.5) l = m;
    else r = m - 1;
  }
  num.value = l;
  emit("page", l);
  anchor = {
    page: l,
    fraction: (a.scrollTop - offset(sheet(l))) / sheet(l).clientHeight,
    zoom: zoom.value,
  };
  try {
    sessionStorage.setItem(key, JSON.stringify(anchor));
  } catch {}
}
function track() {
  cancelAnimationFrame(scrollFrame);
  scrollFrame = requestAnimationFrame(record);
}
function restore() {
  if (!area.value?.clientWidth || !count.value) return;
  const el = sheet(anchor.page) || sheet(1);
  area.value.scrollTop = offset(el) + el.clientHeight * anchor.fraction;
  track();
}
watch(size, async () => {
  if (!ready) return;
  await nextTick();
  restore();
});
function jump(n, r) {
  if (!Number.isInteger(n) || n < 1 || n > count.value)
    return notify("页码超出原件范围");
  const el = sheet(n),
    a = area.value;
  num.value = n;
  a.scrollTop =
    offset(el) +
    (r ? el.clientHeight * (r[1] + r[3] / 2) - a.clientHeight / 2 : -12);
  if (r) a.scrollLeft = el.clientWidth * (r[0] + r[2] / 2) - a.clientWidth / 2;
  // Capture the new anchor before any resize watcher restores a stale page.
  record();
}
function follow() {
  const x = props.selection;
  if (x && ready) jump(x.page, x.rects?.[0]);
}
watch(() => props.selection, follow, { flush: "post" });
watch(
  () => props.live,
  (on) => {
    if (on) nextTick(restore);
  },
);
watch(num, (n) => {
  const el = thumblist.value?.children[n - 1];
  if (el) thumblist.value.scrollTop = el.offsetTop - 50;
});
watch(thumbs, async (on) => {
  await nextTick();
  if (on && thumblist.value)
    thumblist.value.scrollTop =
      thumblist.value.children[num.value - 1]?.offsetTop - 50 || 0;
});
const visibleThumb = ref(1);
function thumbScroll() {
  visibleThumb.value = Math.floor((thumblist.value?.scrollTop || 0) / 154) + 1;
}
async function find() {
  const q = query.value.trim().toLowerCase();
  if (!q || !doc) return;
  if (keyword.value !== q) findIndex = -1;
  keyword.value = q;
  for (let i = 0; i < count.value; i++) {
    const n =
      (((findIndex < 0 ? num.value - 1 : findIndex) + i) % count.value) + 1;
    const t = await pages.value[n - 1].getTextContent();
    if (
      t.items
        .map((x) => x.str)
        .join("")
        .toLowerCase()
        .includes(q)
    ) {
      findIndex = n;
      jump(n);
      await nextTick();
      const el = sheet(n);
      for (let k = 0; k < 25; k++) {
        const mark = el?.querySelector(".found");
        if (mark) {
          mark.scrollIntoView({ block: "center", inline: "center" });
          break;
        }
        await new Promise((r) => setTimeout(r, 60));
      }
      return;
    }
  }
  notify("未找到可搜索的文字");
}
onMounted(async () => {
  try {
    const src = "/pdfjs/legacy/build/pdf.mjs";
    const lib = (pdf.value = await import(/* @vite-ignore */ src));
    if (dead) return;
    lib.GlobalWorkerOptions.workerSrc = "/pdfjs/legacy/build/pdf.worker.mjs";
    ticket = acquire(
      key,
      () =>
        lib.getDocument({
          url: props.file.url,
          cMapUrl: "/pdfjs/cmaps/",
          cMapPacked: true,
          standardFontDataUrl: "/pdfjs/standard_fonts/",
          wasmUrl: "/pdfjs/wasm/",
          isEvalSupported: false,
        }),
      props.policy,
    );
    task = ticket.task;
    doc = await task.promise;
    const all = [];
    for (let i = 1; i <= doc.numPages; i += 12) {
      all.push(
        ...(await Promise.all(
          Array.from({ length: Math.min(doc.numPages - i + 1, 12) }, (_, k) =>
            doc.getPage(i + k),
          ),
        )),
      );
      if (dead) return;
    }
    width.value = area.value.clientWidth || 600;
    num.value = Math.min(anchor.page, all.length);
    pages.value = all;
    await nextTick();
    if (dead) return;
    ready = true;
    observer = new ResizeObserver(() => {
      if (area.value?.clientWidth) width.value = area.value.clientWidth;
    });
    observer.observe(area.value);
    if (props.selection) follow();
    else restore();
  } catch {
    if (!dead) err.value = "预览失败，请下载原件";
  }
});
onBeforeUnmount(() => {
  dead = true;
  cancelAnimationFrame(scrollFrame);
  observer?.disconnect();
  if (ticket?.dispose) task?.destroy();
});
</script>
<template>
  <div class="bar wrap sub readerTools">
    <button
      title="页面缩略图"
      :class="{ active: thumbs }"
      @click="thumbs = !thumbs"
    >
      <PanelLeft />
    </button>
    <button :disabled="num <= 1" @click="jump(num - 1)"><ChevronLeft /></button>
    <input
      type="number"
      aria-label="页码"
      :value="num"
      @change="jump(+$event.target.value)"
      min="1"
      :max="count"
    />
    / {{ count }}
    <button :disabled="num >= count" @click="jump(num + 1)">
      <ChevronRight />
    </button>
    <button title="缩小" @click="zoom = Math.max(0.6, zoom - 0.2)">
      <ZoomOut />
    </button>
    <button title="适应宽度" @click="zoom = 1">
      {{ Math.round(zoom * 100) }}%
    </button>
    <button title="放大" @click="zoom = Math.min(3, zoom + 0.2)">
      <ZoomIn />
    </button>
    <input
      class="grow"
      v-model="query"
      aria-label="查找原文"
      @input="keyword = ''"
      @keydown.enter="find"
      placeholder="查找原文"
    /><button @click="find"><Search /></button>
    <button
      v-if="canAsk"
      title="拖动框选或单击批注"
      @click="pen = !pen"
      :class="{ active: pen }"
    >
      <Highlighter />
    </button>
    <a :href="file.url"><Download /></a>
  </div>
  <small v-if="pen" class="penHint"
    >在页面上拖动框选或单击标记。再次点击荧光笔可退出。</small
  >
  <div class="pageSplit">
    <div v-if="thumbs" ref="thumblist" class="miniList" @scroll="thumbScroll">
      <button
        v-for="(page, i) in pages"
        :key="i"
        :class="{ active: num === i + 1 }"
        @click="jump(i + 1)"
      >
        <Sheet
          :page="page"
          :width="78"
          :pdf="pdf"
          :near="Math.abs(i - visibleThumb) < 10"
          thumb
        />{{ i + 1 }}
      </button>
    </div>
    <div class="pdf grow" ref="area" @scroll.passive="track">
      <Sheet
        v-for="(page, i) in pages"
        :key="i"
        :page="page"
        :pdf="pdf"
        :width="size"
        :near="Math.abs(i + 1 - num) <= 4"
        :marks="marks.filter((m) => m.page === i + 1)"
        :current="selection?.id"
        :mode="pen"
        :query="keyword"
        :canAsk="canAsk"
        @add="
          (v) => {
            pen = false;
            emit('add', v);
          }
        "
        @select="emit('select', $event)"
        @quote="emit('quote', $event)"
        @ask="emit('ask', $event)"
      />
      <small v-if="!count">{{ err || "加载原件…" }}</small>
    </div>
  </div>
</template>
<style>
.pageSplit {
  display: flex;
  flex: 1;
  min-height: 0;
}
.pageSplit .pdf {
  overflow-anchor: none;
  min-width: 0;
}
.penHint {
  padding: 6px 14px;
  background: #fff5d9;
}
.miniList {
  position: relative;
  width: 108px;
  overflow: auto;
  flex: none;
  background: #f7f8fa;
}
.miniList button {
  height: 154px;
  width: 100%;
  overflow: hidden;
  flex-direction: column;
  gap: 2px;
}
.miniList .pdfpage {
  margin: 0;
  max-height: 122px;
  flex: none;
}
</style>
