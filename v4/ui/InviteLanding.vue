<script setup>
import { ref, onMounted, computed } from "vue";
import { Feather, UsersRound, CircleAlert } from "lucide-vue-next";
const props = defineProps(["token", "desk", "api"]);
const emit = defineEmits(["auth", "cancel", "enter", "switch"]);
const info = ref(),
  error = ref(""),
  busy = ref(true);
const existing = computed(() =>
  props.desk?.workspaces.some((g) => g.id === info.value?.gid),
);
const registration = computed(() =>
  ["admin", "register"].includes(info.value?.kind),
);
onMounted(async () => {
  try {
    info.value = await props.api("invitations/preview", { token: props.token });
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
});
async function join() {
  busy.value = true;
  try {
    const result = await props.api("groups/join", { token: props.token });
    emit("enter", result.id);
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="landing">
    <section data-sensitive>
      <strong><Feather />Factuality</strong>
      <p v-if="!info && !error">正在核对邀请…</p>
      <template v-else-if="error">
        <CircleAlert />
        <h2>无法加入</h2>
        <p role="alert">{{ error }}</p>
      </template>
      <template v-else>
        <UsersRound />
        <p>
          {{ info.sender }} 邀请你{{
            info.kind === "admin" ? "注册管理员账号" : "加入课题组"
          }}
        </p>
        <h1>{{ info.group || "平台管理员" }}</h1>
        <template v-if="desk">
          <p>当前账号　{{ desk.me.display }} · {{ desk.me.name }}</p>
          <template v-if="existing"
            ><p>你已在此课题组</p>
            <button class="primary" @click="emit('enter', info.gid)">
              进入课题组
            </button></template
          >
          <p v-else-if="registration">此链接仅用于创建新账号。</p>
          <button v-else class="primary" :disabled="busy" @click="join">
            确认加入
          </button>
          <button class="text" @click="emit('switch')">切换账号</button>
        </template>
        <template v-else>
          <button
            v-if="!registration"
            class="primary"
            @click="emit('auth', 'login', info)"
          >
            登录并加入
          </button>
          <button
            v-if="info.kind !== 'join'"
            :class="{ primary: registration }"
            @click="emit('auth', 'register', info)"
          >
            {{ info.kind === "admin" ? "注册管理员账号" : "注册并加入" }}
          </button>
          <small v-else>此旧邀请仅支持已有账号登录。</small>
        </template>
      </template>
      <button class="text" @click="emit('cancel')">
        {{ desk ? "返回工作空间" : "返回登录" }}
      </button>
    </section>
  </div>
</template>
<style scoped>
.landing {
  position: fixed;
  inset: 0;
  background: #f7f8fa;
  display: flex;
  overflow: auto;
  padding: 20px;
}
section {
  margin: auto;
  max-width: 440px;
  width: 100%;
  background: white;
  border: 1px solid var(--line);
  border-radius: 15px;
  padding: clamp(22px, 5vw, 36px);
  text-align: center;
  display: grid;
  gap: 14px;
  overflow-wrap: anywhere;
}
strong {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 20px;
  margin-bottom: 18px;
  letter-spacing: -0.5px;
}
strong svg {
  width: 21px;
  height: 21px;
}
section > svg {
  width: 32px;
  height: 32px;
  margin: auto;
  color: var(--ac);
}
h1 {
  font-size: 24px;
  margin: -7px 0 13px;
}
p {
  color: var(--sub);
}
button:not(.text) {
  padding: 10px;
}
</style>
