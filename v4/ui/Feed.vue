<script setup>
import { onMounted, onBeforeUnmount, ref, watch } from "vue";
import { useAgent } from "@copilotkit/vue/v2";

// One read-only observation stream, and a distinct short-lived agent for
// authenticated commands. A reconnect can only replay the observation stream.
const { agent } = useAgent({ agentId: "roundtable" });
const { agent: composer } = useAgent({ agentId: "composer" });
const emit = defineEmits(["update", "verify", "report"]);
const props = defineProps(["room", "active"]);
const connection = ref(""), activity = ref("");
const labels = {
  exec: "执行脚本", read: "读取资料", view: "查看原件", list: "查看文件",
  fetch: "查阅资料", write: "写入文件", delegate: "委派复核", finish: "提交答复",
};
let ended = false, busy = false, retry, running, pending, reopen = false;
onBeforeUnmount(() => {
  ended = true;
  clearTimeout(retry);
  running?.abortRun();
  composer.value?.abortRun();
});

async function connect(force = false) {
  if (ended || (!props.active && !force)) return;
  if (busy) {
    if (force) reopen = true;
    return;
  }
  clearTimeout(retry);
  const bot = agent.value;
  if (!bot) {
    retry = setTimeout(() => connect(force), 500);
    return;
  }
  busy = true;
  running = bot;
  let terminal = false, denied = false;
  const room = props.room;
  const after = room.events.at(-1)?.seq || 0;
  const progress = Object.fromEntries((room.native || []).map(r => [r.id, r.progress?.length || 0]));
  const texts = new Map();
  try {
    connection.value = "连接会议…";
    bot.threadId = room.id;
    bot.setMessages([]);
    bot.setState({});
    await bot.runAgent(
      { forwardedProps: { room: room.id, after, version: room.version, progress } },
      {
        onRunStartedEvent() {
          connection.value = "实时同步";
          console.info("AG-UI", "RUN_STARTED", "after", after);
        },
        onStepStartedEvent({event}) {
          console.info("AG-UI", event.type);
        },
        onToolCallStartEvent({event}) {
          activity.value = labels[event.toolCallName] || "工具执行";
        },
        onToolCallResultEvent({event}) {
          const info = JSON.parse(event.content);
          activity.value = info.actor + " · " + activity.value + (info.ok ? "完成" : "未完成");
          console.info("AG-UI", event.type, info.ok);
        },
        onTextMessageEndEvent({event, textMessageBuffer}) {
          texts.set(event.messageId, textMessageBuffer);
          console.info("AG-UI", event.type, textMessageBuffer.length);
        },
        onCustomEvent({event}) {
          if (!ended && event.name === "report.available") emit("report", event.value.version);
        },
        onStateChanged({state}) {
          const m = state?.meeting;
          if (ended || !m || m.room !== room.id) return;
          const events = m.events.map(e => {
            if (!e.messageId) return e;
            const body = texts.get(e.messageId);
            if (body === undefined) throw Error("消息不完整，重新连接");
            texts.delete(e.messageId);
            return {...e, body};
          });
          emit("update", {...m, events});
          console.info("AG-UI", "STATE_DELTA", m.seq, m.status, events.length);
          if (!m.more && ["failed","stopped","complete"].includes(m.status)) terminal = true;
        },
        onRunErrorEvent({event}) {
          denied = event.code === "ACCESS";
          console.warn("AG-UI", event.type, event.code);
        },
        onRunFinishedEvent({event}) {
          console.info("AG-UI", event.type, event.result?.status);
        },
      },
    );
  } catch (e) {
    if (!ended && !terminal) console.warn("AG-UI disconnected", e.name);
  } finally {
    busy = false;
    running = null;
    if (!ended) {
      if (reopen && terminal) {
        reopen = false;
        retry = setTimeout(() => connect(true), 0);
      } else if (!terminal || denied) {
        emit("verify");
        connection.value = "同步中断，正在重连…";
        retry = setTimeout(() => connect(force), 2400);
      } else {
        connection.value = activity.value = "";
      }
    }
  }
}
watch(() => props.active, value => { if (value) connect(); });
onMounted(() => connect());

async function send(request) {
  // The composer can mount before the CopilotKit runtime advertises its agents.
  // Wait only for readiness. Never retry a submitted message.
  if (!composer.value) {
    await new Promise(resolve => {
      const done = () => { clearTimeout(timer); stop(); resolve(); };
      const stop = watch(composer, bot => { if (bot) done(); });
      const timer = setTimeout(done, 5000);
    });
  }
  if (ended) throw Error("会话已切换，消息未发送");
  const bot = composer.value;
  if (!bot) throw Error("正在连接会议，请稍后发送");
  const {text, ...action} = request;
  const fingerprint = JSON.stringify(request);
  // If the connection drops after commit, retrying the unchanged draft will
  // carry the original command id, so it cannot enqueue a second model job.
  if (pending?.fingerprint !== fingerprint) pending = {fingerprint, id: crypto.randomUUID()};
  action.cmd = pending.id;
  bot.threadId = props.room.id;
  bot.setMessages([{role: "user", id: pending.id, content: text}]);
  let answer;
  try {
    await bot.runAgent({forwardedProps: {room: props.room.id, action}}, {
      onCustomEvent({event}) {
        if (event.name === "command.result") answer = event.value;
      },
    });
  } catch {
    if (!answer) emit("verify");
  }
  if (!answer) throw Error("发送状态未确认，保留原文重试可避免重复提交");
  pending = null;
  if (!answer.ok) throw Error(answer.message || "消息未被接收");
  console.info("AG-UI", "command.accepted");
  if (!props.active) connect(true);
}
defineExpose({send});
</script>
<template>
  <div v-if="connection && (active || connection.includes('中断'))" class="live-status" role="status">
    <span :class="{ connected: connection === '实时同步' }">{{ connection }}</span>
    <small v-if="activity && active && !Object.values(room.cards || {}).some(c=>c.sealed)">{{ activity }}</small>
  </div>
</template>
<style scoped>
.live-status { color: var(--sub); font-size: 12px; line-height: 1.65; margin-bottom: 9px; }
.live-status span { display: flex; align-items: center; gap: 7px; }
.live-status span::before { content: ""; width: 6px; height: 6px; background: #c98318; border-radius: 50%; }
.live-status .connected::before { background: #13855e; }
.live-status small { display: block; margin-top: 4px; overflow-wrap: anywhere; }
</style>
