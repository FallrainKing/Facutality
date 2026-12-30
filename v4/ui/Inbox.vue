<script setup>
import { computed, ref } from "vue";
import { Bell, Inbox, CheckCheck, ChevronRight } from "lucide-vue-next";
const props = defineProps({ data: Object, busy: Boolean });
const emit = defineEmits(["open", "read"]);
const filter = ref("all"),
  group = ref("");
const labels = {
  all: "全部",
  unread: "未读",
  task: "待办",
  share: "收到的分享",
  notice: "通知",
};
const targets = {
  report: "查看报告",
  room: "打开会话",
  library: "在库中查看",
  manage: "查看记录",
  browse: "查看资源",
};
const options = computed(
  () =>
    new Map(
      props.data.items.filter((x) => x.group).map((x) => [x.gid, x.group]),
    ),
);
const rows = computed(() =>
  props.data.items.filter(
    (x) =>
      (!group.value || group.value === x.gid) &&
      (filter.value === "all" ||
        filter.value === x.kind ||
        (filter.value === "unread" && !x.read)),
  ),
);
const date = (t) =>
  new Date(t).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
</script>
<template>
  <div class="bar wrap">
    <div class="tabs subnav">
      <button
        v-for="(label, k) in labels"
        :class="{ current: filter === k }"
        @click="filter = k"
      >
        {{ label
        }}<span v-if="k === 'task' && data.tasks">{{ data.tasks }}</span>
      </button>
    </div>
    <div class="row">
      <select v-if="options.size > 1" v-model="group" aria-label="筛选课题组">
        <option value="">全部课题组</option>
        <option v-for="[id, label] in options" :value="id">{{ label }}</option>
      </select>
      <button
        class="text"
        @click="emit('read')"
        :disabled="!data.unread || busy"
      >
        <CheckCheck />全部已读
      </button>
    </div>
  </div>
  <p role="alert" v-if="data.error">{{ data.error }}</p>
  <div v-if="!rows.length" class="empty">
    <Inbox />{{ data.loaded ? "暂无消息" : "正在加载" }}
  </div>
  <article v-for="x in rows" :key="x.id" :class="{ fresh: !x.read }">
    <span :aria-label="x.read ? '已读' : '未读'" class="dot"></span>
    <div>
      <strong>{{ x.title }}</strong
      ><small>{{ x.group ? x.group + " · " : "" }}{{ date(x.ts) }}</small>
    </div>
    <button
      class="text"
      v-if="x.target || !x.read"
      :disabled="busy"
      @click="emit('open', x)"
    >
      {{ x.kind === "task" ? "去审核" : targets[x.target] || "标为已读"
      }}<ChevronRight v-if="x.target" />
    </button>
  </article>
</template>
<style scoped>
article {
  display: grid;
  grid-template-columns: 10px minmax(0, 1fr) auto;
  align-items: center;
  gap: 14px;
  border-bottom: 1px solid var(--line);
  padding: 20px 6px;
  overflow-wrap: anywhere;
}
article strong {
  font-weight: 500;
  font-size: 15px;
}
.fresh strong {
  font-weight: 650;
}
.fresh .dot {
  background: var(--ac);
  border-radius: 50%;
  width: 8px;
  height: 8px;
}
small {
  display: block;
  color: var(--sub);
  margin-top: 5px;
}
.empty {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 10px;
  margin-top: 90px;
  color: var(--sub);
}
.tabs {
  max-width: 100%;
}
.row select {
  max-width: 180px;
}
@media (max-width: 600px) {
  .tabs {
    gap: 13px;
  }
  article {
    padding: 14px 0;
    gap: 8px;
  }
  article button {
    grid-column: 2;
    justify-self: start;
  }
}
</style>
