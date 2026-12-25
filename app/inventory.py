"""Source inventory. All page offsets are Python Unicode character offsets."""

import re
from collections import defaultdict, Counter
from decimal import Decimal
from .db import dump

CAP = re.compile(
    r"(?im)^[ \t]*(figure|fig\.?|table|图|表)[ \t]*([SA]?\d+[a-z]?|(?-i:[IVXLCDM]{1,8}))(?:[ \t]*[|:：.．]|(?-i:[ \t]+(?=[A-Z\u4e00-\u9fff])))"
)
REF = re.compile(r"(?im)^\s*(?:\d+\.?\s*)?(references|bibliography|参考文献)\s*$")
ENTRY = re.compile(r"(?m)^[ \t]*(?:\[(\d{1,5})\]|(\d{1,5})[.)])[ \t]+")


def chapters(pages):
    toc = [
        (level, name, n)
        for level, name, n in pages[0].get("toc", [])
        if 1 <= n <= len(pages)
    ]
    marks = []
    if not toc:
        for p in pages:
            for h in re.finditer(
                r"(?m)^(?:\d{1,2}\.?\s+[A-Z][^\n]{2,80}|第.{1,6}章.{0,60}|Abstract|Introduction|Results|Discussion|Conclusion|摘要|结论)$",
                p["text"],
            ):
                marks.append((h[0], p["page"]))
    supplement = False
    for level, name, n in toc:
        if level == 1:
            supplement = bool(re.search("supplement|appendix|附录", name, re.I))
        if level == 1 or (supplement and level == 2):
            marks.append((name, n))
    for p in pages:
        if REF.search(p["text"]) and not any(
            n == p["page"] and REF.search(t) for t, n in marks
        ):
            marks.append(("References", p["page"]))
    marks.sort(key=lambda x: x[1])
    if not marks:
        marks = [
            ("正文分区 " + str(i // 4 + 1), i) for i in range(1, len(pages) + 1, 4)
        ]
    if marks[0][1] != 1:
        marks.insert(0, ("首页与摘要", 1))
    for i, (title, n) in enumerate(marks):
        end = marks[i + 1][1] if i + 1 < len(marks) else len(pages)
        if end > n and (
            REF.search(title)
            or i + 1 < len(marks)
            and REF.search(marks[i + 1][0])
            or title == "首页与摘要"
        ):
            end -= 1
        yield (
            title,
            list(range(n, end + 1)),
            [t for l, t, k in toc if l > 1 and n <= k <= end],
        )


def bibliography(pages):
    start = next((p["page"] for p in pages if REF.search(p["text"])), None)
    inferred = None
    if not start:
        # Many short journal articles have an unheaded numbered bibliography.
        # Require an ordered run with publication years, not isolated citations.
        for page in pages:
            entries = [m for m in ENTRY.finditer(page["text"]) if m[1]]
            for i, first in enumerate(entries):
                run = entries[i:i+3]
                if [m[1] for m in run] != ["1","2","3"]:
                    continue
                sample = page["text"][first.start():run[-1].end()+400]
                if len(re.findall(r"\b(?:19|20)\d{2}\b", sample)) >= 2:
                    start, inferred = page["page"], first.start()
                    break
            if start:
                break
    if not start:
        return [], []
    end = min(
        [n for level, t, n in pages[0].get("toc", []) if level == 1 and n > start]
        + [len(pages) + 1]
    )
    text = ""
    offsets = []
    for p in pages[start - 1 : end - 1]:
        raw = p["text"]
        if p["page"] == start and inferred is not None:
            raw = raw[inferred:]
        lines = raw.strip().splitlines()
        if lines and lines[-1].strip() == str(p["page"]):
            lines.pop()
        if (
            lines
            and lines[0] in pages[start - 1]["text"].splitlines()[:1]
            and not REF.search(lines[0])
            and not ENTRY.match(lines[0])
        ):
            lines.pop(0)
        body = "\n".join(lines)
        if p["page"] == start:
            body = REF.split(body)[-1]
        if re.search(r"(?im)^(?:appendix|supplementary materials?|附录)\b", body):
            body = re.split(
                r"(?im)^(?:appendix|supplementary materials?|附录)\b", body
            )[0]
            end = p["page"] + 1
        offsets.append((len(text), p["page"]))
        text += body + "\n"
        if p["page"] + 1 == end:
            break
    matches = list(ENTRY.finditer(text))
    if matches and matches[0][1]:
        matches = [m for m in matches if m[1]]
    issues = []
    if not matches:
        return [], ["文献区未识别到可拆分的编号条目，需人工逐条确认。"]
    citations = defaultdict(set)
    for p in pages:
        if start < p["page"] < end:
            continue
        body = p["text"]
        if p["page"] == start:
            body = body[:inferred] if inferred is not None else REF.split(body)[0]
        for m in re.finditer(r"\[([\d,，; –−—\-\n]+)\]", body):
            for a, b in re.findall(r"(\d+)(?:\s*[-–−—]\s*(\d+))?", m[1]):
                if len(a) > 5 or len(b) > 5:
                    continue
                for n in range(int(a), min(int(b or a), int(a) + 500) + 1):
                    if n:
                        citations[n].add(p["page"])
    items = []
    seen = {}
    numbers = []
    for i, m in enumerate(matches):
        num = int(m[1] or m[2])
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        entry = text[m.end() : stop].strip()
        loc = [
            k
            for j, (pos, k) in enumerate(offsets)
            if pos < stop and (j + 1 == len(offsets) or offsets[j + 1][0] > m.start())
        ]
        notes = []
        if num in numbers:
            notes.append("编号重复")
        numbers.append(num)
        years = re.findall(r"\b(?:19|20)\d{2}\b", entry)
        notes.append(
            "年份候选 " + "/".join(dict.fromkeys(years)) if years else "未提取年份"
        )
        if len(entry) < 24:
            notes.append("题录过短")
        clean = re.sub(r"(?<=[/._-])\s*\n\s*", "", entry)
        dois = re.findall(r"10\.\d{4,9}/[^\s]+", clean, re.I)
        if not dois:
            notes.append("未提取 DOI")
        for d in sorted(set(x.rstrip(".,;").lower() for x in dois)):
            notes.append("DOI " + d)
            if d in seen:
                notes.append("与 [%s] DOI 重复" % seen[d])
            seen[d] = num
        cites = sorted(citations[num])
        notes.append(
            "正文方括号引用页 " + ",".join(map(str, cites))
            if cites
            else "未匹配方括号引用"
        )
        items.append(
            (
                f"文献 [{num}]",
                loc,
                " ".join(entry.split()) + "\n本地检查：" + "；".join(notes),
            )
        )
    missing = sorted(set(range(1, max(numbers) + 1)) - set(numbers))
    extra = sorted(k for k in citations if k not in numbers)
    if missing:
        issues.append("文献编号缺口 " + str(missing[:50]))
    if extra:
        issues.append("方括号编号未匹配题录（可能含非引文）" + str(extra[:50]))
    return items, issues


def totals(text):
    """Rows of labelled counts followed by a Total line, optionally with rounded rates."""
    rows = []
    out = []
    for line in text.splitlines():
        v = line.strip()
        if re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?|—", v) and rows:
            rows[-1][1].append(v)
        else:
            rows.append((v, []))

    def dec(x):
        return Decimal(x.replace(",", "").replace("—", "0").strip("%"))

    for i, (name, values) in enumerate(rows):
        if name.lower() not in ("total", "合计", "总计") or not 1 <= len(values) <= 20:
            continue
        j = i
        while j > 0 and len(rows[j - 1][1]) == len(values):
            j -= 1
        if i - j < 2:
            continue
        for k, v in enumerate(values):
            if "%" in v:
                if k == 2:
                    for label, vs in rows[j : i + 1]:
                        if dec(vs[1]) and vs[2].endswith("%"):
                            val = 100 * dec(vs[0]) / dec(vs[1])
                            ok = (
                                abs(val - dec(vs[2]))
                                <= Decimal("0.5")
                                * Decimal(10) ** dec(vs[2]).as_tuple().exponent
                            )
                            out.append(
                                f"{label} {vs[0]}/{vs[1]}={val:.3f}% 对照 {vs[2]} "
                                + ("吻合" if ok else "待核")
                            )
            else:
                col = [r[k] for _, r in rows[j:i]]
                calc = sum(map(dec, col))
                out.append(
                    f"第{k + 1}数值列 {'+'.join(col)}={calc} 对照 {v} "
                    + ("吻合" if calc == dec(v) else "待核")
                )
    return "；".join(out)


def inventory(idx):
    items = []
    warnings = []
    for file, pages in idx.items():
        if not pages:
            continue

        def add(kind, title, ns, body="", local=False):
            items.append(
                dict(
                    kind=kind, title=title, file=file, pages=ns, body=body, local=local
                )
            )

        if file.endswith((".pptx", ".ppt", ".docx")):
            for first in range(0, len(pages), 8):
                section = pages[first : first + 8]
                label = section[0]["section"]
                ids = [p["page"] for p in section]
                add(
                    "章节",
                    f"{label} {ids[0]}–{ids[-1]}",
                    ids,
                    "核对主张与数值在各段的变化，注意隐藏内容和备注。",
                )
                for p in section:
                    if not p["text"].strip():
                        warnings.append(
                            f"{file} {label} {p['page']} 未获得文本，需人工复核。"
                        )
            continue
        if not file.endswith(".pdf"):
            for p in pages:
                add(
                    "数据",
                    f"数据块 {p['page']} " + p.get("sheet", ""),
                    [p["page"]],
                    p["text"],
                )
            continue
        for title, ns, subs in chapters(pages):
            add("章节", title, ns, "子节：" + dump(subs))
        toc = pages[0].get("toc", [])
        for i, (_, title, n) in enumerate(toc):
            if re.search(
                r"(?i)\bRQ\s*\d+|experiment|实验|ablation|消融", title
            ) and 1 <= n <= len(pages):
                last = next(
                    (e for _, _, e in toc[i + 1 :] if e > n and e <= len(pages)),
                    len(pages),
                )
                add("实验", title, list(range(n, last + 1)))
        seen = {}
        nums = defaultdict(list)
        for p in pages:
            n = p["page"]
            body = p["text"]
            if p.get("blank"):
                continue
            if not body.strip():
                warnings.append(f"{file} 第 {n} 页无文本，需 OCR 或人工阅读。")
            for k, img in enumerate(p.get("assets", []), 1):
                label = f"位图 p{n}.{k}"
                key = img["digest"]
                same = (
                    "与" + seen[key] + "内容哈希相同"
                    if key in seen
                    else "未命中前序相同哈希"
                )
                seen.setdefault(key, label)
                add(
                    "位图",
                    label,
                    [n],
                    f"{img['width']}×{img['height']} px · {same} · 归一化位置 {img['rect']}。仅检查尺寸、位置及重复。",
                    True,
                )
            for m in CAP.finditer(body):
                kind = "表格" if m[1].lower() in ("table", "表") else "图片"
                if m[2].isdigit():
                    nums[kind].append(int(m[2]))
                add(
                    kind,
                    ("图 " if kind == "图片" else "表 ") + m[2],
                    [n],
                    body[m.start() :].splitlines()[0],
                )
            checks = totals(body)
            if checks:
                add(
                    "复算",
                    "列合计及报告比例",
                    [n],
                    "按相邻同宽行、破折号不计入合计。" + checks,
                    True,
                )
            if re.search(
                r"(?i)\d(?:\.\d+)?\s*%|\bp\s*[<=>]\s*0\.|±|\d+/\d+[,0-9]*\b", body
            ) and not re.search(r"(?m)^\[\d+\] ", body):
                add("指标", f"第 {n} 页定量结果", [n])
        for kind, ids in nums.items():
            gaps = sorted(set(range(1, min(max(ids), 10000))) - set(ids))
            if gaps:
                warnings.append(
                    f"{file} {kind}题注编号未检出 {gaps[:30]}，需检查排版或缺号。"
                )
        refs, issues = bibliography(pages)
        warnings.extend(issues)
        for title, ns, body in refs:
            add("文献", title, ns, body, True)
    return items, warnings


def plan(idx):
    items, warnings = inventory(idx)
    counts = Counter(i["kind"] for i in items)
    return dict(
        origin="全文审查",
        advice="先按章节和实验取证，再合并所有材料核对。",
        steps=[
            f"整合 {len(idx)} 份材料，共 {sum(len(ps) for ps in idx.values())} 页或数据块，保留定位与原文摘录",
            " · ".join(k + " " + str(v) for k, v in counts.items()) or "核对材料可读性",
            "对照摘要、方法、图表、结论与附件，核实前后矛盾和异常数据",
            "文献仅本地核对，图片按图注、页面文本及位图特征检查",
        ],
        inventory=counts,
        limits=warnings,
    )


def numeric_evidence(text):
    """Recover unambiguous rectangular sequences and keep comparison groups separate."""
    lines = [line.strip() for line in text.splitlines()]
    out = []
    for i, line in enumerate(lines):
        header = re.fullmatch(r"(.{1,24}?)\s+1", line)
        if not header:
            continue
        n = 1
        while i + n < len(lines) and lines[i + n] == f"{header[1]} {n + 1}":
            n += 1
        if n < 2 or n > 32:
            continue
        names = []
        for name in lines[i + n : i + n + 32]:
            if not re.fullmatch(r"[^\W\d_][\w /()-]{1,65}", name):
                break
            names.append(name)
        if not 2 <= len(names) < 32:
            continue
        k = i + n + len(names)
        vals = []
        for v in lines[k : k + n * len(names) + 1]:
            if not re.fullmatch(r"-?\d{1,8}(?:\.\d{1,8})?", v):
                break
            vals.append(Decimal(v))
        if len(vals) != len(names) * n:
            continue
        result = []
        for ix, label in enumerate(names):
            row = vals[ix * n : ix * n + n]
            result.append(
                label
                + " "
                + "→".join(map(str, row))
                + f" (末减首 {row[-1] - row[0]:+})"
            )
        means = [sum(vals[j::n]) / len(names) for j in range(n)]
        out.append(
            f"按连续 {header[1]} 列、行优先重建（候选布局，核对原图）："
            + "；".join(result)
            + "；列均值 "
            + "→".join(f"{v:.2f}" for v in means)
        )
    # A parenthesized fraction belongs to its named group. Never pool adjacent groups.
    ratios = []
    for m in re.finditer(
        r"(?i)\b(?:for|and|versus|vs\.?)\s+([A-Za-z][\w.-]{1,35})\s*\(([\d,]{1,16})/([\d,]{1,16})\)",
        text,
    ):
        if not all(x.replace(",", "").isdigit() for x in [m[2], m[3]]):
            continue
        a, b = [int(x.replace(",", "")) for x in [m[2], m[3]]]
        if 0 <= a <= b and b:
            ratios.append(f"{m[1]} {a}/{b}={a / b:.1%}")
    if len(ratios) >= 2:
        out.append("独立组（不得合并后与其他组比较）：" + "；".join(ratios))
    return "\n".join(out)


def vertical_rows(text):
    """Enumerate repeated stacks of uncertainty-bearing numeric cells in PDF order."""
    number = re.compile(r"^([+−-]?\d{1,18}(?:\.\d{1,16})?)\s*(?:\(\d+\)|±\s*\d+(?:\.\d+)?)$")
    lines = text.splitlines()
    groups = []
    row = []
    for line in lines + [""]:
        value = number.fullmatch(line.strip())
        if value:
            row.append(Decimal(value[1].replace("−", "-")))
        else:
            if len(row) >= 2:
                groups.append(row)
            row = []
    if len(groups) < 3 or len({len(row) for row in groups}) != 1:
        return ""
    deltas = [row[-1]-row[-2] for row in groups]
    return (f"带误差的连续数值组共 {len(groups)} 组，每组 {len(groups[0])} 个。"
            "按提取顺序，末值减倒数第二值的中心差依次为 "
            + "、".join(str(d) for d in deltas[:80])
            + "。仅供与原表逐行比对，不代表显著性。")
