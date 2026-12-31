<script setup>
import {
  ref,
  reactive,
  computed,
  onMounted,
  onBeforeUnmount,
  nextTick,
} from "vue";
import { Feather, ArrowLeft, Eye, EyeOff, CheckCircle2 } from "lucide-vue-next";
const props = defineProps({
  api: Function,
  complete: Function,
  external: Boolean,
  invite: Object,
});
const emit = defineEmits(["clear-invite", "joined"]);
const target = ref();
const mode = ref("login"),
  stage = ref("start"),
  busy = ref(false),
  error = ref(""),
  showPassword = ref(false),
  remaining = ref(0),
  root = ref();
const form = reactive({
  name: "",
  email: "",
  token: "",
  display: "",
  pin: "",
  password: "",
  confirm: "",
  code: "",
});
const enrolling = computed(() => mode.value === "register"),
  signing = computed(() => mode.value === "login");
const title = computed(() =>
  stage.value === "done"
    ? enrolling.value
      ? "注册成功"
      : "密码已重置"
    : stage.value === "factor"
      ? "双重验证"
      : signing.value
        ? "登录"
        : stage.value === "verify"
          ? enrolling.value
            ? "完成注册"
            : "重置密码"
          : enrolling.value
            ? "注册"
            : "忘记密码",
);
let timer;
function clear() {
  error.value = "";
  showPassword.value = false;
  remaining.value = 0;
  stage.value = "start";
  for (const key of ["password", "confirm", "pin", "code"]) form[key] = "";
}
function navigate(next, replace = false) {
  const path = "#/" + next;
  if (location.hash !== path)
    history[replace ? "replaceState" : "pushState"](null, "", path);
  clear();
  mode.value = next;
  if (next !== "register") form.token = "";
  if (next === "forgot" && form.name.includes("@"))
    form.email = form.name.trim();
}
function readRoute() {
  const token = location.hash.slice(1);
  if (/^[A-Za-z0-9_-]{32}$/.test(token)) {
    navigate("register", true);
    form.token = token;
  } else {
    clear();
    mode.value = ["/register", "/forgot"].includes(token)
      ? token.slice(1)
      : "login";
  }
}
onMounted(() => {
  readRoute();
  window.addEventListener("hashchange", readRoute);
  timer = setInterval(() => {
    if (remaining.value > 0) remaining.value--;
  }, 1000);
});
onBeforeUnmount(() => {
  clearInterval(timer);
  window.removeEventListener("hashchange", readRoute);
});
async function run(fn) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    error.value = e.message;
    await nextTick();
    root.value
      ?.querySelector("[role=alert]")
      ?.scrollIntoView({ block: "nearest" });
  } finally {
    busy.value = false;
  }
}
async function legacy() {
  const result = await props.api("identity/login", {});
  location.assign(result.url);
}
async function sendCode() {
  if (enrolling.value) {
    form.token = props.invite?.token || form.token;
    target.value = await props.api("invitations/preview", {
      token: form.token,
    });
    if (target.value.kind === "join")
      throw Error("此旧邀请仅供已有账号使用，请登录后加入。");
  }
  await props.api(enrolling.value ? "register/code" : "recovery/code", {
    email: form.email,
    token: form.token,
  });
  stage.value = "verify";
  form.pin = "";
  remaining.value = 60;
  await nextTick();
  root.value?.querySelector("#pin")?.focus();
}
async function submit() {
  if (signing.value) {
    const auth = await props.api("login", {
      name: form.name,
      password: form.password,
      code: form.code,
    });
    if (auth.external) {
      form.password = "";
      return legacy();
    }
    if (auth.factor) {
      stage.value = "factor";
      showPassword.value = false;
      await nextTick();
      root.value?.querySelector("#factor")?.focus();
      return;
    }
    clear();
    if (["#/login", "#/register", "#/forgot"].includes(location.hash))
      history.replaceState(null, "", "#/dashboard");
    await props.complete();
    return;
  }
  if (stage.value === "start") return sendCode();
  if (form.password !== form.confirm) throw Error("两次输入的密码不一致");
  const result = await props.api(
    enrolling.value ? "register" : "recovery/reset",
    enrolling.value
      ? { ...form }
      : {
          email: form.email,
          pin: form.pin,
          password: form.password,
          confirm: form.confirm,
          code: form.code,
        },
  );
  if (enrolling.value) {
    emit("clear-invite");
    if (result.group) {
      try {
        const login = await props.api("login", {
          name: form.name,
          password: form.password,
        });
        if (login.ok) {
          clear();
          emit("joined", result.group);
          return;
        }
      } catch {
        /* Registration succeeded even if the separate login request failed. */
      }
    }
  }
  form.name = enrolling.value ? form.name : form.email;
  clear();
  form.token = "";
  stage.value = "done";
}
</script>
<template>
  <div class="entry-screen">
    <form ref="root" class="entry" @submit.prevent="run(submit)" data-sensitive>
      <div class="wordmark"><Feather />Factuality</div>
      <h1><CheckCircle2 v-if="stage === 'done'" />{{ title }}</h1>
      <p v-if="invite || (enrolling && stage === 'verify' && target)">
        {{
          (invite || target).group
            ? "加入课题组 · " + (invite || target).group
            : "注册管理员账号"
        }}
        <button
          v-if="invite && stage === 'start'"
          type="button"
          class="text"
          @click="
            form.token = '';
            target = null;
            emit('clear-invite');
          "
        >
          不使用此邀请
        </button>
      </p>
      <template v-if="stage === 'done'">
        <p>
          {{
            enrolling
              ? "邮箱验证已完成。使用用户名或邮箱登录。"
              : "其他设备已退出登录。请使用新密码登录。"
          }}
        </p>
        <button
          type="button"
          class="primary full"
          @click="navigate('login', true)"
        >
          返回登录
        </button>
      </template>
      <template v-else>
        <template v-if="stage === 'factor'">
          <p>请输入验证器中的动态码，或使用一次性恢复码。</p>
          <label for="factor">动态码或恢复码</label
          ><input
            id="factor"
            v-model.trim="form.code"
            required
            autocomplete="one-time-code"
          />
        </template>
        <template v-else-if="signing">
          <label for="login-id">账号或邮箱</label>
          <input
            id="login-id"
            v-model.trim="form.name"
            maxlength="254"
            autocomplete="username"
            autocapitalize="none"
            spellcheck="false"
            placeholder="请输入账号或已验证的邮箱"
            required
          />
        </template>
        <template v-else-if="stage === 'start'">
          <template v-if="enrolling && !invite">
            <label for="invite-token">邀请码</label>
            <input
              id="invite-token"
              v-model.trim="form.token"
              autocomplete="off"
              placeholder="输入邀请码或粘贴邀请链接"
              required
            />
          </template>
          <p v-else-if="!enrolling">
            输入账号已绑定的邮箱，获取重置密码的验证码。
          </p>
          <label for="email">邮箱</label>
          <input
            id="email"
            :aria-describedby="enrolling ? 'email-advice' : undefined"
            type="email"
            v-model.trim="form.email"
            placeholder="name@example.com"
            autocomplete="email"
            maxlength="254"
            required
          />
          <small id="email-advice" v-if="enrolling"
            >建议使用国内邮箱（如 QQ、163）或学校邮箱。Gmail
            可能延迟收到或收不到验证码。</small
          >
        </template>
        <template v-else>
          <p>
            {{
              enrolling
                ? "验证码已发送至"
                : "若该邮箱已绑定账号，验证码将发送至"
            }}
            <strong>{{ form.email }}</strong>，10 分钟内有效。
          </p>
          <label for="pin">邮箱验证码</label>
          <div class="paired">
            <input
              id="pin"
              v-model.trim="form.pin"
              placeholder="6 位数字"
              required
              maxlength="6"
              pattern="[0-9]{6}"
              inputmode="numeric"
              autocomplete="one-time-code"
            />
            <button
              type="button"
              :disabled="busy || remaining > 0"
              @click="run(sendCode)"
            >
              {{ remaining ? remaining + " 秒后重发" : "重新发送" }}
            </button>
          </div>
          <template v-if="enrolling">
            <div class="two">
              <label
                >用户名<input
                  v-model.trim="form.name"
                  autocomplete="username"
                  pattern="[A-Za-z0-9._\-]{3,48}"
                  title="3 至 48 位英文、数字、点、短横线或下划线"
                  required
                  placeholder="用于登录"
              /></label>
              <label
                >真实姓名<input
                  v-model.trim="form.display"
                  autocomplete="name"
                  required
                  maxlength="60"
                  placeholder="用于成员识别"
              /></label>
            </div>
            <small>用户名限 3 至 48 位英文、数字、点、短横线或下划线。</small>
          </template>
        </template>
        <template v-if="stage !== 'factor' && (signing || stage === 'verify')">
          <div class="paired caption">
            <label for="password">{{
              signing ? "密码" : enrolling ? "设置密码" : "新密码"
            }}</label>
            <button
              type="button"
              v-if="signing"
              class="text"
              :disabled="busy"
              @click="navigate('forgot')"
            >
              忘记密码
            </button>
          </div>
          <div class="password">
            <input
              id="password"
              :type="showPassword ? 'text' : 'password'"
              v-model="form.password"
              required
              :minlength="signing ? 1 : 12"
              :maxlength="signing ? undefined : 128"
              :autocomplete="signing ? 'current-password' : 'new-password'"
              :placeholder="signing ? '请输入密码' : '至少 12 个字符'"
            />
            <button
              type="button"
              :aria-label="showPassword ? '隐藏密码' : '显示密码'"
              @click="showPassword = !showPassword"
            >
              <EyeOff v-if="showPassword" /><Eye v-else />
            </button>
          </div>
          <template v-if="!signing">
            <label for="confirm">确认密码</label
            ><input
              id="confirm"
              type="password"
              v-model="form.confirm"
              autocomplete="new-password"
              required
              maxlength="128"
              placeholder="再次输入密码"
            />
            <template v-if="!enrolling"
              ><label for="second">动态码或恢复码</label
              ><input
                id="second"
                v-model.trim="form.code"
                placeholder="仅启用双重验证时填写"
                autocomplete="off"
            /></template>
          </template>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
        <button class="primary full" :disabled="busy">
          {{
            busy
              ? "处理中…"
              : signing
                ? stage === "factor"
                  ? "验证并登录"
                  : "登录"
                : stage === "start"
                  ? "获取验证码"
                  : enrolling
                    ? target?.group
                      ? "确认注册并加入"
                      : "完成注册"
                    : "确认重置"
          }}
        </button>
        <button
          type="button"
          class="full"
          v-if="signing && stage === 'start'"
          :disabled="busy"
          @click="navigate('register')"
        >
          注册
        </button>
        <button
          type="button"
          class="back"
          v-else
          :disabled="busy"
          @click="stage === 'verify' ? clear() : navigate('login')"
        >
          <ArrowLeft />{{
            stage === "verify"
              ? "修改邮箱" + (enrolling && !invite ? "或邀请码" : "")
              : "返回登录"
          }}
        </button>
        <details v-if="mode === 'forgot' && stage === 'start'">
          <summary>无法使用邮箱找回？</summary>
          <p>
            未绑定邮箱的账号，可登录后在「设置 →
            账户与安全」绑定。若已无法登录，请联系管理员核实身份。
          </p>
          <button type="button" v-if="external" @click="run(legacy)">
            前往原邮箱服务找回密码
          </button>
        </details>
      </template>
    </form>
  </div>
</template>
<style scoped>
.entry-screen {
  position: fixed;
  inset: 0;
  display: flex;
  overflow: auto;
  background: #f7f8fa;
  padding: clamp(14px, 4vh, 44px) 16px;
}
.entry {
  width: min(100%, 428px);
  margin: auto;
  padding: 32px 36px 35px;
  background: white;
  border: 1px solid #e1e4e9;
  border-radius: 16px;
  box-shadow: 0 2px 5px #18264405;
  overflow-wrap: anywhere;
  color: #1b1e25;
}
.wordmark,
h1,
.paired,
.back {
  display: flex;
  align-items: center;
  gap: 9px;
}
.wordmark {
  font-size: 20px;
  letter-spacing: -0.65px;
  font-weight: 660;
}
.wordmark svg {
  width: 21px;
  height: 21px;
}
h1 {
  font-size: 23px;
  font-weight: 640;
  line-height: 1.35;
  margin: 24px 0 18px;
}
h1 svg {
  color: #26734a;
  width: 24px;
  height: 24px;
}
label {
  font-size: 14px;
  font-weight: 560;
  display: block;
  margin: 16px 0 6px;
}
input {
  width: 100%;
  min-width: 0;
  height: 44px;
  font-size: 15px;
  padding: 9px 12px;
  border: 1px solid #cfd5df;
  border-radius: 8px;
  background: white;
  font-weight: 400;
}
input::placeholder {
  color: #86909f;
}
.paired {
  justify-content: space-between;
}
.paired button {
  flex: none;
}
.caption {
  margin: 16px 0 6px;
}
.caption label {
  margin: 0;
}
.caption button {
  font-weight: 500;
  font-size: 13px;
  padding: 0;
}
.full {
  width: 100%;
  height: 44px;
  font-size: 15px;
  margin-top: 12px;
}
.full.primary {
  margin-top: 24px;
}
.password {
  position: relative;
}
.password input {
  padding-right: 44px;
}
.password button {
  position: absolute;
  top: 3px;
  right: 2px;
  height: 38px;
  width: 39px;
  padding: 0;
  border: none;
  color: var(--sub);
  background: transparent;
}
.two {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.two label {
  margin-bottom: 0;
  min-width: 0;
}
.two input {
  margin-top: 6px;
}
p,
small,
details {
  font-size: 13px;
  color: var(--sub);
  margin: 6px 0 0;
  display: block;
  line-height: 1.65;
}
p[role="alert"] {
  color: #a72b1c;
  margin-top: 14px;
}
summary {
  cursor: pointer;
}
details {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}
details button {
  margin-top: 10px;
}
.back {
  border: none;
  margin: 12px auto -8px;
  font-size: 13px;
  color: var(--sub);
}
.back svg {
  width: 15px;
}
@media (max-width: 480px) {
  .entry {
    padding: 24px 21px 28px;
  }
  input {
    font-size: 16px;
  }
  .entry-screen {
    padding: 12px;
  }
  .two {
    grid-template-columns: 1fr;
    gap: 0;
  }
}
</style>
