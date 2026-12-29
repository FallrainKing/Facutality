<script setup>
import { ref, onMounted } from "vue";
const p = defineProps(["api", "identity", "info"]);
const emit = defineEmits(["notify", "update"]);
const password = ref(""),
  code = ref(""),
  seed = ref(""),
  codes = ref([]),
  busy = ref(false);
async function load() {
  emit("update", await p.api("security"));
}
async function run(fn) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
    await load();
  } catch (e) {
    emit("notify", e.message);
  } finally {
    busy.value = false;
  }
}
async function factor() {
  const op = p.info.mfa ? "disable" : seed.value ? "confirm" : "begin";
  if (op === "disable" && !confirm("关闭验证器并使恢复码失效？")) return;
  const result = await p.api("security/factor/" + op, {
    password: password.value,
    code: code.value,
  });
  seed.value = result.seed || "";
  codes.value = result.codes || [];
  if (!seed.value) {
    code.value = "";
    password.value = "";
    emit("notify", op === "confirm" ? "已启用双重验证" : "已关闭双重验证");
  }
}
onMounted(() => run(async () => {}));
</script>
<template>
  <section class="preferences" v-if="info">
    <form v-if="info.local" @submit.prevent="run(factor)">
      <div class="bar">
        <h2>验证器</h2>
        <small>{{ info.mfa ? "已启用" : "未启用" }}</small>
      </div>
      <template v-if="codes.length"
        ><p>每个恢复码仅可登录一次。离开此页后无法再次查看，请离线保存。</p>
        <pre data-sensitive>{{ codes.join("\n") }}</pre>
        <button type="button" @click="codes = []">已保存</button></template
      >
      <template v-else>
        <label
          >当前密码<input
            type="password"
            autocomplete="current-password"
            required
            v-model="password"
        /></label>
        <p v-if="seed">在验证器中添加基于时间的密钥</p>
        <code v-if="seed" data-sensitive>{{ seed }}</code>
        <label v-if="info.mfa || seed"
          >动态码或恢复码<input
            required
            v-model.trim="code"
            autocomplete="one-time-code"
        /></label>
        <button class="section" :disabled="busy">
          {{ info.mfa ? "关闭双重验证" : seed ? "确认绑定" : "绑定验证器" }}
        </button>
      </template>
    </form>
    <template v-else
      ><h2>邮箱与双重验证</h2>
      <p>登录时使用已验证邮箱和验证器。可在邮箱登录页找回密码。</p></template
    >
    <h2>登录设备</h2>
    <div class="bar device" v-for="d in info.devices" :key="d.device">
      <div>
        {{
          d.agent.match(/Edg|Chrome|Firefox|Safari/)?.[0] || "浏览器"
        }}　<small>{{ new Date(d.started).toLocaleString("zh-CN") }}</small>
      </div>
      <small v-if="d.current_login">当前设备</small>
      <button
        v-else
        @click="run(() => api('security/device/' + d.device, null, 'DELETE'))"
      >
        退出
      </button>
    </div>
  </section>
</template>
<style scoped>
h2 {
  margin: 24px 0 8px;
}
.device {
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
}
code {
  overflow-wrap: anywhere;
}
</style>
