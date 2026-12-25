<script setup>
import { ref, onMounted } from "vue";
import { api, safe, notify, date } from "./net";
import {
  Plus,
  ArrowLeft,
  Download,
  Upload,
  Trash2,
  Check,
  Pencil,
} from "lucide-vue-next";
const props = defineProps(["me"]);
const emit = defineEmits(["saved"]);
const account = ref({ ...props.me });
function profile() {
  safe(async () => {
    const { real_name, display_name, contact } = account.value;
    await api("account", { real_name, display_name, contact });
    emit("saved");
    notify("已保存");
  });
}
const tab = ref(props.me.level === 1 ? "model" : "account"),
  items = ref([]),
  edit = ref(),
  old = ref(""),
  pw = ref(""),
  file = ref();
async function load() {
  if (props.me.level === 1) items.value = await api("library");
}
onMounted(() => safe(load));
function change() {
  safe(async () => {
    await api("password", { old: old.value, password: pw.value });
    location.assign("/");
  });
}
function start(x) {
  edit.value = x
    ? JSON.parse(JSON.stringify(x))
    : {
        name: "",
        kind: tab.value,
        config:
          tab.value === "model"
            ? {
                protocol: "responses",
                auth: "bearer",
                context: 131072,
                limit: 16384,
                timeout: 300,
                stream: true,
                include_usage: true,
              }
            : { prompt: "", format: "" },
      };
}
function save() {
  safe(async () => {
    await api("library", edit.value);
    edit.value = null;
    await load();
    notify("已保存");
  });
}
function apply(x, op) {
  if (
    confirm(
      op === "remove"
        ? "确认删除此配置？已创建的任务保留原配置。"
        : x.kind === "skill"
          ? "信任此 Skill 及附带脚本，并用于新任务？"
          : "设为本域新任务的默认接口？",
    )
  )
    safe(async () => {
      await api("library/" + x.id + "/" + op, {});
      await load();
    });
}
function pack(e) {
  let f = new FormData();
  for (let p of e.target.files) f.append("files", p);
  e.target.value = "";
  safe(async () => {
    let ids = await api("import", f);
    await load();
    notify("已导入 " + ids.length + " 个 Skill，请确认后启用");
  });
}
</script>
<template>
  <div class="bar tabs">
    <template v-if="me.level === 1"
      ><button
        v-for="(label, k) in { model: '模型接口', skill: '审查 Skill' }"
        @click="
          tab = k;
          edit = null;
        "
        :class="{ active: tab === k }"
      >
        {{ label }}
      </button></template
    ><button
      @click="
        tab = 'account';
        edit = null;
      "
      :class="{ active: tab === 'account' }"
    >
      个人资料与安全
    </button>
  </div>
  <form v-if="tab === 'account'" class="panel stack" @submit.prevent="profile">
    <h2>个人资料</h2>
    <div class="grid">
      <label
        >真实姓名<input maxlength="128" v-model="account.real_name" /></label
      ><label
        >公开显示姓名<input
          maxlength="128"
          v-model="account.display_name" /></label
      ><label
        >联系方式<input maxlength="128" v-model="account.contact"
      /></label>
    </div>
    <button class="primary">保存资料</button>
  </form>
  <form class="panel stack" v-if="tab === 'account'" @submit.prevent="change">
    <h2>修改登录密码</h2>
    <label>原密码<input type="password" required v-model="old" /></label
    ><label
      >新密码<input
        type="password"
        required
        minlength="10"
        placeholder="至少 10 位"
        v-model="pw" /></label
    ><button class="primary">保存并重新登录</button>
  </form>
  <template v-else-if="!edit">
    <div class="bar wrap">
      <h2 class="grow">{{ me.space }}</h2>
      <template v-if="tab === 'skill'"
        ><input
          type="file"
          hidden
          multiple
          accept=".md,.zip"
          ref="file"
          @change="pack"
        /><button class="outline" @click="file.click()">
          <Upload />导入 ZIP / MD
        </button></template
      ><button class="primary" @click="start()">
        <Plus />新建{{ tab === "model" ? "模型" : " Skill" }}
      </button>
    </div>
    <div class="panel">
      <div v-if="!items.some((x) => x.kind === tab)" class="empty">
        尚未配置
      </div>
      <div class="row wrap" v-for="x in items.filter((x) => x.kind === tab)">
        <div class="grow">
          <b>{{ x.name }}</b>
          <small style="display: inline"
            >{{ x.id.slice(0, 6) }}
            {{
              tab === "model"
                ? x.config.protocol === "messages"
                  ? "Claude Code"
                  : "Codex"
                : ""
            }}</small
          >
          <span v-if="x.active" class="tag approved">已启用</span
          ><small>{{
            tab === "skill"
              ? x.files + " 个包内文件"
              : x.config.protocol +
                " · " +
                x.config.model +
                " · 输出 " +
                x.config.limit
          }}</small>
        </div>
        <small v-if="x.last_call"
          >最近调用 {{ date(x.last_call.created) }} ·
          {{ x.last_call.error || x.last_call.returned || "型号未知" }}
          {{ x.last_call.http ? "HTTP " + x.last_call.http : "" }}</small
        >
        <button v-if="!x.active" @click="apply(x, 'select')">
          <Check />启用</button
        ><a title="下载 ZIP" v-if="tab === 'skill'" :href="'/api/skill/' + x.id"
          ><Download /></a
        ><button title="编辑" @click="start(x)"><Pencil /></button
        ><button title="删除" @click="apply(x, 'remove')"><Trash2 /></button>
      </div>
    </div>
  </template>
  <form v-else class="stack panel" @submit.prevent="save">
    <div class="bar">
      <button type="button" @click="edit = null"><ArrowLeft />返回</button
      ><b
        >{{ edit.id ? "编辑" : "新增"
        }}{{ tab === "model" ? "模型" : " Skill" }}</b
      >
    </div>
    <label>名称<input v-model.trim="edit.name" required /></label>
    <template v-if="tab === 'model'">
      <div class="grid">
        <label
          >接口协议<select v-model="edit.config.protocol">
            <option value="responses">OpenAI Responses · Codex</option>
            <option value="chat">OpenAI Chat · Codex</option>
            <option value="messages">Anthropic Messages · Claude Code</option>
          </select></label
        ><label
          >鉴权方式<select v-model="edit.config.auth">
            <option value="bearer">Bearer</option>
            <option value="api_key">x-api-key</option>
          </select></label
        >
      </div>
      <label
        >服务地址<input
          type="url"
          required
          v-model.trim="edit.config.url"
          placeholder="https://…/v1"
      /></label>
      <div class="grid">
        <label
          >允许的型号别名<input
            :value="edit.config.aliases?.join(', ')"
            @change="
              edit.config.aliases = $event.target.value
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean)
            "
            placeholder="用英文逗号分隔" /></label
        ><label
          >模型 ID<input required v-model.trim="edit.config.model" /></label
        ><label
          >API Key<input
            type="password"
            autocomplete="new-password"
            v-model="edit.config.key"
            :placeholder="edit.has_key ? '••••••••  留空保留原密钥' : ''"
        /></label>
        <label
          v-for="(v, k) in {
            limit: '最大输出 tokens',
            context: '上下文 tokens',
            timeout: '请求超时（秒）',
          }"
          >{{ v }}<input type="number" required v-model.number="edit.config[k]"
        /></label>
        <label v-if="edit.config.protocol === 'chat'"
          >输出字段<select v-model="edit.config.token_field">
            <option>max_tokens</option>
            <option>max_completion_tokens</option>
          </select></label
        >
      </div>
      <div class="bar wrap">
        <label
          v-for="(v, k) in {
            stream: '流式响应',
            strict_model: '校验型号',
            require_usage: '必须返回用量',
            no_thinking: '关闭思考',
          }"
          ><input type="checkbox" v-model="edit.config[k]" />{{ v }}</label
        >
      </div>
    </template>
    <template v-else
      ><label
        >SKILL.md<textarea
          rows="13"
          required
          v-model="edit.config.prompt"
        /></label
      ><label>报告格式<textarea v-model="edit.config.format" /></label
    ></template>
    <button class="primary">保存配置</button>
  </form>
</template>
