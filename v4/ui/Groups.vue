<script setup>
import { onMounted, ref } from "vue";
const p = defineProps(["me", "api"]);
const emit = defineEmits(["switch", "notify", "refresh"]);
const reviewers = ref([]),
  groups = ref([]),
  name = ref(""),
  code = ref(""),
  invite = ref(""),
  busy = ref(false),
  filter = ref("");
async function load() {
  groups.value = await p.api("groups");
  if (p.me.lvl === 0) reviewers.value = await p.api("plaza/reviewers");
}
function assign(m) {
  const label = m.enabled ? "取消审核权限" : "授予公开资源审核权限";
  if (confirm(label + " · " + m.display + "？"))
    act(() => p.api("plaza/reviewers/" + m.id, { enabled: !m.enabled }));
}
async function act(fn) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
    await load();
    emit("refresh");
  } catch (e) {
    emit("notify", e.message);
  } finally {
    busy.value = false;
  }
}
onMounted(() => act(async () => {}));
async function join() {
  const res = await p.api("groups/join", { token: code.value });
  code.value = "";
  emit("switch", res.id);
}
async function create() {
  const res = await p.api("groups", { name: name.value });
  name.value = "";
  emit("switch", res.id);
}
async function change(g, m, action) {
  if (
    !confirm(
      "确认" +
        { promote: "设为管理员", demote: "改为普通成员", remove: "移出课题组" }[
          action
        ] +
        "「" +
        m.display +
        "」？",
    )
  )
    return;
  await p.api("groups/" + g.id + "/member", { id: m.id, action });
  if (m.id === p.me.id) emit("switch", "personal");
}
</script>
<template>
  <section class="directory">
    <div class="row wrap">
      <form class="row" @submit.prevent="act(join)">
        <input
          v-model.trim="code"
          required
          aria-label="入组码"
          placeholder="输入入组码"
        /><button :disabled="busy">加入课题组</button>
      </form>
      <form class="row" v-if="me.lvl < 2" @submit.prevent="act(create)">
        <input
          v-model.trim="name"
          required
          placeholder="课题组名称"
          maxlength="70"
        /><button :disabled="busy" class="primary">创建课题组</button>
      </form>
    </div>
    <label v-if="invite"
      >一次性入组码 · 24 小时有效<input
        readonly
        :value="invite"
        @click="$event.target.select()"
    /></label>
    <h2>我的课题组</h2>
    <p v-if="!groups.length && !busy">尚未加入课题组</p>
    <article v-for="g in groups" :key="g.id">
      <div class="bar wrap">
        <h3>
          {{ g.name }}　<small>{{ g.level === 2 ? "成员" : "管理员" }}</small>
        </h3>
        <div class="row">
          <button
            class="text"
            v-if="g.level < 2"
            :disabled="busy"
            @click="
              act(
                async () =>
                  (invite = (await api('groups/' + g.id + '/invite', {}))
                    .token),
              )
            "
          >
            生成入组码
          </button>
          <button v-if="g.id !== me.space" @click="emit('switch', g.id)">
            进入课题组</button
          ><small v-else>当前空间</small>
        </div>
      </div>
      <details v-if="g.members?.length">
        <summary>成员管理 · {{ g.members.length }}</summary>
        <input
          type="search"
          v-model="filter"
          placeholder="搜索成员"
          class="compact"
        />
        <div
          v-for="m in g.members.filter((x) =>
            (x.display + x.name).includes(filter),
          )"
          :key="m.id"
          class="bar wrap member"
        >
          <div>
            {{ m.display }}　<small
              >{{ m.level === 1 ? "管理员" : "普通成员"
              }}{{ m.active ? "" : " · 已停用" }}</small
            >
          </div>
          <div class="row" v-if="m.id !== me.id">
            <button
              class="text"
              @click="
                act(() => change(g, m, m.level === 1 ? 'demote' : 'promote'))
              "
            >
              {{ m.level === 1 ? "改为普通成员" : "设为管理员" }}
            </button>
            <button
              class="text danger"
              @click="act(() => change(g, m, 'remove'))"
            >
              移出
            </button>
          </div>
        </div>
      </details>
    </article>
    <details class="section" v-if="me.lvl === 0">
      <summary>
        公开资源审核员 · {{ reviewers.filter((x) => x.enabled).length }}
      </summary>
      <div class="bar member" v-for="m in reviewers" :key="m.id">
        <div>
          {{ m.display }}　<small>{{ m.name }}</small>
        </div>
        <button class="text" :disabled="busy" @click="assign(m)">
          {{ m.enabled ? "取消审核权限" : "设为审核员" }}
        </button>
      </div>
    </details>
  </section>
</template>
<style scoped>
.directory {
  max-width: 950px;
}
form.row {
  flex-wrap: nowrap;
  min-width: 0;
}
h2 {
  margin: 32px 0 12px;
}
article {
  padding: 16px 0;
  border-top: 1px solid var(--line);
}
summary {
  cursor: pointer;
  color: var(--sub);
  margin: 12px 0;
}
.member {
  padding: 10px 0;
}
input {
  min-width: 0;
}
</style>
