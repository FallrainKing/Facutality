// Authenticated document reuse inside one browser session. No persistent blob store.
const entries = new Map();
export function clearPapers() {
  for (const e of entries.values()) e.task.destroy().catch(() => {});
  entries.clear();
}
export function acquire(key, create, policy) {
  if (policy === "off") return { task: create(), dispose: true };
  let e = entries.get(key);
  if (e) entries.delete(key);
  else {
    e = { task: create() };
    e.task.promise.catch(() => {
      if (entries.get(key) === e) entries.delete(key);
    });
  }
  entries.set(key, e);
  while (entries.size > 3) {
    const [k, v] = entries.entries().next().value;
    entries.delete(k);
    v.task.destroy().catch(() => {});
  }
  return e;
}
window.addEventListener("pagehide", clearPapers);
