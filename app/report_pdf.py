"""Printable review snapshots. No model calls, HTML input or external resources."""

import re
from html import escape
from collections import Counter
from threading import BoundedSemaphore

from markdown_it import MarkdownIt
from weasyprint import HTML

_export_slots = BoundedSemaphore(2)

STYLE = """
@page {
  size:A4; margin:23mm 19mm 22mm;
  @top-left { content:"FACUTALITY     /     审查报告"; font: bold 9pt "Noto Sans CJK SC"; color:#405978 }
  @bottom-left { content:"审查线索须结合原始材料复核"; font: 8pt "Noto Sans CJK SC"; color:#677483 }
  @bottom-right { content:counter(page) "   /   " counter(pages); font:9pt sans-serif; color:#425166 }
}
body { margin:0; font:10pt/1.72 "Noto Sans CJK SC",sans-serif; color:#202835; overflow-wrap:anywhere }
header { border-top:2pt solid #233e5d; padding:10pt 0; color:#415872; font-size:9pt }
h1,h2,h3,h4,h5,h6 { line-height:1.45; break-after:avoid; margin:16pt 0 6pt; color:#142943 }
h1 { font-size:18pt; margin-top:5pt }
h2 { font-size:13pt; border-bottom:0.6pt solid #d8dfe7; padding-bottom:4pt }
h3,h4,h5,h6 { font-size:11pt }
p { margin:5pt 0; orphans:2; widows:2 }
ul,ol { padding-left:18pt; margin:6pt 0 }
li { margin:4pt 0 }
blockquote { border-left:2pt solid #9badc4; margin:10pt 0; padding:3pt 10pt; background:#f6f8fb }
table { width:100%; table-layout:fixed; border-collapse:collapse; font-size:9pt; margin:10pt 0 }
th,td { border:0.6pt solid #d6dfe9; vertical-align:top; padding:4pt }
th { background:#eef3f8 }
tr { break-inside:avoid }
code,pre { font:9pt/1.6 monospace; background:#f2f4f7; white-space:pre-wrap; overflow-wrap:anywhere }
pre { padding:8pt }
"""


def render_report(r, files=None):
    with _export_slots:
        return _render(r, files)


def _render(r, files=None):
    names = {}
    originals = [f for f in files or [] if f.get("name")]
    for f in originals:
        same = [v for v in originals if v["name"]==f["name"]]
        suffix = f"（{same.index(f)+1}）" if len(same)>1 else ""
        names[f["alias"]] = f["name"] + suffix
    def display(s):
        return re.sub(r"(?<![A-Za-z0-9_.-])\d{2,}\.[A-Za-z0-9]+(?![A-Za-z0-9_-])",lambda m: names.get(m[0],m[0]),s)
    md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    md.disable(["image", "link", "autolink"])
    formal = r.get("formal")
    state = (
        ("Runner 交付报告" if r.get("autonomous") else "正式报告" if r.get("validated") else "报告草稿 · 未通过校验")
        if formal
        else "审查报告"
    )
    parts = [
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>Facutality · 审查报告</title>",
        "<style>" + STYLE + "</style><header>" + state,
    ]
    if r.get("partial"):
        parts.append("　·　部分完成")
    coverage = r.get("coverage") or {}
    if coverage:
        parts.append(f"　·　核读 {coverage['read']} / {coverage['total']} 页或数据块")
    model = r.get("returned") or r.get("model")
    if model:
        parts.append("　·　" + escape(str(model)))
    for rec in r.get("execution", []):
        label = {"claude": "Claude Code", "codex": "Codex"}.get(rec["engine"], "CLI")
        parts.append(f"<br>{label} {escape(rec['version'])}　·　{rec['calls']} 次执行器回执")
    for pkg in r.get("packages", []):
        line = f"Skill　{pkg['name']}　·　{pkg['version'][:12]}"
        if pkg.get("executed"):
            line += f"　·　已执行 {pkg.get('tool', '')}"
        parts.append("<br>" + escape(line))
    parts.append("</header>")
    if r.get("autonomous"):
        parts.append(f"<p>工具返回 {int(r.get('session_tools',0))} 次　·　读取文件 {len(r.get('access',[]))} 份</p>")
    elif formal:
        ids = set(re.findall(r"^##\s+Concern\s+(F-\d+)\b", formal, re.I | re.M))
        parts.append(f"<p>报告问题 {len(ids)} 项　·　脚本初筛 {len(r.get('findings', []))} 条线索</p>")
    else:
        parts.append("<h1>论文审查报告</h1>")
    # Replace text nodes after Markdown parsing. A filename cannot create markup.
    content = formal or r.get("interpretation") or ""
    tokens = md.parse(content)
    for token in tokens:
        for part in token.children or []:
            if part.type in ("text","code_inline"):
                part.content = display(part.content)
    parts.append(md.renderer.render(tokens, md.options, {}))
    if r.get("findings"):
        parts.append("<h2>初筛线索与复核方法</h2>")
        for f in r["findings"]:
            parts.append("<h3>" + escape(f["id"] + " · " + f["title"]) + "</h3>")
            for field in ("where", "observation", "followup"):
                if f.get(field):
                    parts.append("<p>" + escape(display(str(f[field]))) + "</p>")
    if r.get("rules"):
        parts.append("<h2>规则实查与证据缺口</h2>")
        states = Counter(x["state"] for x in r["rules"])
        parts.append("<p>" + "　·　".join(f"{k} {states[k]}" for k in ("已核验","部分核验","未执行","不适用")) + "</p>")
        for rule in r["rules"]:
            parts.append("<h3>" + escape(" · ".join(rule[k] for k in ("id","title","state"))) + "</h3>")
            for field in ("scope","reason","link","followup","confirmation","gap"):
                if rule.get(field):
                    label = {"scope":"范围","reason":"结论","link":"位置","followup":"补查","confirmation":"复核","gap":"缺口"}[field]
                    parts.append("<p>"+label+"　"+escape(display(rule[field]))+"</p>")
            for act in rule.get("actions", []):
                parts.append("<p>"+escape(display(f"{act['key']} {act['file']} {act['pages']} · {act['action']} → {act['result']}"))+"</p>")
    parts.append("<h2>核查范围与限制</h2>")
    if coverage:
        pending = coverage.get("pending", coverage["total"] - coverage["read"])
        parts.append(f"<p>空白 {coverage.get('blank', 0)}　·　摘录待核 {pending}</p>")
        for g in coverage.get("groups", []):
            parts.append(
                "<span>" + escape(g["kind"]) + f" {g['done']}/{g['total']}　</span>"
            )
    scope = r.get("scope")
    scope = {"all": "全文审查", "average": "均值复算", "statistic": "统计检验"}.get(
        scope, scope
    )
    for item in [scope, r.get("basis"), *r.get("warnings", []), *r.get("failed", [])]:
        if item:
            parts.append("<p>" + escape(display(str(item))) + "</p>")
    parts.append("</html>")

    def offline(*args, **kwargs):
        raise ValueError("External resources disabled")

    return HTML(string="".join(parts), url_fetcher=offline).write_pdf()
