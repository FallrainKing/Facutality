<script setup>
import { onMounted, onBeforeUnmount } from "vue";
import { useAgent } from "@copilotkit/vue";
const { agent } = useAgent({ agentId: "roundtable" });
const emit = defineEmits(["update"]);
const props = defineProps(["room"]);
let ended = false;
onBeforeUnmount(() => {
  ended = true;
  agent.value?.abortRun();
});
async function connect() {
  if (ended) return;
  if (!agent.value) {
    setTimeout(connect, 400);
    return;
  }
  const bot = agent.value;
  bot.threadId = props.room;
  try {
    await bot.runAgent(
      {},
      {
        onStateSnapshotEvent({ event }) {
          console.info(
            "AG-UI",
            event.type,
            event.snapshot.seq,
            event.snapshot.status,
          );
          emit("update", event.snapshot);
        },
      },
    );
  } catch (e) {
    if (!ended) console.warn("feed disconnected", e.name);
  }
  if (!ended) setTimeout(connect, 1800);
}
onMounted(connect);
</script>
<template><span hidden /></template>
