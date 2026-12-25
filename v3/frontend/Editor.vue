<script setup>
import { useEditor, EditorContent } from "@tiptap/vue-3";
import StarterKit from "@tiptap/starter-kit";
import Placeholder from "@tiptap/extension-placeholder";
import {
  Bold,
  Italic,
  Heading2,
  List,
  Quote,
  Undo2,
  Redo2,
  Paperclip,
  X,
  ArrowUp,
} from "lucide-vue-next";
import { ref } from "vue";
const props = defineProps(["busy", "label", "placeholder"]);
const emit = defineEmits(["send"]);
const editor = useEditor({
  extensions: [
    StarterKit.configure({ link: false }),
    Placeholder.configure({ placeholder: () => props.placeholder }),
  ],
  editorProps: { attributes: { "aria-label": "正文" } },
});
const files = ref([]),
  pick = ref();
function attach(e) {
  files.value.push(...e.target.files);
  e.target.value = "";
}
function insert(text) {
  editor.value
    .chain()
    .focus()
    .insertContent({ type: "paragraph", content: [{ type: "text", text }] })
    .run();
}
function send() {
  if (props.busy) return;
  emit("send", { body: editor.value.getJSON(), files: files.value });
}
defineExpose({
  insert,
  dirty: () => files.value.length || (editor.value && !editor.value.isEmpty),
});
</script>
<template>
  <div
    class="editor"
    @keydown.ctrl.enter.prevent="send"
    @keydown.meta.enter.prevent="send"
  >
    <div class="bar tools">
      <button
        v-for="[Icon, func, tip, arg] in [
          [Bold, 'toggleBold', '加粗'],
          [Italic, 'toggleItalic', '斜体'],
          [Heading2, 'toggleHeading', '标题', { level: 2 }],
          [List, 'toggleBulletList', '列表'],
          [Quote, 'toggleBlockquote', '引用'],
          [Undo2, 'undo', '撤销'],
          [Redo2, 'redo', '恢复'],
        ]"
        :title="tip"
        @click="editor.chain().focus()[func](arg).run()"
      >
        <component :is="Icon" />
      </button>
    </div>
    <EditorContent :editor="editor" />
    <div class="bar wrap" v-if="files.length">
      <button class="file" v-for="(f, k) in files" @click="files.splice(k, 1)">
        {{ f.name }}<X />
      </button>
    </div>
    <div class="bar">
      <input hidden multiple ref="pick" type="file" @change="attach" /><button
        @click="pick.click()"
      >
        <Paperclip />添加附件</button
      ><span class="grow" /><button
        class="primary"
        :disabled="busy"
        @click="send"
      >
        {{ busy ? "提交中…" : label }}<ArrowUp />
      </button>
    </div>
  </div>
</template>
