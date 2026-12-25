"use strict";
// markdown-it 15.2.1, served locally. Build Vue nodes from tokens, never compile
// model output or pass it to innerHTML. Remote images must not issue requests.
const Reports = (() => {
  const md = markdownit({ html: false, linkify: false, typographer: false });
  const tags = new Set("p h1 h2 h3 h4 h5 h6 strong em s ul ol li blockquote table thead tbody tr th td".split(" "));
  const citation = /\b[A-Z]{1,4}\d{3,}\b|第\s*\d+(?:\s*[/、,，–—-]\s*\d+)*\s*页|\bp{1,2}\.\s*\d+(?![\d.])/gi;

  function display(value, files = [], markdown = false) {
    if (typeof value !== "string") return value;
    const names = new Map(files.filter(f => f.name).map(f => {
      const same = files.filter(v => v.name === f.name);
      const suffix = same.length > 1 ? "（" + (same.indexOf(f)+1) + "）" : "";
      return [f.alias, f.name + suffix];
    }));
    return value.replace(/(?<![A-Za-z0-9_.-])\d{2,}\.[A-Za-z0-9]+(?![A-Za-z0-9_-])/g, key => {
      const name = names.get(key);
      if (!name) return key;
      return markdown ? name.replace(/[\\\[\]()*_~<>#|`]/g, "\\$&") : name;
    });
  }

  function concerns(r) {
    if (!r?.formal) return null;
    return new Set([...r.formal.matchAll(/^##\s+Concern\s+(F-\d+)\b/gmi)].map(x => x[1])).size;
  }

  function index(report, files) {
    const aliases = new Set(files.map(f => f.alias));
    const pages = new Set((report?.coverage?.pages || []).map(p => p.file + ":" + p.page));
    const pdfNames = new Set((report?.coverage?.pages || []).map(p => p.file).filter(f => /\.pdf$/i.test(f)));
    const anchors = [], findings = new Map();
    const usable = a => aliases.has(a.file) && Number.isInteger(a.page) && a.page > 0 &&
      (!pages.size || pages.has(a.file + ":" + a.page));
    for (const f of report?.findings || []) {
      const refs = (f.anchors || []).filter(usable).map((a, i) => ({
        ...a, id: "issue-" + f.id + "-" + i, title: f.id + " · " + f.title, kind: "issue",
      }));
      if (refs.length) findings.set(f.id, refs);
      anchors.push(...refs);
    }
    const source = report?.formal || report?.interpretation || "";
    const tokens = md.parse(source, {});
    let serial = 0;
    for (const t of tokens) {
      if (t.type !== "inline") continue;
      const names = [...new Set(t.content.match(/\b\d+\.pdf\b/gi) || [])];
      const file = names.length === 1 ? names[0] : !names.length && aliases.size === 1 && pdfNames.size === 1 ? files[0].alias : "";
      let inLink = false;
      for (const child of t.children) {
        if (child.type === "link_open") inLink = true;
        if (child.type === "link_close") inLink = false;
        if (inLink || !["text","code_inline"].includes(child.type)) continue;
        if (child.type === "code_inline" && !findings.has(child.content)) continue;
        const parts = [];
        let start = 0;
        for (const match of child.content.matchAll(citation)) {
          const label = match[0], issue = findings.get(label);
          const add = (pos, text, ref) => {
            parts.push(child.content.slice(start, pos), { text, ref });
            start = pos + text.length;
          };
          if (issue) {
            add(match.index, label, issue[0]);
          } else if (pages.size && /^(第|pp?\.)/i.test(label)) {
            const numbers = [...label.matchAll(/\d+/g)];
            for (const n of numbers) {
              const a = { file, page: Number(n[0]), rects: [] };
              if (!usable(a)) continue;
              const ref = { ...a, id: "cite-" + serial++, kind: "cite",
                title: t.content.replace(/[*_`#]/g, "").trim().slice(0, 160) };
              anchors.push(ref);
              if (numbers.length === 1) add(match.index, label, ref);
              else add(match.index + n.index, n[0], ref);
            }
          }
        }
        if (parts.length) child.refs = [...parts, child.content.slice(start)];
      }
    }
    return { anchors, findings, source, tokens };
  }

  function render(vm) {
    const h = Vue.h, root = vm.$root;
    const show = s => root.fileText ? root.fileText(s) : s;
    const guide = vm.report && root.modal !== "确认提交" ? root.guide : null;
    const tokens = guide && vm.text === guide.source ? guide.tokens : md.parse(vm.text || "", {});
    const stack = [{ nodes: [] }];
    const put = node => stack.at(-1).nodes.push(node);
    const write = t => {
      if (t.type === "inline") return t.children.forEach(write);
      if (t.hidden) return;
      if (t.nesting === 1) {
        const props = {};
        let tag = tags.has(t.tag) ? t.tag : "span";
        if (t.tag === "a" && /^https?:\/\//i.test(t.attrGet("href"))) {
          tag = "a";
          Object.assign(props, { href: t.attrGet("href"), rel: "noreferrer noopener", target: "_blank" });
        }
        if (tag === "ol" && t.attrGet("start")) props.start = Number(t.attrGet("start"));
        if (["td","th"].includes(tag) && t.attrGet("style")) props.style = t.attrGet("style");
        stack.push({ tag, props, nodes: [] });
      } else if (t.nesting === -1) {
        const {tag, props, nodes} = stack.pop();
        const node = h(tag, props, nodes);
        put(tag === "table" ? h("div", {class:"table-wrap", tabindex:0}, [node]) : node);
      } else if (t.type === "fence" || t.type === "code_block") {
        put(h("pre", [h("code", t.content)]));
      } else if (t.type === "hardbreak" || t.type === "hr") put(h(t.tag));
      else if (t.type === "softbreak") put("\n");
      else if (t.refs) {
        for (const part of t.refs) {
          if (typeof part === "string") put(show(part));
          else put(h("button", {
            type:"button", class:"ref-link", "data-ref":part.ref.id,
            title:show(part.ref.file) + " · 第 " + part.ref.page + " 页",
            onClick:() => root.focusGuide(part.ref),
          }, part.text));
        }
      } else put(t.type === "code_inline" ? h("code", show(t.content)) : show(t.content));
    };
    tokens.forEach(write);
    return h("div", {class:"review-text"}, stack[0].nodes);
  }
  return { index, render, display, concerns };
})();
