<script setup>
import { ref } from "vue";
import { CopilotKitProvider } from "@copilotkit/vue/v2";
import Feed from "./Feed.vue";
const props = defineProps(["room", "workspace", "active"]);
const emit = defineEmits(["update", "verify", "report"]);
const stream = ref();
const headers = { "X-Workspace": props.workspace };
defineExpose({
  send(action) {
    if (!stream.value) throw Error("正在连接会议，请稍后发送");
    return stream.value.send(action);
  },
});
</script>
<template>
  <CopilotKitProvider
    runtime-url="/api/copilotkit"
    :headers="headers"
    :use-single-endpoint="false"
    :enable-inspector="false"
    :show-dev-console="false"
  >
    <Feed
      ref="stream"
      :room="room"
      :active="active"
      @update="emit('update', $event)"
      @verify="emit('verify')"
      @report="emit('report', $event)"
    />
  </CopilotKitProvider>
</template>
