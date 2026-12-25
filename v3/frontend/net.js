import { ref } from "vue";
export const toast = ref("");
let timer;
export function notify(t) {
  toast.value = t;
  clearTimeout(timer);
  timer = setTimeout(() => (toast.value = ""), 4200);
}
export async function api(path, b) {
  const form = b instanceof FormData;
  const r = await fetch("/api/" + path, {
    method: b ? "POST" : "GET",
    headers: {
      "x-facutality": "1",
      ...(form ? {} : { "Content-Type": "application/json" }),
    },
    body: form ? b : JSON.stringify(b),
  });
  if (r.status === 401) {
    location.assign("/");
    throw Error("登录已过期");
  }
  const x = await r.json().catch(() => null);
  if (!r.ok)
    throw Error(
      x?.detail ||
        (r.status === 413
          ? "文件过大，请缩小后重新提交"
          : "服务暂时不可用，请稍后重试"),
    );
  return x;
}
export async function safe(fn) {
  try {
    return await fn();
  } catch (e) {
    notify(e.message);
  }
}
export const roles = ["超级管理员", "管理员", "普通用户"];
export const states = {
  pending: "待评审",
  questioned: "提出问题",
  replied: "已回复",
  approved: "允许投稿",
  rejected: "拒绝投稿",
  archived: "历史归档",
  upload: "提交稿件",
  reply: "回复",
};
export const ai = {
  queued: "等待审查",
  running: "审查中",
  done: "审查成功",
  failed: "审查失败",
  cancelled: "已取消",
};
export const date = (n) =>
  n
    ? new Date(n).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
