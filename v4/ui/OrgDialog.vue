<script setup>
import { ref, onMounted } from "vue";
import { X } from "lucide-vue-next";
defineProps(["title"]);
defineEmits(["close"]);
const box = ref();
onMounted(() => box.value.showModal());
</script>
<template>
  <dialog ref="box" :aria-label="title" @cancel.prevent="$emit('close')">
    <div class="bar">
      <h2>{{ title }}</h2>
      <button
        type="button"
        aria-label="关闭"
        class="text"
        @click="$emit('close')"
      >
        <X />
      </button>
    </div>
    <slot />
  </dialog>
</template>
<style scoped>
dialog {
  width: min(460px, 94vw);
  max-height: 90dvh;
  border: 0;
  border-radius: 15px;
  padding: 25px;
  color: var(--ink);
  overflow-wrap: anywhere;
}
dialog::backdrop {
  background: #121b2d4a;
}
.bar {
  margin-bottom: 18px;
}
</style>
