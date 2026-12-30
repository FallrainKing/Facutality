<script setup>
import { computed } from "vue";
import {
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  LoaderCircle,
} from "lucide-vue-next";
const props = defineProps({ run: Object, expanded: Boolean });
defineEmits(["open"]);
const states = {
  running: "执行中",
  stopped: "已停止",
  done: "已交付",
  partial: "部分交付",
  failed: "执行失败",
};
const labels = {
  started: "开始",
  done: "完成",
  failed: "失败",
  partial: "部分完成",
};
const timestamp = (ts) =>
  new Date(ts).toLocaleTimeString("zh-CN", { hour12: false });
const events = computed(() => [...(props.run.progress || [])].reverse());
</script>

<template>
  <section class="native-run" :data-run="run.id">
    <div class="bar">
      <div class="row wrap">
        <b>{{ run.skill }}</b>
        <span
          class="tag"
          :class="{
            amber: run.state === 'partial',
            red: run.state === 'failed',
          }"
        >
          {{ states[run.state] || run.state }}
        </span>
      </div>
      <small>{{ run.actor }}</small>
    </div>
    <p class="native-stage" aria-live="polite">
      <LoaderCircle v-if="run.state === 'running'" class="working" />
      <CheckCircle2 v-else-if="run.state === 'done'" />
      <CircleAlert v-else />
      {{ run.stage || events[0]?.stage || states[run.state] }}
    </p>
    <p v-if="events[0]?.detail && events[0].detail !== run.stage" class="note">
      {{ events[0].detail }}
    </p>
    <details v-if="events.length" :open="expanded">
      <summary>执行进度 · {{ events.length }} 条记录</summary>
      <ol class="native-log">
        <li v-for="(e, i) in events" :key="events.length - i">
          <time>{{ timestamp(e.ts) }}</time>
          <span :class="{ bad: e.status === 'failed' }"
            >{{ e.stage }} · {{ labels[e.status] || e.status
            }}<small v-if="e.detail && e.detail !== e.stage">{{
              e.detail
            }}</small></span
          >
        </li>
      </ol>
    </details>
    <button class="text native-open" @click="$emit('open', run)">
      {{
        run.state === "running" || run.state === "failed"
          ? "查看执行回执"
          : "查看 Skill 报告"
      }}<ChevronRight />
    </button>
  </section>
</template>
<style scoped>
.native-run {
  margin: 12px 0 18px;
  padding: 14px 17px 10px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: white;
  overflow-wrap: anywhere;
}
.native-stage {
  display: flex;
  gap: 7px;
  align-items: center;
  color: var(--ink);
  margin: 9px 0 3px;
}
.native-stage svg {
  color: var(--ac);
  width: 16px;
}
.native-run .note {
  color: var(--sub);
  font-size: 13px;
}
summary {
  color: var(--sub);
  font-size: 13px;
  padding: 6px 0;
}
.native-open {
  padding: 6px 0;
}
ol {
  padding: 0;
  margin: 0;
  list-style: none;
  max-height: 260px;
  overflow: auto;
}
li {
  display: grid;
  grid-template-columns: 72px 1fr;
  gap: 8px;
  padding: 7px 0;
  line-height: 1.6;
  font-size: 13px;
  border-top: 1px solid var(--line);
}
time {
  color: var(--sub);
  font-size: 12px;
}
li small {
  display: block;
}
.bad {
  color: #ae2a36;
}
@media (prefers-reduced-motion: no-preference) {
  .working {
    animation: turning 1.6s linear infinite;
  }
}
@keyframes turning {
  to {
    transform: rotate(1turn);
  }
}
</style>
