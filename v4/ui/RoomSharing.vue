<script setup>
import { ref, onMounted } from "vue";
import { X, LockKeyhole, Search, UserRoundCheck } from "lucide-vue-next";

const props = defineProps({ room: Object, api: Function, grouped: Boolean });
const emit = defineEmits(["close", "changed"]);
const dialog = ref(),
  input = ref(),
  name = ref(""),
  target = ref(),
  readers = ref([]),
  busy = ref(false),
  error = ref(""),
  notice = ref("");
const url = "rooms/" + props.room.id + "/sharing";
async function request(action, person) {
  if (busy.value) return;
  busy.value = true;
  error.value = notice.value = "";
  try {
    const result = await props.api(
      url,
      action
        ? { action, name: person?.name ?? name.value.trim(), id: person?.id }
        : undefined,
    );
    if (action === "find") {
      if (readers.value.some((x) => x.id === result.id))
        notice.value = "此用户已获得查看权限";
      else target.value = result;
      return;
    }
    readers.value = result;
    if (action) {
      notice.value =
        action === "share"
          ? "已分享给 " + person.display
          : "已撤销对 " + person.display + " 的分享";
      target.value = null;
      name.value = "";
      emit("changed");
    }
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
onMounted(() => {
  dialog.value.showModal();
  input.value.focus();
  request();
});
</script>
<template>
  <dialog ref="dialog" aria-labelledby="share-title" @close="emit('close')">
    <div class="bar">
      <h2 id="share-title">分享会话</h2>
      <button class="text" aria-label="关闭分享" @click="dialog.close()">
        <X />
      </button>
    </div>
    <div class="subject">{{ room.title }}</div>
    <p>
      接收人可查看全部消息、后续追问和执行记录，也能下载原文、附件与报告。撤销后已下载的副本仍会保留。
    </p>
    <form class="row" @submit.prevent="request('find')">
      <input
        ref="input"
        aria-label="接收人用户名"
        v-model="name"
        @input="
          target = null;
          error = notice = '';
        "
        autocomplete="off"
        autocapitalize="none"
        spellcheck="false"
        maxlength="64"
        :readonly="busy"
        placeholder="输入完整用户名"
      />
      <button :disabled="busy || !name.trim()"><Search />查找</button>
    </form>
    <small v-if="grouped">可分享给本课题组成员或超级管理员。</small>
    <div v-if="target" class="target bar">
      <div>
        <strong>{{ target.display }}</strong><small>{{ target.name }}</small>
      </div>
      <button
        class="primary"
        :disabled="busy"
        @click="request('share', target)"
      >
        确认分享
      </button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <section v-if="readers.length">
      <h3><UserRoundCheck />已分享 · {{ readers.length }}</h3>
      <div v-for="x in readers" :key="x.id" class="person bar">
        <div>
          <strong>{{ x.display }}</strong><small
            >{{ x.name }} · {{ x.active ? "只读" : "已停用" }}</small
          >
        </div>
        <button
          class="text danger"
          :disabled="busy"
          @click="request('revoke', x)"
        >
          撤销分享
        </button>
      </div>
    </section>
    <div v-else-if="!busy && !error" class="private">
      <LockKeyhole />仅自己可见
    </div>
  </dialog>
</template>
<style scoped>
dialog {
  width: min(460px, 94vw);
  padding: 22px;
  max-height: 85dvh;
  border: 1px solid var(--line);
  border-radius: 16px;
  color: var(--ink);
  overflow-wrap: anywhere;
  margin: auto;
}
dialog::backdrop {
  background: rgb(19 28 40 / 30%);
}
h2,
h3,
p {
  margin: 0;
}
h2 {
  font-size: 18px;
}
h3,
.private {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 14px;
}
.subject {
  margin-top: 14px;
  font-weight: 600;
}
p,
small,
.private {
  color: var(--sub);
}
p {
  margin: 6px 0 16px;
}
small {
  display: block;
  margin-top: 4px;
}
button {
  flex: none;
}
input {
  flex: 1;
  min-width: 0;
}
.target {
  padding: 12px;
  background: var(--lite);
  border-radius: 10px;
  margin-top: 16px;
}
.private,
section {
  border-top: 1px solid var(--line);
  padding-top: 16px;
  margin-top: 18px;
}
.person {
  margin-top: 12px;
}
[role="alert"] {
  color: #9d2a1c;
  margin: 12px 0 0;
}
[role="status"] {
  color: #177151;
  margin: 12px 0 0;
}
</style>
