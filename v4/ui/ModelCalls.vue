<script setup>
import { computed, ref } from "vue";
const props = defineProps({
  calls: Array,
  dt: Function,
  stepLabel: Function,
});
const states = {
  sending: "请求中",
  ok: "已响应",
  empty: "空响应",
  unknown: "结果未确认",
  not_sent: "未发送",
  failed: "请求失败",
};
const protocols = {
  chat: "OpenAI Chat",
  responses: "OpenAI Responses",
  messages: "Anthropic Messages",
};
const filter = ref("");
const count = (value) =>
  Number.isSafeInteger(value) && value >= 0 ? value : undefined;
// Project only presentation fields. Provider receipt IDs, deployment identifiers,
// message hashes, URLs and complete request metadata are never shown.
function modelName(value) {
  if (
    !value ||
    /(?:^|[/\s])(?:sk-|resp_|req_|call_|chatcmpl-|msg_)|:\/\/|@|\b(?:\d{1,3}\.){3}\d{1,3}\b|[\da-f]{8,}|[\da-f]{4,}-[\da-f]{4}-[\da-f]{4}-/i.test(
      value,
    )
  )
    return "—";
  return value;
}
const actionNames = new Map(Object.entries({
  list: "目录", read: "读取", exec: "命令", fetch: "检索", view: "看图",
  write: "写入", entry: "入口脚本", delegate_work_to_coworker: "委派",
  ask_question_to_coworker: "提问", load_skill: "加载技能",
  speak:"发言",read_meeting:"读取发言",read_report:"读取终答",recall:"检索记录",remember:"保存进度",finish: "交付",
}));
const entries = computed(() =>
  props.calls
    .map((call, i) => {
      const d = call.details || {};
      return {
        key: i,
        time: props.dt(call.ts),
        actor: call.actor,
        label: d.context_summary ? "上下文摘要" : props.stepLabel(d.attempted_step || call.step),
        executor: d.framework === "Pi" ? "Pi" : d.framework === "CrewAI" && d.crew_call ? "CrewAI" : "",
        actions: Array.isArray(d.tool_names)
          ? [...new Set(d.tool_names.map(k => actionNames.get(k)).filter(Boolean))].join("、")
          : "",
        model: modelName(call.actual),
        protocol: protocols[d.protocol],
        state: call.state,
        tools: count(d.native_tools),
        requested: count(d.function_calls),
        tokens: count(call.tokens),
        input: count(d.input),
        output: count(d.output),
        seconds:
          call.state !== "sending" && call.elapsed != null
            ? (call.elapsed / 1000).toFixed(1)
            : null,
      };
    })
    .reverse(),
);
const enabled = computed(() => entries.value.filter((c) => c.tools > 0).length);
const requests = computed(() =>
  entries.value.reduce((sum, c) => sum + (c.requested || 0), 0),
);
const empty = computed(
  () => entries.value.filter((c) => c.state === "empty").length,
);
const hasDefinitions = computed(() =>
  entries.value.some((c) => c.tools != null),
);
const hasRequests = computed(() =>
  entries.value.some((c) => c.requested != null),
);
const visible = computed(() =>
  entries.value.filter((c) => {
    if (!filter.value) return true;
    if (filter.value === "enabled") return c.tools > 0;
    if (filter.value === "requested") return c.requested > 0;
    return c.state === filter.value;
  }),
);
</script>
<template>
  <section class="model-calls">
    <div class="row wrap call-stats">
      <h3>模型请求</h3>
      <small v-if="filter">{{ visible.length }} / {{ calls.length }} 次</small>
      <small v-else>{{ calls.length }} 次</small>
      <small v-if="hasDefinitions">启用原生工具 {{ enabled }} 次</small>
      <small v-if="hasRequests">请求动作 {{ requests }} 次</small>
      <small v-if="empty" class="warning">空响应 {{ empty }} 次</small>
      <div class="push" />
      <select class="compact" v-model="filter" aria-label="筛选模型请求">
        <option value="">全部请求</option>
        <option v-if="hasDefinitions" value="enabled">启用原生工具</option>
        <option v-if="hasRequests" value="requested">请求工具动作</option>
        <option value="empty">空响应</option>
        <option value="unknown">结果未确认</option>
        <option value="not_sent">未发送</option>
        <option value="failed">请求失败</option>
      </select>
    </div>
    <div
      class="list"
      :key="filter"
      role="region"
      aria-label="模型请求记录"
      tabindex="0"
    >
      <table>
        <thead>
          <tr>
            <th>时间</th>
            <th>执行人</th>
            <th>任务</th>
            <th>实际响应模型</th>
            <th>响应状态</th>
            <th v-if="hasDefinitions || hasRequests">原生工具</th>
            <th>用量（tokens）</th>
            <th>耗时</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="c in visible"
            :key="c.key"
            :data-state="c.state"
            :data-native-tools="c.tools"
            :data-function-calls="c.requested"
          >
            <td>{{ c.time }}</td>
            <td>{{ c.actor }}</td>
            <td>{{ c.label }}<small v-if="c.executor">{{ c.executor }}</small></td>
            <td>
              {{ c.model }}<small v-if="c.protocol">{{ c.protocol }}</small>
            </td>
            <td
              :class="{
                warning: ['empty', 'unknown', 'failed'].includes(c.state),
              }"
            >
              {{ states[c.state] || "待确认" }}
              <small v-if="c.state === 'empty'">未执行工具</small>
            </td>
            <td v-if="hasDefinitions || hasRequests">
              <template v-if="c.tools != null">{{
                c.tools ? "启用 " + c.tools + " 项" : "未启用"
              }}</template>
              <small v-if="c.requested">{{ c.actions || "请求动作" }} × {{ c.requested }}</small>
            </td>
            <td>
              {{ c.state === "not_sent" ? "—" : c.tokens?.toLocaleString("zh-CN") ?? "未知" }}
              <small v-if="c.input != null || c.output != null"
                >输入 {{ c.input ?? "—" }} · 输出 {{ c.output ?? "—" }}</small
              >
            </td>
            <td>{{ c.seconds == null ? "—" : c.seconds + " s" }}</td>
          </tr>
        </tbody>
      </table>
      <p class="empty" v-if="!visible.length">
        {{ calls.length ? "没有匹配的请求" : "暂无请求" }}
      </p>
    </div>
  </section>
</template>
<style scoped>
.call-stats {
  margin-top: 18px;
  gap: 7px 15px;
}
.call-stats h3 {
  margin: 0;
}
.list {
  max-height: min(60dvh, 640px);
  margin-top: 10px;
}
.list th {
  position: sticky;
  top: 0;
  z-index: 1;
}
.list th,
.list td {
  padding: 11px 13px;
}
.list td small {
  display: block;
}
.warning {
  color: #a24415;
}
</style>
