"""Read and validate legacy coverage data. No model execution."""

import re
from collections import defaultdict
from . import whole
from .whole import norm
from .db import many, hashstr


def split(text, budget):
    pos = 0
    while pos < len(text):
        end = min(len(text), pos + budget)
        if len(text[pos:end].encode()) > budget:
            end = pos + len(text[pos:end].encode()[:budget].decode(errors="ignore"))
        if end < len(text):
            cut = text.rfind("\n", pos + (end - pos) * 2 // 3, end)
            if cut > pos:
                end = cut + 1
            if len(text) - end < 80:
                end = len(text)
        yield pos, end, text[pos:end]
        pos = end


def bundles(idx, limit):
    for file, pages in idx.items():
        body = ""
        ns = []
        for p in pages:
            header = f"【第 {p['page']} 页】\n"
            for _, _, part in split(p["text"], limit - 160):
                entry = header + part + "\n"
                if body and len((body + entry).encode()) > limit:
                    yield file, ns, body
                    body = ""
                    ns = []
                ns.append(p["page"])
                body += entry
        if body:
            yield file, ns, body


def quote(text, source):
    m = re.search(r"摘录[：:][ \t]*(.*?)(?:\n|审查[：:])", text.replace("**", ""), re.S)
    if not m:
        return ""
    value = whole.match(m[1], source)
    return value if len(text) - len(value) > 24 else ""


def progress(c, j):
    return many(
        c,
        "SELECT kind,count(*) AS total,count(answer) AS done FROM reads WHERE job=? GROUP BY kind ORDER BY min(rowid)",
        j,
    )


def coverage(idx, rows):
    ranges = defaultdict(list)
    for r in rows:
        if r["kind"] == "原文" and r["answer"] and r["receipt"].get("quote"):
            ranges[(r["file"], r["pages"][0])].append(r)
    pages = []
    for f, ps in idx.items():
        for p in ps:
            pos = 0
            text = p["text"]
            for r in sorted(ranges[f, p["page"]], key=lambda x: x["lo"]):
                part = text[r["lo"] : r["hi"]]
                if (
                    pos != r["lo"]
                    or hashstr(part) != r["digest"]
                    or norm(r["receipt"]["quote"]) not in norm(part)
                ):
                    break
                pos = r["hi"]
            pages.append(
                dict(
                    file=f,
                    page=p["page"],
                    chars=len(text),
                    read=pos,
                    ok=bool(text.strip()) and pos == len(text),
                    blank=bool(p.get("blank")),
                )
            )
    return dict(
        pages=pages,
        read=sum(p["ok"] for p in pages),
        total=len(pages),
        blank=sum(p["blank"] for p in pages),
        pending=sum(not p["ok"] and not p["blank"] for p in pages),
        chars=sum(p["chars"] for p in pages if not p["blank"]),
        verified=sum(p["read"] for p in pages),
    )
