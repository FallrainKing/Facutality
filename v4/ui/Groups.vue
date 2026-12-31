<script setup>
import { computed, onMounted, ref } from "vue";
import {
  UserPlus,
  Plus,
  Search,
  UsersRound,
  LogIn,
  Check,
} from "lucide-vue-next";
import InvitationManager from "./InvitationManager.vue";
import Actions from "./Actions.vue";
import OrgDialog from "./OrgDialog.vue";
const p = defineProps(["me", "api"]);
const emit = defineEmits(["switch", "invite", "notify", "refresh"]);
const groups = ref([]),
  accounts = ref([]),
  selected = ref(""),
  area = ref("groups"),
  tab = ref("members"),
  invites = ref(),
  search = ref(""),
  role = ref(""),
  busy = ref(false),
  error = ref(""),
  modal = ref(""),
  input = ref(""),
  loaded = ref(false);
const current = computed(() =>
  groups.value.find((g) => g.id === selected.value),
);
const manager = computed(() => current.value?.level < 2);
const visible = computed(() =>
  (area.value === "accounts"
    ? accounts.value
    : current.value?.members || []
  ).filter(
    (m) =>
      (!role.value || role.value === m.level) &&
      [m.display, m.name, m.groups_list]
        .join(" ")
        .toLowerCase()
        .includes(search.value.toLowerCase()),
  ),
);
async function act(fn) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
async function load() {
  groups.value = await p.api("groups");
  if (!current.value)
    selected.value =
      groups.value.find((g) => g.id === p.me.space)?.id || groups.value[0]?.id;
  loaded.value = true;
}
function choose(id) {
  selected.value = id;
  tab.value = "members";
  search.value = role.value = error.value = "";
}
async function section(k) {
  if (k === "accounts") accounts.value = await p.api("groups/accounts");
  area.value = k;
  choose(selected.value);
}
function open(k) {
  error.value = "";
  modal.value = k;
  input.value = k === "rename" ? current.value.name : "";
}
async function submit() {
  const val = input.value.trim();
  if (!val) throw Error("请填写内容");
  if (modal.value === "join") {
    modal.value = "";
    emit("invite", val);
    return;
  }
  if (modal.value === "create") {
    const res = await p.api("groups", { name: val });
    choose(res.id);
  } else await p.api("domain/" + selected.value, { name: val });
  modal.value = "";
  await load();
  emit("refresh");
}
async function update(m, action) {
  const text = {
    promote: "设为本组管理员",
    demote: "改为普通成员",
    remove: "移出本组",
    account: m.active ? "停用平台账号" : "启用平台账号",
  }[action];
  if (
    !confirm(
      "确认对「" +
        m.display +
        "」执行「" +
        text +
        "」？" +
        (action === "account" ? "此操作影响全部课题组。" : ""),
    )
  )
    return;
  if (action === "account") {
    await p.api("member/" + m.id, {});
    await section("accounts");
  } else
    await p.api("groups/" + selected.value + "/member", { id: m.id, action });
  await load();
  emit("refresh");
  emit("notify", "已更新");
}
onMounted(() => act(load));
</script>
<template>
  <section class="directory">
    <div class="bar wrap topline">
      <div v-if="me.lvl === 0" class="tabs">
        <button
          :class="{ current: area === k }"
          v-for="(n, k) in {
            groups: '课题组管理',
            accounts: '组织账号',
            admin: '管理员邀请',
          }"
          :disabled="busy"
          @click="act(() => section(k))"
        >
          {{ n }}
        </button>
      </div>
      <div v-if="area === 'groups'" class="row wrap auxiliary">
        <button :disabled="busy" @click="open('join')">
          <LogIn />加入课题组
        </button>
        <button
          v-if="me.lvl < 2 && me.original"
          :disabled="busy"
          @click="open('create')"
        >
          <Plus />创建课题组
        </button>
      </div>
    </div>
    <p role="alert" v-if="error && !modal">{{ error }}</p>
    <InvitationManager
      v-if="area === 'admin'"
      admin
      visible
      :api="api"
      :me="me"
      @notify="(v) => emit('notify', v)"
    />
    <template v-else-if="loaded">
      <p v-if="!current && area === 'groups'" class="blank">
        尚未加入课题组。收到邀请后，点击「加入课题组」。
      </p>
      <div v-else :class="{ split: area === 'groups' && groups.length > 1 }">
        <nav
          v-if="groups.length > 1 && area === 'groups'"
          class="groupnav"
          aria-label="选择课题组"
        >
          <select
            class="compact-groups"
            aria-label="选择管理的课题组"
            :value="selected"
            @change="choose($event.target.value)"
          >
            <option v-for="g in groups" :key="g.id" :value="g.id">
              {{ g.name }} · {{ g.level === 2 ? "成员" : "管理员"
              }}{{ g.id === me.space ? " · 当前空间" : "" }}
            </option>
          </select>
          <h3>{{ me.lvl === 0 ? "全部课题组" : "我的课题组" }}</h3>
          <button
            v-for="g in groups"
            :key="g.id"
            :aria-pressed="selected === g.id"
            @click="choose(g.id)"
          >
            <UsersRound /><span
              >{{ g.name
              }}<small
                >{{ g.level === 2 ? "成员" : "管理员"
                }}{{ g.id === me.space ? " · 当前空间" : "" }}</small
              ></span
            >
          </button>
        </nav>
        <div class="rightpane">
          <template v-if="area === 'groups'">
            <div class="bar wrap">
              <h2>{{ current.name }}</h2>
              <div class="row wrap">
                <button
                  v-if="current.id !== me.space"
                  @click="emit('switch', current.id)"
                >
                  进入课题组
                </button>
                <button v-if="manager" class="primary" @click="invites.open()">
                  <UserPlus />邀请成员
                </button>
              </div>
            </div>
            <p v-if="!manager" class="membership">
              <Check />已加入 · 普通成员{{
                current.id === me.space ? " · 当前空间" : ""
              }}
            </p>
            <template v-else>
              <div class="tabs">
                <button
                  :class="{ current: tab === 'members' }"
                  @click="
                    tab = 'members';
                    act(load);
                  "
                >
                  成员 {{ current.members.length }}
                </button>
                <button
                  :class="{ current: tab === 'invites' }"
                  @click="
                    tab = 'invites';
                    invites.refresh();
                  "
                >
                  邀请管理 {{ invites?.count || "" }}
                </button>
                <button
                  :class="{ current: tab === 'settings' }"
                  @click="tab = 'settings'"
                >
                  课题组设置
                </button>
              </div>
              <InvitationManager
                ref="invites"
                :key="current.id"
                :group="current"
                :visible="tab === 'invites'"
                :api="api"
                :me="me"
                @notify="(v) => emit('notify', v)"
              />
              <div class="bar wrap settingsrow" v-if="tab === 'settings'">
                <div><small>课题组名称</small>{{ current.name }}</div>
                <button @click="open('rename')">修改名称</button>
              </div>
            </template>
          </template>
          <template
            v-if="area === 'accounts' || (manager && tab === 'members')"
          >
            <div class="tools">
              <label class="lookup"
                ><Search /><input
                  aria-label="搜索成员"
                  v-model.trim="search"
                  type="search"
                  placeholder="搜索姓名或账号"
              /></label>
              <select
                aria-label="角色筛选"
                v-if="area !== 'accounts'"
                v-model="role"
              >
                <option value="">全部角色</option>
                <option :value="1">管理员</option>
                <option :value="2">普通成员</option>
              </select>
            </div>
            <div class="gridline people headings">
              <span>姓名 / 账号</span><span>角色</span
              ><span>{{ area === "accounts" ? "所属课题组" : "加入时间" }}</span
              ><span>操作</span>
            </div>
            <div v-for="m in visible" :key="m.id" class="gridline people">
              <div class="row">
                <span class="personicon">{{ m.display.slice(0, 1) }}</span>
                <div>
                  {{ m.display }}
                  <small v-if="m.id === me.id" class="self">我</small
                  ><small>{{ m.name }}{{ m.active ? "" : " · 已停用" }}</small>
                </div>
              </div>
              <span>{{
                ["超级管理员", "管理员", "普通成员"][
                  area === "accounts" ? m.lvl : m.level
                ]
              }}</span>
              <span class="date">{{
                area === "accounts"
                  ? m.groups_list || "—"
                  : m.joined
                    ? new Date(m.joined).toLocaleDateString("zh-CN")
                    : "—"
              }}</span>
              <div class="action">
                <Actions v-if="m.id !== me.id" :name="m.display">
                  <button
                    v-if="area === 'accounts'"
                    @click="act(() => update(m, 'account'))"
                  >
                    {{ m.active ? "停用账号" : "启用账号" }}
                  </button>
                  <template v-else>
                    <button
                      @click="
                        act(() =>
                          update(m, m.level === 1 ? 'demote' : 'promote'),
                        )
                      "
                    >
                      {{ m.level === 1 ? "改为普通成员" : "设为管理员" }}
                    </button>
                    <button
                      class="danger"
                      @click="act(() => update(m, 'remove'))"
                    >
                      移出课题组
                    </button>
                  </template>
                </Actions>
              </div>
            </div>
            <p v-if="!visible.length" class="blank">没有匹配的成员</p>
          </template>
        </div>
      </div>
    </template>
    <OrgDialog
      v-if="modal"
      :title="
        { join: '加入课题组', create: '创建课题组', rename: '修改课题组名称' }[
          modal
        ]
      "
      @close="modal = ''"
    >
      <form @submit.prevent="act(submit)">
        <label v-if="modal === 'join'"
          >邀请链接或邀请码<input
            autofocus
            required
            v-model.trim="input"
            placeholder="粘贴邀请链接或输入邀请码"
        /></label>
        <label v-else
          >课题组名称<input
            autofocus
            required
            maxlength="70"
            v-model.trim="input"
        /></label>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="end">
          <button type="button" @click="modal = ''">取消</button
          ><button class="primary" :disabled="busy">
            {{
              modal === "join"
                ? "查看邀请"
                : modal === "create"
                  ? "创建"
                  : "保存"
            }}
          </button>
        </div>
      </form>
    </OrgDialog>
  </section>
</template>
<style>
.directory {
  min-width: 0;
  overflow-wrap: anywhere;
}
.directory .topline {
  margin-bottom: 25px;
}
.directory .auxiliary {
  margin-left: auto;
}
.directory .split {
  display: grid;
  grid-template-columns: minmax(166px, 21%) minmax(0, 1fr);
  gap: clamp(18px, 2.4vw, 36px);
}
.directory .rightpane {
  min-width: 0;
}
.directory .groupnav {
  padding: 7px 14px 20px 0;
  border-right: 1px solid var(--line);
  min-height: 55vh;
}
.directory .groupnav h3 {
  font-size: 13px;
  color: var(--sub);
  font-weight: 500;
  margin: 0 12px 12px;
}
.directory .groupnav button {
  display: flex;
  width: 100%;
  border: 0;
  white-space: normal;
  align-items: flex-start;
  text-align: left;
  justify-content: start;
  padding: 12px;
  gap: 10px;
  margin-bottom: 6px;
}
.directory .groupnav svg {
  margin-top: 2px;
}
.directory .groupnav [aria-pressed="true"] {
  color: var(--ac);
  background: #eef4fd;
}
.directory .tabs {
  padding: 0;
  margin-top: 9px;
}
.directory .tools {
  display: flex;
  gap: 10px;
  margin: 22px 0 18px;
  align-items: center;
  flex-wrap: wrap;
}
.directory .tools select {
  width: auto;
}
.directory .lookup {
  display: flex;
  align-items: center;
  flex: 1;
  min-width: 146px;
  max-width: 310px;
  position: relative;
  margin: 0;
}
.directory .lookup svg {
  position: absolute;
  left: 12px;
  color: var(--sub);
}
.directory .lookup input {
  padding-left: 38px;
  margin: 0;
  min-width: 0;
}
.directory .gridline {
  display: grid;
  align-items: center;
  gap: 12px;
  border-bottom: 1px solid var(--line);
  padding: 14px 10px;
}
.directory .people {
  grid-template-columns:
    minmax(140px, 1.4fr) minmax(84px, 0.7fr) minmax(92px, 1fr)
    44px;
}
.directory .headings {
  color: var(--sub);
  font-size: 13px;
  padding-block: 9px;
  background: #f8f9fb;
}
.directory .headings span:last-child,
.directory .action {
  text-align: right;
  justify-content: flex-end;
}
.directory small,
.directory .sub,
.directory .membership,
.directory .date {
  color: var(--sub);
}
.directory small {
  display: block;
  font-weight: 400;
  font-size: 12px;
}
.directory .personicon {
  background: var(--lite);
  color: var(--sub);
  border-radius: 50%;
  display: grid;
  place-items: center;
  flex: 0 0 34px;
  height: 34px;
}
.directory .self {
  display: inline;
  color: var(--ac);
}
.directory .settingsrow,
.directory .membership {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 22px;
}
.directory .blank {
  color: var(--sub);
  padding: 48px 0;
  text-align: center;
}
.directory .danger,
.directory [role="alert"] {
  color: #ab3225;
}
.directory dialog label {
  display: block;
  margin-top: 16px;
}
.directory dialog label input,
.directory dialog label .row {
  margin-top: 6px;
  min-width: 0;
}
.directory dialog .row input {
  margin: 0;
}
.directory .end {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  margin-top: 22px;
}
.directory .destination {
  font-weight: 600;
  margin: 12px 0;
}
.compact-groups {
  display: none;
}
@media (max-width: 1060px) {
  .directory .split {
    display: block;
  }
  .directory .groupnav {
    display: flex;
    min-height: 0;
    overflow: auto;
    border: none;
    padding: 0 0 16px;
    gap: 8px;
  }
  .directory .compact-groups {
    display: block;
    width: 100%;
    min-width: 0;
  }
  .directory .groupnav button,
  .directory .headings,
  .directory .groupnav h3 {
    display: none;
  }
}
@media (max-width: 660px) {
  .directory .auxiliary {
    margin-left: 0;
  }
  .directory .people {
    grid-template-columns: minmax(0, 1fr) auto 36px;
    gap: 4px;
  }
  .directory .date {
    grid-column: 1/3;
    grid-row: 2;
    font-size: 12px;
  }
  .directory .action {
    grid-column: 3;
    grid-row: 1;
  }
  .directory .tabs {
    gap: 15px;
  }
}
</style>
