<script setup>
import { computed, ref } from "vue";
const props = defineProps({ skills: Array });
const selected = defineModel();
const search = ref("");
const visible = computed(() => {
  const q = search.value.toLowerCase().trim();
  return props.skills.filter((s) => s.name.toLowerCase().includes(q));
});
function includeVisible() {
  selected.value = [
    ...new Set([...selected.value, ...visible.value.map((x) => x.id)]),
  ];
}
</script>

<template>
  <div class="bar skill-header">
    <strong>绑定 Skill</strong>
    <small aria-live="polite"
      >已选 {{ selected.length }} / {{ skills.length }}</small
    >
    <div class="push" />
    <button
      type="button"
      class="text"
      @click="includeVisible"
      :disabled="!visible.length"
    >
      {{ search.trim() ? "全选匹配项" : "全选" }}
    </button>
    <button
      type="button"
      class="text"
      @click="selected = []"
      :disabled="!selected.length"
    >
      清空
    </button>
  </div>
  <input
    v-if="skills.length > 5"
    v-model="search"
    type="search"
    aria-label="搜索 Skill"
    placeholder="搜索 Skill"
    @keydown.enter.prevent
  />
  <div class="skill-options">
    <label v-for="s in visible" :key="s.id" class="check">
      <input type="checkbox" :value="s.id" v-model="selected" />
      <span>{{ s.name }}</span>
      <small v-if="s.data?.package">{{
        s.data.package.envelope
          ? "适配包"
          : s.data.package.executable
            ? "含脚本"
            : "Skill 包"
      }}</small>
    </label>
    <p v-if="!visible.length">
      {{
        skills.length
          ? "未找到匹配的 Skill"
          : "请先在 Skill 库中导入或新建 Skill"
      }}
    </p>
  </div>
</template>
<style scoped>
.skill-header {
  margin: 14px 0 6px;
}
.skill-options {
  max-height: min(32dvh, 320px);
  overflow: auto;
  overscroll-behavior: contain;
}
.check {
  overflow-wrap: anywhere;
}
.check input {
  flex: none;
}
.check small {
  white-space: nowrap;
  margin-left: auto;
}
</style>
