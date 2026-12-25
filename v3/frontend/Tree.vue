<script setup>
import { ref, computed, onMounted } from "vue";
import { api, roles, safe, date, notify } from "./net";
import {
  Plus,
  KeyRound,
  Link2,
  RefreshCcw,
  UsersRound,
  Network,
  ShieldCheck,
  X,
} from "lucide-vue-next";
const props = defineProps(["me"]);
const trash = ref(false),
  role = ref(""),
  status = ref("");
const matches = (x) =>
  [x.name, x.real_name, x.display_name, x.space]
    .join(" ")
    .toLowerCase()
    .includes(q.value.toLowerCase()) &&
  (!role.value || x.level == role.value) &&
  (!status.value || Number(x.disabled) == status.value) &&
  !!x.deleted_at === trash.value;
const data = ref([]),
  q = ref(""),
  form = ref(),
  hidden = ref({}),
  link = ref("");
const groups = computed(() =>
  data.value
    .filter((x) => x.level === 1)
    .map((a) => ({
      ...a,
      children: data.value.filter(
        (m) => m.domain === a.domain && m.level === 2 && matches(m),
      ),
    }))
    .filter((a) => matches(a) || a.children.length),
);
function manage(x, op) {
  if (
    !confirm(
      x.name +
        " · " +
        x.total +
        " 篇投稿。" +
        (op === "delete"
          ? "移入回收站并撤销登录？保留历史投稿，已启动任务不自动取消。"
          : "恢复为停用状态？"),
    )
  )
    return;
  safe(async () => {
    await api("tree/" + op, { id: x.id });
    await load();
    notify("已更新");
  });
}
async function load() {
  data.value = await api("tree");
}
onMounted(() => safe(load));
function save() {
  safe(async () => {
    let b = form.value;
    await api(
      "tree/" + (b.id ? b.op || "reset" : props.me.level ? "member" : "domain"),
      b,
    );
    form.value = null;
    await load();
    notify("已保存");
  });
}
function invite(op) {
  if (op === "rotate" && !confirm("更换后原邀请链接立即失效，确定继续？"))
    return;
  safe(async () => {
    let x = await api("tree/" + op, {});
    link.value = location.origin + "/register?invite=" + x.invite;
    try {
      await navigator.clipboard.writeText(link.value);
      notify("注册链接已复制");
      link.value = "";
    } catch {
      notify("请复制邀请链接");
    }
  });
}
function toggle(x) {
  if (confirm((x.disabled ? "恢复" : "停用") + "账号 " + x.name + "？"))
    safe(async () => {
      await api("tree/toggle", x);
      await load();
    });
}
</script>
<template>
  <div class="bar wrap">
    <input
      class="grow"
      type="search"
      v-model="q"
      placeholder="搜索管理员、域或成员"
    /><select v-model="role">
      <option value="">全部角色</option>
      <option value="1">管理员</option>
      <option value="2">普通用户</option></select
    ><select v-model="status">
      <option value="">全部状态</option>
      <option value="0">已启用</option>
      <option value="1">已停用</option></select
    ><button :class="{ active: trash }" @click="trash = !trash">回收站</button
    ><template v-if="me.level === 1"
      ><button class="outline" @click="invite('invite')">
        <Link2 />复制邀请链接</button
      ><button title="更换邀请链接" @click="invite('rotate')">
        <RefreshCcw /></button></template
    ><button class="primary" @click="form = {}">
      <Plus />{{ me.level ? "创建成员" : "创建管理员" }}
    </button>
  </div>
  <input v-if="link" readonly :value="link" @focus="$event.target.select()" />
  <form class="panel stack" v-if="form" @submit.prevent="save">
    <div class="bar">
      <h2 class="grow">
        {{
          form.id
            ? "账号管理 · " + form.name
            : me.level
              ? "创建普通用户"
              : "新建域及管理员"
        }}
      </h2>
      <button type="button" @click="form = null"><X /></button>
    </div>
    <label v-if="!form.id && !me.level"
      >域名称<input required v-model.trim="form.space" /></label
    ><label v-if="form.op === 'move'"
      >移交未来投稿，历史投稿仍归原域<select
        required
        v-model="form.destination"
      >
        <option
          v-for="a in data.filter((x) => x.level === 1 && !x.disabled)"
          :value="a.domain"
        >
          {{ a.space }}
        </option>
      </select></label
    ><template v-if="!form.id || form.op === 'edit'"
      ><label>真实姓名<input v-model="form.real_name" /></label
      ><label>公开显示姓名<input v-model="form.display_name" /></label
      ><label>联系方式<input v-model="form.contact" /></label
      ><label
        >用户名<input v-model.trim="form.name" required /></label></template
    ><label v-if="!form.op"
      >新密码<input
        autocomplete="new-password"
        type="password"
        v-model="form.password"
        required
        minlength="10" /></label
    ><button class="primary">确认保存</button>
  </form>
  <div class="root" v-if="!me.level">
    <Network />平台管理 <span class="muted">{{ groups.length }} 个域</span>
  </div>
  <div :class="{ branch: !me.level }">
    <section class="panel tree" v-for="a in groups" :key="a.id">
      <div class="row mutedbg">
        <button @click="hidden[a.id] = !hidden[a.id]">
          <UsersRound /><b>{{ a.space }}</b> ·
          {{ a.children.length }} 名成员</button
        ><span class="grow" /><button @click="hidden[a.id] = !hidden[a.id]">
          {{ hidden[a.id] ? "展开" : "收起" }}
        </button>
      </div>
      <div class="row person caption">
        <span>账号</span><span>权限</span><span>投稿</span><span>最近登录</span
        ><span>管理</span>
      </div>
      <div
        class="row person"
        v-for="x in [
          ...(matches(a) ? [a] : []),
          ...(hidden[a.id] ? [] : a.children),
        ]"
      >
        <div class="bar" :class="{ indent: x.level === 2 }">
          <span class="avatar" :class="{ black: x.level === 1 }">{{
            x.name[0].toUpperCase()
          }}</span><b
            >{{ x.display_name || x.name
            }}<small>{{ x.real_name }} · {{ x.name }}</small></b
          ><small v-if="x.disabled">已停用</small>
        </div>
        <span>{{ roles[x.level] }}</span><span>{{ x.total }}</span
        ><span class="muted">{{ date(x.last_login) }}</span
        ><span class="bar" v-if="x.level > me.level"
          ><button v-if="x.deleted_at" @click="manage(x, 'restore')">
            还原</button
          ><template v-else
            ><button @click="form = { ...x, op: 'edit' }">编辑</button
            ><button
              v-if="!me.level && x.level === 2"
              @click="form = { ...x, op: 'move' }"
            >
              转域</button
            ><button
              title="重置密码"
              @click="form = { id: x.id, name: x.name }"
            >
              <KeyRound /></button
            ><button @click="toggle(x)">
              {{ x.disabled ? "恢复" : "停用" }}</button
            ><button @click="manage(x, 'delete')">删除</button></template
          ></span
        ><span v-else>自己</span>
      </div>
    </section>
  </div>
</template>
