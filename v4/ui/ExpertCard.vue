<script setup>
import { computed, ref, watch } from "vue";
import {
  ArrowUpRight,
  Download,
  X,
  Files,
  MessageCircle,
} from "lucide-vue-next";
const props = defineProps([
  "card","trace","dt",
  "agent",
  "room",
  "name",
  "own",
  "api",
  "state",
]);
const emit = defineEmits(["ask", "locate", "notify","trace"]);
const filter = ref(""),
  skill = ref(""),
  offset = ref(0),
  open = ref(false),
  data = ref(),
  loading = ref(false);
const labels = {
  pass: "通过",
  issue: "发现异常",
  uncertain: "待定",
  blocked: "受阻",
  error: "失败",
  not_applicable: "不适用",
  waiting: "待执行",
  running: "核查中",
  missing: "未交付",
};
const judges = {
  needs_review: "建议复核",
  no_issue_found: "未发现异常",
  insufficient_evidence: "证据不足",
};
const stop = computed(() => ["stopped", "failed"].includes(props.state));
const progress = computed(() => {
  const c = props.card;
  if (props.trace?.partial) return "部分交付";
  if (c.sealed && c.ready) return "初稿已封存";
  if (!c.delivered && props.trace?.label) return props.trace.label;
  if (!c.delivered)
    return stop.value
      ? "未交付"
      : props.state === "paused"
        ? "已暂停"
        : c.live.length
          ? "核查中"
          : "独立审查中";
  if (!c.planned) return "文本意见";
  if (c.warnings.length || c.gaps || c.missing) return "部分核查";
  return "已交付";
});
const bundle = computed(
  () => "/api/rooms/" + props.room + "/bundle?agent=" + props.agent,
);
const query = computed(
  () =>
    props.name +
    " · " +
    (props.card.expert?.summary ||
      props.card.legacy ||
      "说明检查范围与未完成项"),
);
let request = 0;
async function refresh() {
  if (!open.value) return;
  const token = ++request;
  loading.value = true;
  try {
    const q = new URLSearchParams({
      offset: offset.value,
      status: filter.value,
      skill: skill.value,
    });
    const x = await props.api(
      "rooms/" + props.room + "/checks/" + props.agent + "?" + q,
    );
    if (token === request) data.value = x;
  } catch (e) {
    emit("notify", e.message);
  } finally {
    if (token === request) loading.value = false;
  }
}
watch([open, filter, skill, offset, () => props.card.rev], refresh);
function inspect(mode = "") {
  filter.value = mode;
  skill.value = "";
  offset.value = 0;
  open.value = true;
}
async function locate(x, index) {
  try {
    const mark = await props.api(
      "rooms/" +
        props.room +
        "/anchor/" +
        props.agent +
        "/" +
        x.check_id +
        "/" +
        index,
    );
    open.value = false;
    emit("locate", mark);
  } catch (e) {
    emit("notify", e.message);
  }
}
</script>
<template>
  <section class="expert-card">
    <header>
      <span :class="{ amber: trace?.partial || (card.gaps && card.delivered) }">{{
        progress
      }}</span>
      <b v-if="card.expert">{{ judges[card.expert.judgment] }}</b>
      <small v-if="card.planned">{{ card.planned }} 项检查</small>
      <button v-if="trace" class="text trail-link" @click="emit('trace')">执行轨迹 <ArrowUpRight /></button>
    </header>
    <small v-if="card.delivered && card.planned">已接收 {{card.received ?? (card.planned-card.missing)}} / {{card.planned}} · {{card.warnings.length||card.missing?'待修正':card.corrected?'修正后通过':'校验通过'}} · 待核实 {{card.uncertain}}</small>
    <p v-if="card.expert || card.legacy">
      {{ card.expert?.summary || card.legacy }}
    </p>
    <div v-else-if="trace && !card.delivered" class="seat-activity" role="status">
      <div :class="{risk:trace.failure && !card.ready}">{{card.ready?(stop?"初稿已封存":trace.partial?"初稿已封存，包含未核实项":"等待其他专家交齐"):trace.detail || card.live.join(" · ") || "正在准备独审"}}</div>
      <small><template v-if="trace.step && !card.ready">第 {{trace.step}} 步 · </template>{{trace.count}} 次响应<template v-if="trace.compacts"> · 压缩 {{trace.compacts}} 次</template><template v-if="trace.at"> · {{dt(trace.at)}}</template></small>
    </div>
    <p v-else-if="!card.delivered && !stop">
      {{ card.ready ? "等待全部专家交齐" : card.live.join(" · ") || "等待专家意见" }}
    </p>
    <div v-if="card.planned && !card.sealed" class="meters">
      <div class="counts">
        <b>{{
          card.applicable
            ? "已评估 " + card.assessed + " / " + card.applicable
            : "无适用项"
        }}</b>
        <span>明确 {{ card.definite }}</span
        ><span v-if="card.uncertain">待定 {{ card.uncertain }}</span>
        <span v-if="card.excluded">不适用 {{ card.excluded }}</span>
        <button v-if="card.gaps" class="text amber" @click="inspect('gap')">
          {{ card.delivered ? "必做缺口" : "必做待核" }} {{ card.gaps }}
        </button>
        <button v-if="card.high" class="text risk" @click="inspect('high')">
          重大问题 {{ card.high }}
        </button>
      </div>
      <div class="track" v-if="card.applicable">
        <div
          :style="{ width: (100 * card.assessed) / card.applicable + '%' }"
        ></div>
      </div>
    </div>
    <div class="point" v-for="f in card.top" :key="f.id">
      <i :class="f.impact"></i>{{ f.claim }}
    </div>
    <button v-if="card.total > 3" class="text" @click="inspect('issue')">
      查看全部 {{ card.total }} 条发现（含 {{ card.high }} 条重大）
    </button>
    <p
      v-if="
        card.delivered &&
        card.expert?.judgment === 'needs_review' &&
        !card.total
      "
      class="amber"
    >
      专家另有复核建议，详见依据
    </p>
    <p v-if="card.warnings.length" class="amber">{{ card.warnings[0] }}</p>
    <footer v-if="!card.sealed">
      <button class="text" @click="inspect()">
        <Files />{{ card.planned ? "查看依据" : "查看意见" }}
      </button>
      <button
        v-if="own && card.delivered"
        class="text"
        @click="emit('ask', query)"
      >
        <MessageCircle />追问专家
      </button>
      <a v-if="card.delivered" :href="bundle" download
        ><Download />下载完整报告</a
      >
    </footer>
  </section>
  <Teleport to="body">
    <div
      class="scrim"
      v-if="open"
      @click.self="open = false"
      @keydown.esc="open = false"
    >
      <section
        class="inspection"
        tabindex="-1"
        role="dialog"
        aria-modal="true"
        :aria-label="name + '核查明细'"
      >
        <header>
          <h2>{{ name }}</h2>
          <span>{{ progress }}</span><button
            class="text"
            @click="open = false"
            aria-label="关闭明细"
          >
            <X />
          </button>
        </header>
        <div v-if="card.planned" class="filters">
          <select v-model="skill" @change="offset = 0">
            <option value="">全部 Skill</option>
            <option v-for="(label, id) in data?.skills" :value="id">
              {{ label }}
            </option>
          </select>
          <select v-model="filter" @change="offset = 0">
            <option value="">全部状态</option>
            <option value="high">重大问题</option>
            <option value="gap">必做缺口</option>
            <option v-for="(l, k) in labels" :value="k">{{ l }}</option>
          </select>
          <small>{{ data?.total ?? "…" }} 项</small>
        </div>
        <div class="records" :key="offset + '-' + skill + '-' + filter">
          <p v-if="card.expert">
            <b>{{ card.expert.summary }}</b>
          </p>
          <details v-if="card.expert?.limitations.length">
            <summary>审查边界 · {{ card.expert.limitations.length }}</summary>
            <p v-for="v of card.expert.limitations">{{ v }}</p>
          </details>
          <p v-if="card.expert">建议 · {{ card.expert.next_step }}</p>
          <p v-for="w in card.warnings" class="amber">{{ w }}</p>
          <p v-if="data?.legacy" class="legacy">{{ data.legacy }}</p>
          <p v-if="card.planned && data?.total === 0">无匹配检查项</p>
          <article v-for="x in data?.items" :key="x.check_id">
            <small
              >{{ x.skill }}　·　{{
                x.mode === "script" ? "脚本回传" : "模型陈述"
              }}　·　{{ x.check_id
              }}<template v-if="x.timing?.received"
                >　·　{{
                  new Date(x.timing.received).toLocaleTimeString("zh-CN")
                }}
                收到</template
              ></small
            >
            <h3>
              <span :class="x.result.status">{{
                labels[x.result.status]
              }}</span>{{ x.label }}
            </h3>
            <p>{{ x.result.basis }}</p>
            <div class="finding" v-for="f of x.findings">
              <b
                >{{ f.id }} ·
                {{ { high: "高", medium: "中", low: "低" }[f.impact] }}影响</b
              >　{{ f.claim }}
              <p>建议　{{ f.action }}</p>
            </div>
            <div class="cite" v-for="(e, i) of x.result.evidence">
              <button v-if="e.page" class="text" @click="locate(x, i)">
                {{ e.locator }} <ArrowUpRight />
              </button>
              <small v-else>{{ e.locator }} · 无页码</small>
              <p>{{ e.observation }}</p>
              <q v-if="e.quote">{{ e.quote }}</q>
            </div>
          </article>
          <p v-for="a in data?.artifacts">
            附件 · {{ a.name }}　{{ a.bytes }} B
          </p>
        </div>
        <footer v-if="!card.sealed">
          <template v-if="data?.total > 12"
            ><button :disabled="loading || !offset" @click="offset -= 12">
              上一页</button
            >{{ 1 + offset / 12 }} / {{ Math.ceil(data.total / 12)
            }}<button
              :disabled="loading || offset + 12 >= data.total"
              @click="offset += 12"
            >
              下一页
            </button></template
          >
          <a v-if="card.delivered" :href="bundle" download
            ><Download />下载完整报告</a
          >
        </footer>
      </section>
    </div>
  </Teleport>
</template>
<style scoped>
.seat-activity{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:6px 16px;margin:5px 0;font-size:14px}
.seat-activity small{font-variant-numeric:tabular-nums}
.trail-link{font-size:13px}

.expert-card {
  border-bottom: 1px solid var(--line);
  margin: 9px 0;
  padding: 0 0 12px;
  overflow-wrap: anywhere;
}
header,
footer,
.counts,
.filters,
.point,
h3,
a {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
header {
  padding: 0;
  border: none;
  height: auto;
  min-height: 32px;
}
header span,
h3 span {
  font-weight: 600;
  background: #e5efff;
  color: #1558b5;
  padding: 3px 9px;
  border-radius: 6px;
  font-size: 12px;
}
header small,
header button,
a {
  margin-left: auto;
}
.expert-card p {
  font-size: 15px;
  line-height: 1.65;
}
.meters {
  margin: 12px 0;
}
.counts {
  font-size: 13px;
  color: var(--sub);
  gap: 6px 14px;
}
.counts b {
  color: var(--ac);
}
.track {
  margin-top: 8px;
  height: 5px;
  border-radius: 6px;
  background: #eaf1fc;
  overflow: hidden;
}
.track div {
  background: #3077e5;
  height: 100%;
  transition: width 0.25s;
}
.point {
  flex-wrap: nowrap;
  align-items: baseline;
  margin: 6px 0;
}
i {
  width: 7px;
  height: 7px;
  background: #3883d7;
  flex: none;
  border-radius: 50%;
}
i.high {
  background: #c0462a;
}
i.medium {
  background: #d08010;
}
footer {
  border-top: 1px solid var(--line);
  margin-top: 10px;
  padding-top: 6px;
  font-size: 13px;
}
a {
  color: var(--ac);
  gap: 6px;
  text-decoration: none;
  padding: 6px 0;
}
a:hover {
  text-decoration: underline;
}
svg {
  height: 16px;
  width: 16px;
}
.scrim {
  position: fixed;
  inset: 0;
  background: #102f553d;
  display: flex;
  justify-content: flex-end;
  z-index: 90;
}
.inspection {
  background: white;
  box-shadow: -8px 0 24px #0001;
  width: min(600px, 100%);
  display: flex;
  flex-direction: column;
  padding: 0 24px 16px;
}
.inspection header {
  padding: 18px 0;
}
h2,
h3 {
  margin: 0;
}
.filters {
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.filters select {
  max-width: 40%;
  width: auto;
}
.records {
  overflow: auto;
  flex: 1;
  overflow-wrap: anywhere;
  padding: 8px 10px 0 0;
}
.legacy {
  white-space: pre-wrap;
}
article {
  padding: 18px 0;
  border-top: 1px solid var(--line);
}
article h3 {
  margin-top: 6px;
}
.records p {
  color: #2e4464;
  margin: 7px 0;
}
.cite,
.finding {
  margin: 10px 0;
  padding: 10px 14px;
  background: #f2f7ff;
  border-radius: 9px;
}
.finding {
  background: #fff6ee;
}
q {
  color: #435674;
  font-family: Georgia, serif;
}
.amber,
.records .amber,
.blocked,
.uncertain {
  color: #925000;
}
h3 .pass {
  background: #e3f7ef;
  color: #097353;
}
h3 .issue,
h3 .error,
.risk {
  background: #fff0e8;
  color: #ad401d;
}
@media (max-width: 640px) {
  .inspection {
    padding: 0 14px 10px;
  }
  .expert-card {
    padding: 10px;
  }
  .filters {
    gap: 6px;
  }
  footer {
    gap: 5px;
  }
  footer a {
    margin-left: 0;
  }
}
</style>
