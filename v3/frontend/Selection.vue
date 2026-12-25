<script setup>
import { ref, onMounted } from "vue";
import { api, notify, safe } from "./net";
const props = defineProps(["thread", "job"]),
  emit = defineEmits(["done", "change"]);
const items = ref([]),
  model = ref(""),
  skill = ref(""),
  op = ref("next");
onMounted(() =>
  safe(async () => {
    items.value = await api("library");
    pick();
  }),
);
function pick() {
  const pref = props.thread.prefs?.find(
    (x) => !!x.temporary === (op.value === "next"),
  );
  model.value =
    props.job?.profile ||
    pref?.model ||
    items.value.find((x) => x.kind === "model" && x.active)?.id;
  skill.value =
    props.job?.skill_id ||
    pref?.skill ||
    items.value.find((x) => x.kind === "skill" && x.active)?.id;
}
function save(clear = false) {
  if (!clear && (!model.value || !skill.value)) return notify("请完整选择组合");
  const b = clear ? {} : { model: model.value, skill: skill.value };
  if (props.job) return emit("change", b);
  safe(async () => {
    await api("work/" + props.thread.id + "/" + op.value, b);
    notify("审查配置已更新");
    emit("done");
  });
}
</script>
<template>
  <div class="bar wrap sub">
    <select v-if="!job" v-model="op" @change="pick">
      <option value="next">仅下次修订</option>
      <option value="owner">此投稿人</option>
    </select>
    <select aria-label="模型" v-model="model">
      <option
        v-for="x in items.filter((x) => x.kind === 'model')"
        :value="x.id"
      >
        {{ x.name }} · {{ x.id.slice(0, 6) }}
      </option>
    </select>
    <select aria-label="Skill" v-model="skill">
      <option
        v-for="x in items.filter((x) => x.kind === 'skill' && x.enabled)"
        :value="x.id"
      >
        {{ x.name }} · {{ x.id.slice(0, 6) }}
      </option>
    </select>
    <button class="outline" @click="save()">应用</button
    ><button @click="save(true)">恢复默认</button>
  </div>
</template>
