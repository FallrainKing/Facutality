<script setup>
import { computed, nextTick, onMounted, ref } from "vue";
import { KeyRound, ShieldCheck, Mail, Monitor } from "lucide-vue-next";

const p = defineProps(["api", "identity", "me"]);
const emit = defineEmits(["notify", "updated"]);
const info = ref(),
  busy = ref(false),
  display = ref(p.me.display);
const dialog = ref(),
  action = ref(""),
  error = ref("");
const password = ref(""),
  code = ref(""),
  seed = ref(""),
  codes = ref([]);
const mail = ref(""),
  sent = ref(false),
  pin = ref("");
const token = ref(""),
  nextPassword = ref(""),
  confirmation = ref("");
const title = computed(
  () =>
    ({
      password: "修改密码",
      factor: info.value?.mfa ? "关闭双重验证" : "启用双重验证",
      link: "绑定邮箱",
      codes: "保存恢复码",
    })[action.value],
);
const submitLabel = computed(() => {
  if (busy.value) return "提交中…";
  if (action.value === "link") return sent.value ? "确认绑定" : "获取验证码";
  if (token.value) return "确认修改";
  if (seed.value) return "确认绑定";
  if (action.value === "factor" && info.value.mfa) return "确认关闭";
  return "验证身份";
});

async function load() {
  info.value = await p.api("security");
}
async function run(fn) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    if (!action.value) return emit("notify", e.message);
    if (token.value && e.status === 403) {
      token.value = nextPassword.value = confirmation.value = "";
      await focusInput();
    }
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
async function focusInput() {
  await nextTick();
  dialog.value?.querySelector("input, button")?.focus();
}
async function open(which) {
  action.value = which;
  await nextTick();
  dialog.value.showModal();
  await focusInput();
}
function close() {
  dialog.value.close();
  mail.value = pin.value = "";
  sent.value = false;
  password.value = code.value = seed.value = "";
  token.value = nextPassword.value = confirmation.value = "";
  action.value = error.value = "";
  codes.value = [];
}
async function profile() {
  await p.api("settings", { display: display.value.trim() });
  display.value = display.value.trim();
  emit("updated");
  emit("notify", "个人资料已保存");
}
async function submit() {
  const credentials = { password: password.value, code: code.value };
  if (action.value === "link") {
    if (!sent.value) {
      await p.api("security/mail/code", { ...credentials, email: mail.value });
      sent.value = true;
      password.value = code.value = "";
      await focusInput();
    } else {
      await p.api("security/mail/confirm", {
        email: mail.value,
        pin: pin.value,
      });
      close();
      await load();
      emit("notify", "邮箱已验证，可以使用邮箱登录");
    }
    return;
  }
  if (action.value === "password") {
    if (!token.value) {
      const result = await p.api("security/password/verify", credentials);
      password.value = code.value = "";
      token.value = result.token;
      await focusInput();
      return;
    }
    if (nextPassword.value !== confirmation.value) {
      error.value = "两次输入的新密码不一致";
      return;
    }
    await p.api("security/password/change", {
      token: token.value,
      password: nextPassword.value,
      confirm: confirmation.value,
    });
    close();
    emit("notify", "密码已修改，其他设备已退出登录");
  } else {
    const op = info.value.mfa ? "disable" : seed.value ? "confirm" : "begin";
    const result = await p.api("security/factor/" + op, credentials);
    if (op === "begin") {
      seed.value = result.seed;
      await focusInput();
      return;
    }
    if (op === "confirm") {
      password.value = code.value = seed.value = "";
      action.value = "codes";
      codes.value = result.codes;
      await focusInput();
    } else {
      close();
      emit("notify", "已关闭双重验证");
    }
  }
  await load();
}
async function revoke(device) {
  if (device) await p.api("security/device/" + device, null, "DELETE");
  else await p.api("logout-others", {});
  emit("notify", device ? "设备已退出登录" : "其他设备已退出登录");
  await load();
}
onMounted(() => run(load));
</script>

<template>
  <section class="preferences account">
    <h2>个人资料</h2>
    <form @submit.prevent="run(profile)">
      <p>用户名　{{ me.name }}</p>
      <label for="profile-name">真实姓名</label>
      <div class="row profile">
        <input
          id="profile-name"
          autocomplete="name"
          v-model="display"
          maxlength="69"
          required
        />
        <button
          :disabled="busy || !display.trim() || display.trim() === me.display"
        >
          保存资料
        </button>
      </div>
    </form>
    <template v-if="info">
      <h2>登录与安全</h2>
      <template v-if="info.local">
        <div class="setting">
          <KeyRound aria-hidden="true" />
          <div>
            <h3>登录密码</h3>
            <p>修改前需验证当前密码{{ info.mfa ? "和动态码" : "" }}。</p>
          </div>
          <button :disabled="busy" @click="open('password')">修改密码</button>
        </div>
        <div class="setting">
          <ShieldCheck aria-hidden="true" />
          <div>
            <h3>双重验证</h3>
            <p>
              {{
                info.mfa
                  ? "已启用验证器，登录时需提供动态码。"
                  : "未启用。可通过验证器保护密码登录。"
              }}
            </p>
          </div>
          <button :disabled="busy" @click="open('factor')">
            {{ info.mfa ? "关闭验证" : "绑定验证器" }}
          </button>
        </div>
        <div class="setting">
          <Mail aria-hidden="true" />
          <div>
            <h3>登录与找回邮箱</h3>
            <p>
              {{
                info.email
                  ? info.email + " · 已验证"
                  : "验证后可使用邮箱登录和找回密码。"
              }}
            </p>
          </div>
          <button v-if="!info.email" :disabled="busy" @click="open('link')">
            绑定邮箱
          </button>
        </div>
      </template>
      <div v-else class="setting">
        <Mail aria-hidden="true" />
        <div>
          <h3>邮箱登录</h3>
          <p>密码和双重验证由邮箱登录服务管理。忘记密码时可在登录页找回。</p>
        </div>
        <a
          v-if="identity.account"
          :href="identity.account"
          target="_blank"
          rel="noopener noreferrer"
          >管理账户</a
        >
      </div>
      <div class="bar devices">
        <h2>登录设备</h2>
        <button
          v-if="info.devices.some((d) => !d.current_login)"
          class="text"
          :disabled="busy"
          @click="run(() => revoke())"
        >
          退出其他设备
        </button>
      </div>
      <div class="setting" v-for="d in info.devices" :key="d.device">
        <Monitor aria-hidden="true" />
        <div>
          <h3>
            {{
              d.agent
                .match(/Edg|Chrome|Firefox|Safari/)?.[0]
                ?.replace("Edg", "Edge") || "浏览器"
            }}
          </h3>
          <p>{{ new Date(d.started).toLocaleString("zh-CN") }}</p>
        </div>
        <small v-if="d.current_login">当前设备</small>
        <button v-else :disabled="busy" @click="run(() => revoke(d.device))">
          退出登录
        </button>
      </div>
    </template>
    <p v-else-if="busy" role="status">正在加载安全设置…</p>
    <button v-else @click="run(load)">重新加载安全设置</button>

    <dialog
      ref="dialog"
      aria-labelledby="security-title"
      @cancel.prevent="!busy && close()"
    >
      <form v-if="action" @submit.prevent="run(submit)" data-sensitive>
        <h2 id="security-title">{{ title }}</h2>
        <template v-if="action === 'codes'">
          <p>
            双重验证已启用。恢复码仅显示一次，每个码只能使用一次，请离线保存。
          </p>
          <pre data-sensitive>{{ codes.join("\n") }}</pre>
        </template>
        <template v-else-if="action === 'link' && sent">
          <p>验证码已发送至 {{ mail }}，10 分钟内有效。</p>
          <label
            >邮箱验证码<input
              required
              inputmode="numeric"
              pattern="[0-9]{6}"
              maxlength="6"
              autocomplete="one-time-code"
              v-model.trim="pin"
          /></label>
          <small>未收到？请检查垃圾邮件，或在 60 秒后重新开始绑定。</small>
        </template>
        <template v-else-if="token">
          <p>第 2 步，共 2 步 · 设置新密码</p>
          <p>请在 5 分钟内完成。改密后其他设备将退出登录。</p>
          <label
            >新密码（至少 12 位）<input
              type="password"
              v-model="nextPassword"
              autocomplete="new-password"
              minlength="12"
              required
          /></label>
          <label
            >确认新密码<input
              type="password"
              v-model="confirmation"
              autocomplete="new-password"
              minlength="12"
              required
          /></label>
        </template>
        <template v-else>
          <p v-if="action === 'password'">第 1 步，共 2 步 · 验证身份</p>
          <label v-else-if="action === 'link'"
            >邮箱<input
              type="email"
              v-model.trim="mail"
              required
              autocomplete="email"
              placeholder="name@example.com"
          /></label>
          <p v-else-if="info.mfa">
            关闭后，现有恢复码将失效，其他设备将退出登录。
          </p>
          <p v-else-if="seed">
            在验证器中手动添加以下密钥，输入生成的 6 位动态码。
          </p>
          <p v-else>
            验证当前密码后，即可添加验证器。绑定成功后，其他设备将退出登录。
          </p>
          <code v-if="seed" data-sensitive>{{ seed }}</code>
          <label v-else
            >当前密码<input
              type="password"
              v-model="password"
              autocomplete="current-password"
              required
          /></label>
          <label v-if="info.mfa || seed">
            {{ seed ? "动态码" : "动态码或恢复码" }}
            <input v-model.trim="code" autocomplete="one-time-code" required />
          </label>
        </template>
        <p v-if="error" role="alert" class="danger">{{ error }}</p>
        <div class="buttons">
          <button
            v-if="action === 'codes'"
            type="button"
            class="primary"
            @click="close"
          >
            已保存
          </button>
          <template v-else>
            <button type="button" :disabled="busy" @click="close">取消</button>
            <button class="primary" :disabled="busy">{{ submitLabel }}</button>
          </template>
        </div>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
.account {
  max-width: 660px;
  overflow-wrap: anywhere;
}
.account > h2,
.devices {
  margin: 26px 0 6px;
}
.account > h2:first-child {
  margin-top: 10px;
}
.profile {
  flex-wrap: nowrap;
}
.profile input {
  min-width: 0;
}
.setting {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 14px;
  padding: 16px 0;
  border-bottom: 1px solid var(--line);
}
.setting svg,
p:not(.danger) {
  color: var(--sub);
}
.setting p {
  font-size: 13px;
  margin: 2px 0 0;
}
dialog {
  width: min(430px, calc(100% - 32px));
  padding: 24px;
  border: 1px solid var(--line);
  border-radius: 14px;
  color: var(--ink);
}
dialog::backdrop {
  background: #111c305e;
}
dialog input {
  margin-top: 6px;
}
.buttons {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 24px;
}
code,
pre {
  display: block;
  padding: 12px;
  background: var(--lite);
  border-radius: 8px;
}
@media (max-width: 450px) {
  .setting {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 10px;
  }
  .setting svg {
    display: none;
  }
}
</style>
