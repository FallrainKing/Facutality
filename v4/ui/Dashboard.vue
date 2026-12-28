<script setup>
import { computed, ref, watch, onBeforeUnmount } from "vue";
const p = defineProps(["api", "person", "domains"]);
const emit = defineEmits(["open", "notify"]);
const days = ref(7),
  data = ref({}),
  metric = ref("speeches"),
  domain = ref(""),
  detail = ref();
let seq = 0;
async function load() {
  const n = ++seq;
  try {
    const x = await p.api(
      "metrics?" +
        new URLSearchParams({
          days: days.value,
          person: p.person || "",
          domain: domain.value,
        }),
    );
    if (seq === n) data.value = x;
  } catch (e) {
    if (seq === n) {
      data.value = {};
      emit("notify", e.message);
    }
  }
}
watch(
  () => [days.value, p.person, domain.value],
  () => {
    data.value = {};
    detail.value = null;
    load();
  },
  { immediate: true },
);
const timer = setInterval(load, 30000);
onBeforeUnmount(() => clearInterval(timer));
const ranked = computed(() =>
  (data.value.actors || [])
    .map((a) => ({
      ...a,
      n: metric.value === "rooms" ? a.rooms.length : a[metric.value],
    }))
    .sort((a, b) => b.n - a.n),
);
const pct = computed(() =>
  data.value.checks?.applicable
    ? Math.round(
        (data.value.checks.assessed * 100) / data.value.checks.applicable,
      ) + "%"
    : "—",
);
function day(i) {
  let d = new Date(Date.now() + 28800000 - (days.value - 1 - i) * 86400000);
  return d.getUTCMonth() + 1 + "/" + d.getUTCDate();
}
</script>
<template>
  <div class="bar wrap">
    <h2>审查概况</h2>
    <div class="row">
      <select
        v-if="domains?.length && !person"
        v-model="domain"
        class="compact"
      >
        <option value="">全部域</option>
        <option v-for="a in domains" :value="a.id">{{ a.name }}</option>
      </select>
      <select v-model="days" class="compact">
        <option :value="7">近 7 天</option>
        <option :value="30">近 30 天</option>
      </select>
    </div>
  </div>
  <div class="metric">
    <div
      class="box"
      v-for="(v, k) in {
        新会话: data.total || 0,
        模型请求: data.calls || 0,
        已评估: pct,
        必做缺口: data.checks?.gaps || 0,
      }"
    >
      {{ k }}<b>{{ v }}</b>
    </div>
  </div>
  <div class="cols graphs">
    <section class="box">
      <h3>新建会话趋势</h3>
      <div class="plot">
        <div
          v-for="(n, i) in data.trend || Array(days).fill(0)"
          :title="day(i) + ' · ' + n"
        >
          <b v-if="n">{{ n }}</b
          ><i
            :style="{
              height: (n * 115) / Math.max(...(data.trend || []), 1) + 2 + 'px',
            }"
          ></i
          ><small>{{ days === 7 || i % 6 === 0 ? day(i) : " " }}</small>
        </div>
      </div>
    </section>
    <section class="box">
      <div class="bar">
        <h3>专家参与度</h3>
        <select v-model="metric" class="compact">
          <option value="speeches">发言次数</option>
          <option value="chars">正文字数</option>
          <option value="rooms">参与会话</option>
        </select>
      </div>
      <button
        class="rank"
        v-for="a in ranked.slice(0, 6)"
        @click="detail = detail === a ? null : a"
      >
        <span class="truncate">{{ a.name }}</span>
        <div>
          <i
            :style="{ width: (a.n * 100) / Math.max(1, ranked[0].n) + '%' }"
          ></i>
        </div>
        <b>{{ a.n }}</b>
      </button>
      <p v-if="!ranked.length">暂无专家发言</p>
      <div class="row wrap" v-if="detail">
        <button
          class="text"
          v-for="(r, i) in detail.rooms"
          @click="emit('open', r)"
        >
          会话 {{ i + 1 }}
        </button>
      </div>
    </section>
    <section class="box">
      <h3>检查质量</h3>
      <p>
        已评估 {{ data.checks?.assessed || 0 }} /
        {{ data.checks?.applicable || 0 }}　待定
        {{ data.checks?.uncertain || 0 }}
      </p>
      <small>未统计 {{ data.unmeasured || 0 }} 份</small>
    </section>
    <section class="box">
      <h3>模型与效率</h3>
      <p>
        已响应 {{ data.success || 0 }} / {{ data.calls || 0 }}　{{
          Number(data.tokens || 0).toLocaleString()
        }}
        tokens
      </p>
      <small
        >耗时中位数
        {{
          data.median == null ? "—" : (data.median / 1000).toFixed(1) + " s"
        }}　P95
        {{
          data.p95 == null ? "—" : (data.p95 / 1000).toFixed(1) + " s"
        }}　用量未知 {{ data.missing || 0 }} 次</small
      >
    </section>
  </div>
</template>
<style scoped>
.graphs {
  margin: 18px 0 24px;
}
.graphs .box {
  padding: 18px;
  min-width: 0;
}
.plot {
  height: 162px;
  display: flex;
  align-items: end;
  gap: 4px;
  margin-top: 12px;
  background: repeating-linear-gradient(
    to top,
    transparent 0,
    transparent 39px,
    #eef3fa 40px
  );
}
.plot div {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  min-width: 0;
}
.plot b {
  font-size: 12px;
}
.plot small {
  white-space: pre;
  height: 20px;
  font-size: 11px;
}
.plot i {
  background: #5688ec;
  width: 75%;
  max-width: 38px;
  border-radius: 5px 5px 0 0;
  margin: 3px 0;
}
.rank {
  display: grid;
  width: 100%;
  grid-template-columns: minmax(70px, 34%) 1fr 54px;
  text-align: left;
  border: none;
  padding: 7px 0;
}
.rank div {
  height: 9px;
  background: #eef3fb;
  border-radius: 6px;
}
.rank i {
  display: block;
  height: 100%;
  background: #487fe8;
  border-radius: 6px;
}
.rank b {
  text-align: right;
}
.graphs p {
  margin: 8px 0;
}
</style>
