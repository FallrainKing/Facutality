<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watchEffect } from "vue";

const props = defineProps({
  pane: String,
  label: String,
  right: Boolean,
  min: Number,
  max: Number,
  otherMin: Number,
  initial: Number,
  ratio: Number,
});
const handle = ref(),
  available = ref(0),
  preferred = ref(null),
  dragging = ref(false);
const key = "fac4-pane:" + props.pane;
const variable = "--" + props.pane + "-width";
const direction = props.right ? -1 : 1;
const maximum = computed(() =>
  Math.max(props.min, Math.min(props.max, available.value - props.otherMin)),
);
const clamp = (px) =>
  Math.max(props.min, Math.min(maximum.value, Math.round(px)));
const width = computed(() =>
  clamp(
    preferred.value ?? Math.min(props.initial, available.value * props.ratio),
  ),
);
let parent, observer, drag;
try {
  const saved = Number(localStorage.getItem(key));
  if (saved >= props.min && saved <= props.max) preferred.value = saved;
} catch {}

onMounted(() => {
  parent = handle.value.parentElement;
  // Reapply the preferred size after a narrow window or a hidden tab.
  function measure() {
    if (parent.clientWidth) available.value = parent.clientWidth;
  }
  measure();
  observer = new ResizeObserver(measure);
  observer.observe(parent);
  watchEffect(() => parent.style.setProperty(variable, width.value + "px"));
});
onBeforeUnmount(() => {
  observer.disconnect();
  parent.style.removeProperty(variable);
});
function save(value) {
  preferred.value = value;
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, String(value));
  } catch {}
}
function start(e) {
  if (e.button !== 0 || !e.isPrimary || drag) return;
  e.preventDefault();
  handle.value.focus({ preventScroll: true });
  handle.value.setPointerCapture(e.pointerId);
  drag = {
    id: e.pointerId,
    x: e.clientX,
    width: width.value,
    old: preferred.value,
  };
  dragging.value = true;
}
function move(e) {
  if (drag?.id !== e.pointerId) return;
  preferred.value = clamp(drag.width + direction * (e.clientX - drag.x));
}
function finish(e, cancel = false) {
  if (drag?.id !== e.pointerId) return;
  if (cancel || width.value === drag.width) preferred.value = drag.old;
  else save(width.value);
  dragging.value = false;
  drag = null;
}
function adjust(e) {
  const step = (e.shiftKey ? 40 : 12) * direction;
  const choices = {
    ArrowLeft: clamp(width.value - step),
    ArrowRight: clamp(width.value + step),
    Home: props.min,
    End: maximum.value,
    Enter: null,
  };
  if (!Object.hasOwn(choices, e.key)) return;
  e.preventDefault();
  save(choices[e.key]);
}
</script>

<template>
  <div
    ref="handle"
    role="separator"
    class="pane-divider"
    :class="{ dragging }"
    tabindex="0"
    aria-orientation="vertical"
    :aria-label="label + '宽度'"
    :aria-controls="pane"
    :aria-valuemin="min"
    :aria-valuemax="maximum"
    :aria-valuenow="width"
    :aria-valuetext="width + ' 像素'"
    :title="label + ' · 左右拖动或按方向键调整，双击或按回车键复位'"
    @pointerdown="start"
    @pointermove="move"
    @pointerup="finish"
    @pointercancel="finish($event, true)"
    @lostpointercapture="finish"
    @dblclick="save(null)"
    @keydown="adjust"
  />
</template>

<style scoped>
.pane-divider {
  position: relative;
  z-index: 3;
  width: 12px;
  margin-inline: -6px;
  cursor: col-resize;
  user-select: none;
  touch-action: none;
  outline: none;
}
.pane-divider::before,
.pane-divider::after {
  content: "";
  position: absolute;
  inset: 0;
  margin: auto;
  width: 1px;
  background: var(--line);
}
.pane-divider::after {
  width: 4px;
  height: 34px;
  background: #abb6c5;
  border-radius: 4px;
}
.pane-divider:is(:hover, :focus-visible, .dragging)::before {
  width: 2px;
  background: #93b5ef;
}
.pane-divider:is(:hover, :focus-visible, .dragging)::after {
  background: var(--ac);
  width: 6px;
}
@media print, (max-width: 840px) {
  .pane-divider {
    display: none;
  }
}
</style>
