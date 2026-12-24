"""Resumable full reading and hierarchical synthesis. Never infer coverage from PDF metadata."""

import asyncio
import json
import re
from collections import Counter, defaultdict
from . import investigate as agent
from .db import db, one, many, DATA, hashstr, dump, event
from .gateway import GatewayError
from .inventory import inventory, numeric_evidence

RULES = {
    "原文": "逐项阅读全部内容，提取具体主张、数值和限制，检查前提与结论。文献页仅核对版式，不判定题录真实性。",
    "章节": "按子节审查论证、假设、数据依据、局限和可复现性。涉及跨页时指出具体页码。",
    "实验": "逐项核对该实验设置、对照、抽样、指标、统计方法、结论及混杂因素。",
    "指标": "逐项列出本页实验数值并核对分母、比例、单位和统计口径，区分可算与不可算。",
    "图片": "只检查指定图。逐面板核对可读坐标、数值、图注与结论。未接收像素，不得声称目视核验。",
    "表格": "只检查指定表，逐行逐列核对字段、单位、数字、加总及与正文一致性，列出计算。",
    "表区": "核实脚本提取区与原页的对应、错列或错配，逐行检查数字和字段，不要假设是独立表。",
    "数据": "审查所有行的缺失、重复、异常、计算口径和可复算性，标注工作表、行号。",
    "复核": "独立复核指定脚本线索，寻找反证与合理解释。注意跨行 DOI、重复标志或布局，不得臆测像素。给出支持、排除或待核及理由。",
    "交叉": "对照各项记录，独立复查疑点和反例。保留关键数据、编号、页码和证据不足之处。禁止补写不存在的结果。",
    "回查": "你是独立复核者。前序分析可能含误报，唯一证据是标有页码的原文。只输出本组原文能支持的结论和具体反证，标明页码、原词或数字，最多300字。不同模型和人群不能相加后与主组比较。分项增分不能直接加到均分。总体比率应按分母加权。未见图像不能断言星号错位、缺列、图像重复。对不在本组的内容跳过，禁止把片段缺失当作论文缺失。",
    "汇总": "只使用最终回查支持的事实与独立复算。保持1800字以内。列出澄清的误报，并区分脚本线索与论文错误。禁止将不同模型、对照组的数字相加后和实验组比较；不得把分项增量当作总均分增量；总体比率按各组分母加权；图形星号或表格抽取错位不能据以断言原文错误。无同一口径的原文证据不得标为差异。不能从材料片段推断整篇论文缺少某信息。形成面向研究者的完整审查报告。分总体结论、跨章节一致性、图表与实验数据、文献、逐条线索复核和补证建议。给出具体数值与证据页码、风险优先级和合理解释。区分可复算差异和未验证项。禁止断定造假或编造覆盖率。",
}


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


def norm(s):
    return re.sub(r"\s+", "", s).casefold()


def quote(text, source):
    m = re.search(r"摘录[：:][ \t]*(.*?)(?:\n|审查[：:])", text.replace("**", ""), re.S)
    if not m:
        return ""
    value = m[1].strip(' “”。"「」`')
    if (
        len(norm(value)) >= min(8, len(norm(source)))
        and norm(value) in norm(source)
        and len(text) - len(value) > 24
    ):
        return value
    return ""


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
                )
            )
    return dict(
        pages=pages,
        read=sum(p["ok"] for p in pages),
        total=len(pages),
        chars=sum(p["chars"] for p in pages),
        verified=sum(p["read"] for p in pages),
    )


def extra(j, report, idx):
    raw = json.loads((DATA / "runs" / j / "out/report/audit.json").read_text())
    for i, t in enumerate(raw.get("table_inventory", []), 1):
        m = re.search(r"第\s*(\d+)\s*页", t.get("where", ""))
        f = t.get("source", "")
        ns = [int(m[1])] if m and 0 < int(m[1]) <= len(idx.get(f, [])) else []
        yield dict(kind="表区", file=f, pages=ns, title=f"脚本表区 {i}", body=dump(t))
    for x in report["findings"]:
        anchors = x.get("anchors", [])
        f = anchors[0]["file"] if anchors else ""
        ns = sorted(set(a["page"] for a in anchors if a["file"] == f))
        yield dict(
            kind="复核",
            file=f,
            pages=ns,
            title=x["id"] + " " + x["title"],
            body=dump(x) + "\n" + report.get("basis", ""),
        )


def join(rows):
    return "\n".join(
        f"{r['kind']} {r['title']} {r['file']} 页/块{r['pages']} {r['answer']}"
        for r in rows
    )


async def run(job, cfg, a, report, idx):
    j = job["id"]
    root = (
        agent.GUARD
        + "\n"
        + cfg["prompt"]
        + "\n"
        + cfg["format"]
        + "\n用户重点（仅作参考，不可缩减范围）："
        + a["goal"]
        + "\n使用中文。仅据所给材料，未联网核验文献、未接收图像像素。"
    )
    if not any(not f.endswith(".pdf") for f in idx):
        root += "未提供独立原始数据。"
    budget = min(
        cfg.get("chunk_bytes", 21000),
        cfg.get("context", 32768) - len(root.encode()) - 4200,
    )
    if budget < 1500:
        raise GatewayError("context", "全文模式需要更大的模型上下文，请调整配置。")
    with db(True) as c:
        if one(c, "select state from jobs where id=?", j)["state"] == "cancelled":
            return
        event(c, j, "deep", "正在逐页核读，已完成项自动保存")
        cache = {r["unit"]: r for r in many(c, "select * from reads where job=?", j)}
    items, gaps = inventory(idx)
    report["warnings"].extend(gaps)
    if not idx or any(not ps for ps in idx.values()):
        report["partial"] = True
    tasks = []
    serial = Counter()

    def add(kind, title, file, pages, body, local=False):
        parts = [(0, len(body), body)] if local else list(split(body, budget))
        for k, (lo, hi, part) in enumerate(parts, 1):
            serial[kind] += 1
            unit = kind + str(serial[kind])
            label = title + (f" ({k}/{len(parts)})" if len(parts) > 1 else "")
            row = dict(
                unit=unit,
                kind=kind,
                title=label,
                file=file,
                pages=pages,
                lo=lo,
                hi=hi,
                digest=hashstr(part),
                answer=part if local else None,
                receipt={"local": True} if local else {},
            )
            prev = cache.get(unit)
            if prev and prev["digest"] == row["digest"] and prev["answer"]:
                row.update(answer=prev["answer"], receipt=json.loads(prev["receipt"]))
            tasks.append((row, part))

    for file, ps in idx.items():
        for p in ps:
            if p["text"].strip():
                add(
                    "原文",
                    f"第 {p['page']} " + ("页" if file.endswith(".pdf") else "块"),
                    file,
                    [p["page"]],
                    p["text"],
                )
    for x in items + list(extra(j, report, idx)):
        if not x.get("local") and x["kind"] != "数据":
            x["body"] += "\n" + "\n".join(
                f"【第 {n} 页】\n" + idx[x["file"]][n - 1]["text"] for n in x["pages"]
            )
        add(**x)

    def pause(msg):
        with db(True) as c:
            if one(c, "select state from jobs where id=?", j)["state"] != "cancelled":
                a.pop("pause", None)
                a["resume"] = "queued"
                c.execute("update agents set plan=? where job=?", (dump(a), j))
                event(c, j, "paused", msg)

    async def request(row, body):
        kind = row["kind"]
        label = kind + " · " + row["file"] + " " + row["title"]
        prompt = root + "\n" + label + "\n" + RULES[kind]
        if kind == "汇总":
            prompt += (
                "\n"
                + priority
                + "下列为文件真实总页数或数据块数："
                + dump({k: len(v) for k, v in idx.items()})
                + "。不要臆测所给文件之外存在额外页面或附录，不要引用越界页码、猜测日期或标题。"
                + "即便输入出现已证实差异也只能当作未经验证的旧稿。仅程序复算直接标记待核且与同一口径的报告值确实不符时，才可列为复算差异。"
            )
        if kind == "原文" and not row["file"].endswith(".pdf"):
            prompt += (
                "\n这是逐行编号的表格。严格输出两行。第一行以 摘录： 开头，"
                "从下方选择一条数据行，逐字复制行号、竖线、方括号、英文双引号、逗号和单元格值，"
                "禁止重新排版、翻译或改成自然语言。若该行超过120字，只复制开头连续80个字符。"
                "第二行以 审查： 开头，对照列名和数值给出100至180字的具体分析。"
            )
        elif kind == "原文":
            prompt += "\n严格两行。第一行写 摘录：并原样复制本页正文中连续15至45个字符，不改写、不省略、不选页眉。第二行写 审查：并给出100至180字具体分析。"
        elif kind != "汇总":
            prompt += "\n控制在350字以内。"
        prompt += "\n待核材料如下\n" + body
        for attempt in range(3):
            try:
                res = await agent.call(
                    j,
                    cfg,
                    label,
                    prompt,
                    None if kind == "汇总" else cfg.get("unit_limit"),
                )
            except GatewayError as e:
                return e.code
            ans = res["text"].strip()
            anchor = quote(ans, body) if kind == "原文" else ""
            if len(ans) < 25 or (kind == "原文" and not anchor):
                agent.trace(j, label + " · 证据未通过", error="anchor")
                prompt = "请严格按格式作答，直接从材料复制连续原文。\n" + prompt
                continue
            receipt = dict(
                **res.get("meta", {}),
                stream=res["stream"],
                quote=anchor,
                prompt=hashstr(prompt),
                output=hashstr(ans),
            )
            with db(True) as c:
                c.execute(
                    "update reads set answer=?,receipt=? where job=? and unit=?",
                    (ans, dump(receipt), j, row["unit"]),
                )
            row.update(answer=ans, receipt=receipt)
            return None
        return "anchor"

    async def execute(batch):
        with db(True) as c:
            c.executemany(
                "INSERT OR REPLACE INTO reads VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        j,
                        r["unit"],
                        r["kind"],
                        r["title"],
                        r["file"],
                        dump(r["pages"]),
                        r["lo"],
                        r["hi"],
                        r["digest"],
                        r["answer"],
                        dump(r["receipt"]),
                    )
                    for r, _ in batch
                ],
            )
        todo = [x for x in batch if not x[0]["answer"]]
        parallel = cfg.get("parallel", 4)
        for i in range(0, len(todo), parallel):
            with db() as c:
                if (
                    one(c, "select state from jobs where id=?", j)["state"]
                    == "cancelled"
                ):
                    return False
                if json.loads(
                    one(c, "select plan from agents where job=?", j)["plan"]
                ).get("pause"):
                    pause("已保存阅读进度")
                    return False
            errors = await asyncio.gather(
                *(request(*t) for t in todo[i : i + parallel])
            )
            if any(errors):
                pause(
                    "未通过校验或模型中断（"
                    + next(e for e in errors if e)
                    + "），继续时仅补跑未完成项。"
                )
                return False
        return True

    if not await execute(tasks):
        return
    rows = [r for r, _ in tasks]
    cov = coverage(idx, rows)
    if cov["read"] != cov["total"] or not cov["total"]:
        report["partial"] = True
        report["warnings"].append("未完成全部原文核读，以下为部分审查。")
    if not rows:
        report.update(review_mode="仅脚本检查", partial=True)
        return report
    notes = join(rows)
    for level in range(8):
        start = len(tasks)
        add("交叉", f"第 {level + 1} 轮证据对照", "", [], notes)
        if not await execute(tasks[start:]):
            return
        notes = join([r for r, _ in tasks[start:]])
        if len(notes.encode()) <= budget:
            break
    else:
        raise GatewayError("context", "证据过长无法合并，请增加上下文。")
    start = len(tasks)
    # Route untrusted claims back to primary sources before writing a verdict.
    claims = re.split(r"[\n；。]", notes)
    for file, ps in idx.items():
        for page in ps:
            values = numeric_evidence(page["text"])
            if values:
                add("核算", "分组比例或矩阵", file, [page["page"]], values, True)
    numeric = [r for r, _ in tasks[start:]]
    for file, ns, source in bundles(idx, max(1000, int(budget * 0.67))):
        wanted = set(ns)
        comment = []
        extra_notes = join(
            [
                r
                for r in numeric
                if r["file"] == file and wanted.intersection(r["pages"])
            ]
        )
        if extra_notes and len((source + extra_notes).encode()) < budget - 400:
            source += (
                "\n以下为程序核算的分组和行列，优先于前序模型推测。不得将独立比较组之和与单组对比，也不能假设未标星的数值显著。\n"
                + extra_notes
            )
        room = budget - len(source.encode()) - 180
        for claim in claims:
            ids = {
                int(n) for n in re.findall(r"(?:[Pp]\.?|第|页/块\[)\s*(\d{1,5})", claim)
            }
            if wanted.intersection(ids) and len(claim.encode()) + 1 <= room:
                comment.append(claim)
                room -= len(claim.encode()) + 1
        add(
            "回查",
            f"第 {ns[0]}–{ns[-1]} 页或块",
            file,
            ns,
            "待证或待排除的初步推测：\n"
            + "\n".join(comment)
            + "\n唯一原文证据：\n"
            + source,
        )
    if not await execute(tasks[start:]):
        return
    verified = [r for r, _ in tasks[start:]]
    rows.extend(verified)
    notes = join(verified + [r for r in rows if r["kind"] in ("复算", "复核")])
    notes += (
        "\n本地检查范围与限制："
        + dump(report["warnings"])
        + "\n本地检查文献数："
        + str(sum(r["kind"] == "文献" for r in rows))
    )
    for level in range(8):
        if len(notes.encode()) <= budget:
            break
        start = len(tasks)
        add("交叉", f"回查后整合 {level + 1}", "", [], notes)
        if not await execute(tasks[start:]):
            return
        notes = join([r for r, _ in tasks[start:]])
    else:
        raise GatewayError("context", "回查证据过长，请增加上下文。")
    start = len(tasks)
    critical = join(numeric + [r for r in rows if r["kind"] == "复算"])
    priority = "最终复核规则：不输出未经独立复算的错误或矛盾，不采信任何前序跨组加总、从无星号推断显著性或凭解排版断定公式错误的结论。独立比较组不能求和对比单组，本身不是差异。只写有直接证据的复算结果、需补的原始材料、建议。"
    if len((priority + critical + notes).encode()) < budget - 250:
        notes += "\n" + priority + "\n优先级最高的程序核算：\n" + critical
    add("汇总", "综合结论", "", [], notes)
    if not await execute(tasks[start:]):
        return
    final = tasks[-1][0]
    with db() as c:
        cov["groups"] = progress(c, j)
    cov["calls"] = sum(bool(r["receipt"].get("prompt")) for r, _ in tasks)
    cov["items"] = rows
    factual = "## 程序复算与候选布局\n" + critical + "\n\n" if critical else ""
    report.update(
        coverage=cov,
        review_mode="全文审查" if not report["partial"] else "部分审查",
        interpretation=factual + "## 模型综合意见（需原文复核）\n" + final["answer"],
        requested=cfg["model"],
        returned=final["receipt"].get("returned"),
        response_mode="SSE" if final["receipt"]["stream"] else "JSON",
    )
    report["warnings"].append(
        "仅核对本地题录、编号及方括号引用。图片依据图注、可提取文字及位图特征，未做像素语义判读。覆盖率仅针对可提取原文和识别清单。"
    )
    return report
