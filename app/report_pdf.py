"""Printable review snapshots. No model calls, HTML input or external resources."""

from html import escape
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


def render_report(r):
    with _export_slots:
        return _render(r)


def _render(r):
    md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    md.disable(["image", "link", "autolink"])
    formal = r.get("formal")
    state = (
        ("正式报告" if r.get("validated") else "报告草稿 · 未通过校验")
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
    parts.append("</header>")
    if not formal:
        parts.append("<h1>论文审查报告</h1>")
    parts.append(md.render(formal or r.get("interpretation") or ""))
    if r.get("findings"):
        parts.append("<h2>初筛线索与复核方法</h2>")
        for f in r["findings"]:
            parts.append("<h3>" + escape(f["id"] + " · " + f["title"]) + "</h3>")
            for field in ("where", "observation", "followup"):
                if f.get(field):
                    parts.append("<p>" + escape(str(f[field])) + "</p>")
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
            parts.append("<p>" + escape(str(item)) + "</p>")
    parts.append("</html>")

    def offline(*args, **kwargs):
        raise ValueError("External resources disabled")

    return HTML(string="".join(parts), url_fetcher=offline).write_pdf()
