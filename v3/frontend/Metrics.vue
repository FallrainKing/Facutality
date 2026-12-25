<script setup>
import { ref, computed, watch } from "vue";
import { api, safe, date, ai } from "./net";
const props = defineProps(["domain", "items"]);
const period = ref("all"),
  start = ref(""),
  end = ref(""),
  owner = ref(""),
  model = ref(""),
  data = ref(),
  accounts = ref([]);
let seq = 0;
async function load() {
  const n = ++seq;
  const local = new Date();
  local.setHours(0, 0, 0, 0);
  let a = 0,
    b = Date.now() + 1;
  if (period.value === "range") {
    if (!start.value || !end.value) return;
    a = +new Date(start.value + "T00:00");
    b = +new Date(end.value + "T23:59:59.999") + 1;
  } else if (period.value !== "all")
    a = local.setDate(local.getDate() - Number(period.value) + 1);
  const [x, y] = await Promise.all([
    api("metrics?start=" + a + "&end=" + b),
    api("tree"),
  ]);
  if (n === seq) {
    data.value = x;
    accounts.value = y;
  }
}
watch([period, start, end], () => safe(load), { immediate: true });
watch(
  () => props.domain,
  () => {
    owner.value = "";
    model.value = "";
  },
);
const domainScope = (x) => !props.domain || props.domain === x.domain;
const scope = (x) =>
  domainScope(x) && (!owner.value || x.owner === owner.value);
const all = computed(() => data.value.jobs.filter(scope));
const jobs = computed(() =>
  all.value.filter((x) => !model.value || x.profile === model.value),
);
const versions = computed(() => data.value.versions.filter(scope));
const users = computed(() =>
  accounts.value.filter((x) => domainScope(x) && x.level !== 0),
);
const sum = (k) => jobs.value.reduce((n, x) => n + Number(x[k]), 0);
</script>
<template>
  <div class="bar wrap">
    <select v-model="period">
      <option value="all">全部时间</option>
      <option value="1">今日</option>
      <option value="7">近 7 天</option>
      <option value="30">近 30 天</option>
      <option value="range">自定义</option></select
    ><template v-if="period === 'range'"
      ><input type="date" v-model="start" /><input type="date" v-model="end"
    /></template>
    <select v-model="owner">
      <option value="">全部投稿人</option>
      <option
        v-for="[id, x] in new Map(items.map((x) => [x.owner, x]))"
        :value="id"
      >
        {{ x.author }}
      </option>
    </select>
    <select v-if="data" v-model="model">
      <option value="">全部模型</option>
      <option
        v-for="[k, m] in new Map(
          all.filter((x) => x.profile).map((x) => [x.profile, x.model]),
        )"
        :value="k"
      >
        {{ m }} · {{ k.slice(0, 6) }}
      </option></select
    ><button @click="load">刷新</button>
  </div>
  <template v-if="data"
    ><small
      >按投稿、版本与任务创建时间分别统计 ·
      {{ Intl.DateTimeFormat().resolvedOptions().timeZone }} · 更新于
      {{ date(data.at) }}</small
    >
    <div class="cards">
      <div
        class="panel"
        v-for="(n, k) in {
          首稿: versions.filter((x) => x.num === 1).length,
          版本: versions.length,
          审查任务: jobs.filter((x) => !x.parent_job).length,
          追问: jobs.filter((x) => x.parent_job).length,
        }"
      >
        <small>{{ k }}</small>
        <h1>{{ n }}</h1>
      </div>
    </div>
    <div class="panel chart">
      <h2>任务状态</h2>
      <div class="bar" v-for="(v, k) in ai">
        <span>{{ v }}</span>
        <div class="grow">
          <div
            :class="k"
            :style="{
              width:
                (100 * jobs.filter((x) => x.state === k).length) /
                  (jobs.length || 1) +
                '%',
            }"
          />
        </div>
        {{ jobs.filter((x) => x.state === k).length }}
      </div>
      <p>
        规则覆盖有限
        {{ jobs.filter((x) => x.coverage === "limited").length }} 次
      </p>
    </div>
    <div class="panel chart">
      <h2>服务商返回用量</h2>
      <p>{{ sum("calls") }} 次有效响应 · {{ sum("missing") }} 次用量缺失</p>
      <p>
        已知输入 {{ sum("tin").toLocaleString() }} · 输出
        {{ sum("tout").toLocaleString() }} · 缓存读取
        {{ jobs.some((x) => x.cached != null) ? sum("cached") : "未返回" }}
      </p>
      <small>未与供应商账单核对。模型筛选只影响任务和用量。</small>
    </div>
    <h2>域内账号</h2>
    <p>
      启用 {{ users.filter((x) => !x.disabled).length }} · 停用
      {{ users.filter((x) => x.disabled && !x.deleted_at).length }} · 已删除
      {{ users.filter((x) => x.deleted_at).length }}
    </p></template
  >
</template>
