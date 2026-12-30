<script setup>
import { computed, ref } from "vue";
import { ArrowRight, LockKeyhole } from "lucide-vue-next";

const props = defineProps({ readOnly: Boolean, report: String });
const emit = defineEmits(["continue"]);
const question = ref("");
const include = ref(false);
const body = computed(
  () =>
    question.value.trim() +
    (include.value && props.report ? "\n\n引用综合报告\n" + props.report : ""),
);
const tooLong = computed(() => [...body.value].length > 131072);
function proceed(event) {
  if (event.isComposing || event.keyCode === 229 || event.shiftKey) return;
  event.preventDefault();
  if (question.value.trim() && !tooLong.value) emit("continue", body.value);
}
</script>
<template>
  <div class="next-question">
    <textarea
      v-model="question"
      rows="2"
      aria-label="新会话问题"
      placeholder="输入问题，在自己的新会话中继续"
      @keydown.enter="proceed"
    ></textarea>
    <small v-if="tooLong" role="alert"
      >超过 131,072 字，请缩短问题或取消引用后粘贴选段。</small
    >
    <div class="row wrap">
      <small
        ><LockKeyhole v-if="readOnly" />{{
          readOnly ? "原会话只读" : "会话已结束"
        }}</small
      >
      <label v-if="report"
        ><input type="checkbox" v-model="include" />引用综合报告</label
      >
      <button :disabled="!question.trim() || tooLong" @click="proceed">
        转到新会话<ArrowRight />
      </button>
    </div>
  </div>
</template>
<style scoped>
.next-question {
  flex: none;
  margin: 8px auto 14px;
  width: min(var(--chat-max), 100% - 2 * var(--chat-gutter));
  padding: 12px 14px;
  border: 1px solid #cbd2dc;
  border-radius: 14px;
  background: white;
}
.next-question:focus-within {
  border-color: var(--ac);
}
textarea:focus-visible {
  outline: none;
}
textarea {
  display: block;
  resize: none;
  width: 100%;
  border: 0;
  padding: 0;
  outline: none;
  min-height: 0;
  margin-bottom: 6px;
}
small,
label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--sub);
  font-size: 13px;
}
label {
  cursor: pointer;
}
input {
  width: 15px;
  height: 15px;
  margin: 0;
  accent-color: var(--ac);
}
button {
  margin-left: auto;
  padding: 6px 10px;
  font-size: 13px;
}
button:enabled {
  color: white;
  background: var(--ink);
}
svg {
  width: 15px;
  height: 15px;
}
[role="alert"] {
  color: #9c2919;
}
@container (max-width: 405px) {
  .next-question {
    padding: 9px;
  }
  .row {
    gap: 6px;
  }
  button {
    padding: 5px 7px;
  }
  small,
  label,
  button {
    font-size: 12px;
  }
}
</style>
