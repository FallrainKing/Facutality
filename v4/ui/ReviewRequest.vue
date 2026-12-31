<script setup>
import { ref, computed } from "vue";

const props = defineProps(["entry", "room", "own", "busy"]);
const emit = defineEmits(["dispatch"]);
const edit = ref(false);
const person = ref("");
const text = ref(props.entry.body);
const sent = computed(() => props.room.events.find(
  x => x.kind === "question" && x.meta.pending === props.entry.seq,
));
const answered = computed(() => sent.value && props.room.events.some(
  x => x.kind === "reply" && x.meta.cmd === sent.value.meta.cmd,
));
function submit() {
  if (!person.value || !text.value.trim() || sent.value) return;
  emit("dispatch", {target:person.value, text:text.value.trim(), pending:props.entry.seq});
}
</script>

<template>
  <div class="review-request">
    <small v-if="sent">{{ answered ? "已答复" : "已转交" }} · {{ sent.meta.target_name }}</small>
    <template v-else>
      <small>未自动分派，已保留原文</small>
      <template v-if="own">
        <button class="text" v-if="!edit && room.status==='complete'" @click="edit=true">指定专家补查</button>
        <small v-else-if="room.status==='running'">报告生成后可指定专家补查</small>
        <form v-if="edit && room.status==='complete'" @submit.prevent="submit">
          <select v-model="person" required aria-label="补查专家">
            <option value="" disabled>选择补查专家</option>
            <option v-for="p in room.actors.slice(1)" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
          <textarea v-model="text" aria-label="补查问题" required rows="4" maxlength="131072"></textarea>
          <div class="row">
            <button type="button" @click="edit=false">取消</button>
            <button class="primary" :disabled="busy || !text.trim() || !person || text.length>131072">补查并更新报告</button>
          </div>
        </form>
      </template>
    </template>
  </div>
</template>

<style scoped>
.review-request { margin-top:8px; border-left:2px solid #d99828; padding-left:12px }
form { display:grid; gap:10px; margin:10px 0; max-width:600px }
textarea { width:100%; resize:vertical }
</style>
