<script setup>
import { CopilotKitProvider, HttpAgent } from "@copilotkit/vue";
import Feed from "./Feed.vue";
const props = defineProps(["room"]);
const agents = {
  roundtable: new HttpAgent({ url: "/api/rooms/" + props.room + "/feed" }),
};
const emit = defineEmits(["update"]);
</script>
<template>
  <CopilotKitProvider :self-managed-agents="agents" :show-dev-console="false"
    ><Feed :room="room" @update="emit('update', $event)"
  /></CopilotKitProvider>
</template>
