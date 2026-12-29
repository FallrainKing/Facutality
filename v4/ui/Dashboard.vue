<script setup>
import { computed, ref, watch, onBeforeUnmount } from "vue";
const p = defineProps(["api", "person", "domains"]);
const emit = defineEmits(["open", "notify"]);
const loading = ref(true),
  failed = ref(false),
  days = ref(7),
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
          domain: p.person ? "" : domain.value,
        }),
    );
    if (seq === n) {
      data.value = x;
      failed.value = false;
      loading.value = false;
    }
  } catch (e) {
    if (seq === n) {
      data.value = {};
      failed.value = true;
      loading.value = false;
      emit("notify", e.message);
    }
  }
}
watch(
  () => [days.value, p.person, domain.value],
  () => {
    data.value = {};
    loading.value = true;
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
  <div class="bar wrap insights">
    <h2>审查统计</h2>
    <div class="row">
      <select
        v-if="domains?.length && !person"
        v-model="domain"
        aria-label="统计范围"
        class="compact"
      >
        <option value="">全部课题组</option>
        <option v-for="a in domains" :value="a.id">{{ a.name }}</option>
      </select>
      <select v-model="days" class="compact" aria-label="统计周期">
        <option :value="7">近 7 天</option>
        <option :value="30">近 30 天</option>
      </select>
    </div>
  </div>
  <p v-if="loading" role="status">正在读取统计…</p>
  <p v-else-if="failed">
    统计暂时不可用 <button class="text" @click="load">重试</button>
  </p>
  <p v-else-if="!data.total && !data.calls && !ranked.length">
    此时间段内没有审查记录
  </p>
  <details v-else class="insight-detail">
    <summary>
      <span
        >新增会话 <b>{{ data.total || 0 }}</b></span
      ><span
        >模型请求 <b>{{ data.calls || 0 }}</b></span
      >
      <span
        >检查覆盖率 <b>{{ pct }}</b></span
      ><span v-if="data.checks?.gaps" class="gap"
        >必查项未完成 <b>{{ data.checks.gaps }}</b></span
      >
      <span class="expand">趋势与明细</span>
    </summary>
    <div class="cols graphs">
      <section class="stat">
        <h3>新建会话趋势</h3>
        <div class="plot">
          <div
            v-for="(n, i) in data.trend || Array(days).fill(0)"
            :title="day(i) + ' · ' + n"
          >
            <b v-if="n">{{ n }}</b><i
              :style="{
                height:
                  (n * 115) / Math.max(...(data.trend || []), 1) + 2 + 'px',
              }"
            ></i
            ><small>{{ days === 7 || i % 6 === 0 ? day(i) : " " }}</small>
          </div>
        </div>
      </section>
      <section class="stat">
        <div class="bar">
          <h3>专家参与度</h3>
          <select
            v-model="metric"
            aria-label="专家排名指标"
            @change="detail = null"
            class="compact"
          >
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
      <section class="stat">
        <h3>检查质量</h3>
        <p>
          已评估 {{ data.checks?.assessed || 0 }} /
          {{ data.checks?.applicable || 0 }}　待定
          {{ data.checks?.uncertain || 0 }}
        </p>
        <small>未统计 {{ data.unmeasured || 0 }} 份</small>
      </section>
      <section class="stat">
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
  </details>
</template>
<style scoped>
.insights {
  margin: 38px 0 14px;
}
.insight-detail {
  font-variant-numeric: tabular-nums;
}
summary {
  display: flex;
  gap: 12px 28px;
  flex-wrap: wrap;
  cursor: pointer;
  padding: 14px 0;
  border-block: 1px solid var(--line);
  color: var(--sub);
}
summary::-webkit-details-marker {
  display: none;
}
summary b {
  margin-left: 4px;
  color: var(--ink);
  font-weight: 600;
}
summary .gap,
summary .gap b {
  color: #8b4505;
}
.expand {
  margin-left: auto;
  color: var(--ac);
}
.expand:after {
  content: "";
  display: inline-block;
  width: 6px;
  height: 6px;
  border: solid currentColor;
  border-width: 0 1px 1px 0;
  transform: rotate(45deg);
  margin: 0 4px 3px 10px;
}
details[open] .expand:after {
  transform: rotate(225deg);
  margin-bottom: 0;
}
@media (max-width: 600px) {
  summary {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
  }
  .expand {
    margin: 0;
  }
  .graphs .stat {
    margin-bottom: 12px;
  }
  .plot small {
    font-size: 10px;
  }
}

.graphs {
  margin: 18px 0 24px;
}
.graphs .stat {
  padding: 10px 0;
  min-width: 0;
}
.plot {
  height: 174px;
  padding-bottom: 12px;
  display: flex;
  align-items: end;
  gap: 4px;
  margin-top: 12px;
  border-bottom: 1px solid var(--line);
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
