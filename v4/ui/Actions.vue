<script setup>
import { ref, onMounted, onBeforeUnmount } from "vue";
import { Ellipsis } from "lucide-vue-next";
defineProps(["name"]);
const button = ref(),
  menu = ref();
function place() {
  if (!menu.value?.matches(":popover-open")) return;
  const rect = button.value.getBoundingClientRect(),
    box = menu.value.getBoundingClientRect();
  menu.value.style.left = Math.max(8, rect.right - box.width) + "px";
  menu.value.style.top =
    Math.max(
      6,
      rect.bottom + box.height + 6 > innerHeight
        ? rect.top - box.height - 4
        : rect.bottom + 4,
    ) + "px";
}
function toggle() {
  if (menu.value.matches(":popover-open")) return menu.value.hidePopover();
  menu.value.showPopover();
  place();
  menu.value.querySelector("button,a")?.focus({ preventScroll: true });
}
onMounted(() => {
  window.addEventListener("resize", place);
  window.addEventListener("scroll", place, true);
});
onBeforeUnmount(() => {
  window.removeEventListener("resize", place);
  window.removeEventListener("scroll", place, true);
});
</script>
<template>
  <button
    ref="button"
    class="more"
    :aria-label="'更多操作 · ' + name"
    @click="toggle"
  >
    <Ellipsis />
  </button>
  <div
    popover="auto"
    ref="menu"
    class="options"
    @keydown.esc="button.focus()"
    @click="menu.hidePopover()"
  >
    <slot />
  </div>
</template>
<style scoped>
.more {
  border-color: transparent;
  padding: 8px;
}
.options {
  position: fixed;
  inset: auto;
  margin: 0;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 5px;
  max-height: 80dvh;
  min-width: 165px;
  color: inherit;
}
.options :slotted(button),
.options :slotted(a) {
  display: flex;
  justify-content: flex-start;
  padding: 8px 12px;
  border: none;
  width: 100%;
  color: inherit;
  font-weight: 400;
}
.options :slotted(.danger) {
  color: #a52629;
}
.options :slotted(a:hover),
.options :slotted(button:hover) {
  background: var(--lite);
  text-decoration: none;
}
</style>
