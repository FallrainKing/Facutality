"""Single-owner durable queue. A crashed model request is never retried silently."""

import asyncio
import fcntl
import json
import logging
import re
import time
from collections import Counter

from .db import many, COMMIT, DATA, ROOT, SKILL, db, dump, event, now, one
from .gateway import GatewayError, complete
from . import investigate as agent, inventory, depth, runtime, native

FIXTURE = "method,A↑,B↑,C↑,D↑,avg\nBase,83.0,85.0,82.0,86.0,84.0\nTest,86.0,88.0,84.0,86.0,87.5\n"


class Failed(Exception):
    pass


def heartbeat():
    with db(True) as c:
        c.execute("INSERT OR REPLACE INTO signals VALUES ('runner',?)", (now(),))


def step(j, state, note):
    with db(True) as c:
        if one(c, "SELECT state FROM jobs WHERE id=?", j)["state"] == "cancelled":
            raise Failed("已取消")
        event(c, j, state, note)


def args_for(folder, cfg):
    args = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--ro-bind",
        str(ROOT / ".venv"),
        "/venv",
        "--ro-bind",
        str(SKILL),
        "/skill",
        "--ro-bind",
        str(folder / "in"),
        "/input",
        "--bind",
        str(folder / "out"),
        "/output",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--chdir",
        "/skill",
        "--clearenv",
        "--setenv",
        "PATH",
        "/venv/bin:/usr/bin",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "/usr/bin/prlimit",
        "--cpu=210",
        "--as=4294967296",
        "--fsize=100663296",
        "--nofile=256",
        "--",
        "/venv/bin/python",
        "-B",
        "-E",
        "-s",
        "scripts/audit.py",
    ]
    args.extend("/input/" + p.name for p in sorted((folder / "in").iterdir()))
    if not cfg["rng"]:
        args.append("--skip-rng")
    if cfg["deep"]:
        args.append("--deep-plots")
    if not cfg["images"]:
        args.append("--skip-local-images")
    return args + ["--out", "/output/report"]


def normalize(raw, cfg, files, version=None):
    if not version and raw.get("skill") != "ai-gengtongxue":
        raise Failed("无法识别审查结果")
    partial = bool(raw["failed"])
    warn = raw.get("warnings", [])[:]
    sources = raw.get("sources", {})
    if not sources or all(x.get("status") != "已读取" for x in sources.values()):
        raise Failed("没有可读取的材料，请检查文件是否加密、损坏或格式有误。")
    if any(x.get("status") != "已读取" for x in sources.values()):
        partial = True
    pdf = any(f["alias"].endswith(".pdf") for f in files)
    data = any(f["alias"].endswith(native.DATA) for f in files)
    docs = any(f["alias"].endswith((".ppt", ".pptx", ".docx")) for f in files)
    counts = raw["counts"]
    if pdf and not counts.get("text_characters"):
        warn.append("未获得可提取的 PDF 正文，扫描页和图表需人工回看。")
        partial = True
    if not pdf and not docs:
        warn.append("仅有原始数据，未核对论文中的陈述。")
    elif not data:
        warn.append("未提供独立数据文件，不能据此验证原始实验。")
    else:
        warn.append("跨文件比较需要核对版本与统计口径。未列出对应关系的项目尚未核验。")
    if (
        data
        and not any(
            counts.get(k)
            for k in (
                "tables",
                "measurement_rows",
                "statistics_rows",
                "averages_checked",
                "run_rows",
            )
        )
        and not raw["findings"]
    ):
        warn.append("可复算字段不足，请核实表头、单位与数据格式。")
        partial = True

    def clip(x, k):
        return str(x if x is not None else "")[:k]

    findings = [
        {
            k: clip(f.get(k), limit)
            for k, limit in [
                ("id", 12),
                ("code", 60),
                ("title", 240),
                ("level", 40),
                ("observation", 2000),
                ("followup", 800),
            ]
        }
        | {
            "where": clip(
                " / ".join(map(str, f["where"]))
                if isinstance(f.get("where"), list)
                else f.get("where"),
                700,
            )
        }
        for f in raw["findings"]
    ]
    for record, source in zip(findings, raw["findings"]):
        if record["code"] == "average":
            # Show only the two figures already quoted in the observation.
            # Do not forward the row values or arbitrary script metadata.
            details = source.get("details") or {}
            if all(
                type(details.get(k)) in (int, float) for k in ("reported", "recomputed")
            ):
                record["comparison"] = {
                    k: details[k] for k in ("reported", "recomputed")
                }
    return {
        "engine": raw["skill"],
        "version": raw["version"],
        "commit": version or COMMIT,
        "created": raw["created"],
        "scope": (
            "文档与附件"
            if docs
            else ("论文与原始数据" if data else "论文")
            if pdf
            else "原始数据"
        ),
        "files": [f["alias"] for f in files],
        "partial": partial,
        "failed": raw["failed"],
        "warnings": [clip(w, 400) for w in warn],
        "findings": findings,
        "counts": {k: v for k, v in counts.items() if v},
        "format": cfg["format"],
        "checks": {
            "随机模板": cfg["rng"],
            "深度图形": cfg["deep"],
            "局部图像": cfg["images"],
        },
        "interpretation": "",
    }


async def audit(j, cfg, plan=None):
    folder = DATA / "runs" / j["id"]
    files = json.loads(j["files"])
    if j["kind"] == "test":
        (folder / "in").mkdir(parents=True, exist_ok=True)
        (folder / "in" / "01.csv").write_text(FIXTURE)
        files = [{"alias": "01.csv"}]
    (folder / "out").mkdir()
    step(j["id"], "audit", "执行本轮 Skill · " + cfg.get("skill_name", "内置复算"))
    primary, records = await runtime.screen(j, cfg, plan, folder)
    idx = agent.pages(j["id"]) if j["kind"] == "audit" else {}
    if (
        not primary
        and native.available(idx)
        and all(f.endswith(native.OFFICE) for f in idx)
    ):
        primary = (0, native.fallback(idx), native.VERSION)
    version = None
    if primary:
        rc, raw, version = primary
        dest = folder / "out/report"
        dest.mkdir()
        (dest / "audit.json").write_text(dump(raw))
    else:
        proc = await asyncio.create_subprocess_exec(
            *args_for(folder, cfg),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            try:
                rc = await asyncio.wait_for(proc.wait(), 240)
            except TimeoutError:
                raise Failed("审查超时，请拆分文件或减少深度检查。")
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        out = folder / "out" / "report" / "audit.json"
        if (
            out.is_symlink()
            or out.parent.is_symlink()
            or (
                out.exists()
                and (not out.is_file() or out.stat().st_size > 32 * 1024 * 1024)
            )
        ):
            raise Failed("审查脚本未生成安全有效的报告。")
        raw = (
            native.screen_result(out.read_bytes())
            if out.is_file() and rc in (0, 2)
            else None
        )
        if raw is None:
            if not native.available(idx):
                raise Failed("脚本和原生解析均未取得有效输入。")
            raw = native.fallback(idx)
            raw["warnings"].append(
                "内置复算没有生成有效报告，保留原生解析结果，复算仍需人工核实。"
            )
            rc, version = 2, native.VERSION
            out.parent.mkdir(exist_ok=True)
            out.write_text(dump(raw))
    reader = None
    if idx:
        reader = native.supplement(j["id"], raw, idx, plan and plan.get("depth"))
    report = normalize(raw, cfg, files, version)
    if reader:
        report["reader"] = reader
        if reader["missing"] or (
            any(f["fallback"] for f in reader["files"])
            and not (plan and plan.get("depth"))
        ):
            report["partial"] = True
    if records:
        report["packages"] = records
    for item in records:
        if item.get("gap"):
            report["warnings"].append(item["gap"])
            report["partial"] = True
    if j["kind"] == "audit":
        agent.anchor(report, raw, agent.pages(j["id"]))
        agent.trace(
            j["id"],
            "工具 · " + str(raw["skill"]),
            hits=len(report["findings"]),
            counts=report["counts"],
        )
    if rc == 2:
        report["partial"] = True
    if j["kind"] == "test" and not any(
        f["code"] == "average" for f in report["findings"]
    ):
        raise Failed("合成样例未检出预期均值差异，禁止发布。")
    return report


def model_input(cfg, r, question=""):
    # Only allow machine-generated category identifiers and counts to leave the host.
    codes = Counter(
        f["code"] for f in r["findings"] if re.fullmatch("[a-z0-9_]{1,55}", f["code"])
    )
    labels = {
        "average": "表格均值不符",
        "statistic": "统计检验复算差异",
        "run_summary": "实验汇总差异",
        "accuracy": "准确率复算差异",
        "split_overlap": "划分重叠",
        "row_shift": "行间差值模式",
        "baseline_change": "基线差异",
        "raw_affine": "原始数据线性关系",
        "rng_match": "随机模板候选",
    }
    summary = {labels.get(code, code): n for code, n in codes.items()}
    return "\n".join(
        [
            "你是论文核查助手。依据下面实际命中的检查类别与数量，给出简短的中文复核建议。只写命中的类别，不推断具体数值、实验事实或作者动机。没有命中时说明范围有限。不要复述内部字段，使用中文纯文本，避免重复。先列优先核查项，再给出可操作的核验步骤。",
            cfg["prompt"],
            cfg["format"],
            "检查项目和条数：" + dump(summary),
            "部分检查未完成"
            if r["partial"]
            else "本轮流程完成，不代表论文真实性已验证。",
            question or "给出简明复核建议。",
        ]
    )


SCOPE = {"all": "综合审查", "average": "均值复算", "statistic": "统计检验"}


async def infer(cfg, prompt, kind):
    # Conservative upper bound for byte-level tokenizers including template overhead.
    room = cfg.get("context", 32768) - len(prompt.encode()) - 256
    budget = min(
        room, cfg["limit"], {"plan": 2048, "answer": 4096}.get(kind, cfg["limit"])
    )
    if budget < 128:
        raise GatewayError("context", "上下文不足，请增大上下文或缩短 Skill 与提问。")
    return await complete(cfg | dict(limit=budget), prompt)


def checkpoint(j, a, state, note, report=None):
    with db(True) as c:
        current = one(c, "SELECT state FROM jobs WHERE id=?", j["id"])["state"]
        if current == "cancelled":
            return True
        latest = json.loads(
            one(c, "SELECT plan FROM agents WHERE job=?", j["id"])["plan"]
        )
        if latest.get("pause"):
            a["resume"] = state or "queued"
            state, note = "paused", "已保存进度"
        c.execute(
            "UPDATE agents SET plan=?, checkpoint=coalesce(?,checkpoint) WHERE job=?",
            (dump(a), dump(report) if report else None, j["id"]),
        )
        if state:
            event(c, j["id"], state, note)
        return bool(state)


async def planning(j, cfg, a):
    step(j["id"], "planning", "提取正文、图表和页码索引")
    idx = await agent.index(j["id"], args_for(DATA / "runs" / j["id"], cfg))
    a["indexed"] = sum(len(x) for x in idx.values())
    a["incomplete"] = any(not idx.get(f["alias"]) for f in json.loads(j["files"]))
    # Keep the original evidence policy for jobs queued before the upgrade.
    a["context"] = bool(a.get("use_evidence", a.get("consent")) and a["indexed"])
    if a.get("depth"):
        if not a["context"] or a["incomplete"]:
            raise Failed("材料未完整建立索引，请检查文件或拆分过大附件。")
        a.update(inventory.plan(idx))
        if a.get("auto_start"):
            a["stage"] = "execute"
            checkpoint(j, a, "queued", "已生成计划，开始全文审查")
        else:
            checkpoint(j, a, "planned", "已生成全文计划，请确认")
        return
    types = Counter(f["alias"].split(".")[-1].upper() for f in json.loads(j["files"]))
    material = "、".join(f"{n} 份 {typ}" for typ, n in types.items())
    scopes = {"average": "均值|平均|加权", "statistic": "统计|显著|[pP] ?值|[tT] ?检验"}
    if (
        a["focus"] == "all"
        and not a.get("explicit")
        and re.search("仅|只|专门", a["goal"])
    ):
        matches = [k for k, v in scopes.items() if re.search(v, a["goal"])]
        if len(matches) == 1:
            a["focus"] = matches[0]
    focus = a["focus"]
    options = [
        title
        for k, title in (
            ("rng", "随机模板"),
            ("deep", "深度图形"),
            ("images", "局部图像"),
        )
        if cfg[k] and (k == "rng" or "PDF" in types)
    ]
    a["steps"] = [
        "提取" + material + "中的可读字段",
        {
            "average": "逐行复算均值，核对舍入与加权口径",
            "statistic": "核对可识别的检验统计量、自由度与 p 值",
            "all": "检查可复算指标及统计陈述"
            + ("，启用" + "、".join(options) if options else ""),
        }[focus],
        "标注证据位置、材料缺口和核验建议",
    ]
    a.update(advice="", origin="规则计划")
    if focus == "all":
        a["steps"][1:2] = ["复算表格均值及汇总指标", "核查可识别的统计量及 p 值"] + (
            ["核对" + "、".join(options)] if options else []
        )
    a["priority"] = ""
    if cfg["protocol"] != "offline":
        prompt = (
            "你是论文审查计划助手，尚未读取材料。从计划中选出优先核对项。首行只写“均值”“统计”或“综合”，第二行写一句中文核查重点，不添加任务、结果或数字，不猜测造假。用纯文本。"
            + cfg["prompt"]
            + "\n计划："
            + dump(a["steps"])
            + "\n用户要求："
            + a["goal"]
        )
        try:
            if a["context"]:
                prompt = (
                    agent.GUARD
                    + "\n"
                    + cfg["prompt"]
                    + "\n用户目标："
                    + a["goal"]
                    + "\n材料索引："
                    + dump(agent.outline(idx))[:4700]
                    + "\n已有工具范围："
                    + dump(a["steps"])
                    + "\n请用中文列出针对该文的 2 至 5 个具体核验步骤，结合真实章节、图表或统计方法，不提前宣告结果。每步一行，直接输出纯文本。"
                )
            reply = (await agent.call(j["id"], cfg, "审查规划", prompt, 2048))[
                "text"
            ].strip()
            if a["context"]:
                lines = [v.strip()[:300] for v in reply.splitlines() if v.strip()]
                if len(lines) >= 2:
                    a["steps"] = lines[:6]
                    reply = "请确认本轮核查范围，或补充要求。"

            label, _, detail = reply.partition("\n")
            if label.strip() in ("均值", "统计", "综合") and detail.strip():
                a["advice"] = detail.strip()
                if focus == "all" and label.strip() in ("均值", "统计"):
                    a["priority"] = (
                        "statistic" if label.strip() == "统计" else "average"
                    )
                    if a["priority"] == "statistic":
                        a["steps"][1], a["steps"][2] = a["steps"][2], a["steps"][1]
            else:
                a["advice"] = reply
            a.update(origin="模型计划")
        except GatewayError:
            a["origin"] = "模型不可用，已按 Skill 生成计划"
    checkpoint(j, a, "planned", "请确认审查计划")


def averages(i):
    raw = json.loads((DATA / "runs" / i / "out/report/audit.json").read_text())
    return [
        f.get("details", {}).get("values", [])
        for f in raw["findings"]
        if f["code"] == "average"
    ]


def apply_basis(i, a, report):
    basis = a["basis"]
    report["basis"] = {
        "equal": "用户确认等权",
        "unknown": "口径未确认，等权差异待核实",
        "weighted": "用户指定加权，仅验证给定权重",
    }[basis]
    if basis == "weighted":
        values = averages(i)[0]
        w = a["weights"]
        calc = sum(x * y for x, y in zip(values, w, strict=True)) / sum(w)
        f = next(f for f in report["findings"] if f["code"] == "average")
        f["weighted"] = round(calc, 8)
        f["followup"] = (
            "按提供的权重复算为 "
            + format(calc, ".8g")
            + "。请核实权重来源及舍入精度。原线索为等权对照。"
        )
    if basis != "equal":
        for f in report["findings"]:
            if f["code"] == "average":
                f["level"] = "等权对照 · 待核口径"


async def message(j, cfg):
    if cfg["protocol"] == "offline":
        return {
            "text": "当前为离线复算。请上传材料进行复算，或切换到可对话的模型后提问。"
        }
    step(j["id"], "model", "正在回答")
    with db() as c:
        history = many(
            c,
            """SELECT json_extract(config,'$.message') question,
                      substr(json_extract(result,'$.text'),1,800) answer
               FROM jobs WHERE session=? AND owner=? AND kind='message' AND state='done'
               ORDER BY rowid DESC LIMIT 4""",
            j["session"],
            j["owner"],
        )
    prompt = (
        agent.GUARD + "\n你是论文审查助手。直接回答用户的问题，可以分析用户粘贴的文本。"
        "当前对话未提供附件，不要假称已读论文或已完成核查。需要原文时说明需要哪些材料。"
        "\n审查指令："
        + cfg["prompt"]
        + "\n前序对话："
        + dump(list(reversed(history)))
        + "\n用户消息："
        + cfg["message"]
    )
    reply = await agent.call(j["id"], cfg, "审查对话", prompt)
    return {"text": reply["text"]}


async def chat(j, cfg):
    private = j["kind"] == "follow"
    with db() as c:
        if private:
            q = one(
                c,
                "SELECT q.question,q.run AS parent,s.result AS report FROM chats q JOIN jobs s ON s.id=q.run WHERE q.id=?",
                j["id"],
            )
            table, key = "chats", "run"
        else:
            q = one(
                c,
                "SELECT q.question,q.submission AS parent,s.report FROM questions q JOIN submissions s ON s.id=q.submission WHERE q.id=?",
                j["id"],
            )
            table, key = "questions", "submission"
        previous = many(
            c,
            f"SELECT q.question,s.result FROM {table} q JOIN jobs s ON s.id=q.id WHERE q.{key}=? AND s.state='done' ORDER BY q.rowid DESC LIMIT 4",
            q["parent"],
        )
    report = json.loads(q["report"])
    history = "\n".join(
        "前问："
        + p["question"]
        + "\n前答："
        + json.loads(p["result"]).get("advice", "")[:500]
        for p in reversed(previous)
    )
    target = re.search(r"F\d{3,}", q["question"].upper())
    findings = report["findings"]
    if target:
        findings = [f for f in findings if f["id"] == target.group()]
    elif re.search("平均|均值|加权", q["question"]):
        findings = [f for f in findings if f["code"] == "average"]
    facts = []
    for f in findings[:4]:
        detail = f["observation"]
        if private and f.get("comparison") and f["code"] == "average":
            pos = [x["id"] for x in report["findings"] if x["code"] == "average"].index(
                f["id"]
            )
            try:
                values = averages(q["parent"])[pos]
            except (OSError, IndexError):
                values = []
            if values and len(values) <= 20:
                detail += (
                    "\n等权复算为（"
                    + " + ".join(map(str, values))
                    + "）÷ "
                    + str(len(values))
                    + " = "
                    + str(f["comparison"]["recomputed"])
                )
        facts.append(f["id"] + " · " + detail + "\n" + f["followup"])
    evidence = "\n\n".join(facts) or "本轮没有匹配的可复算线索。"
    if cfg["protocol"] == "offline":
        return {"text": evidence + "\n离线模式仅列出相关证据。"}
    step(j["id"], "model", "根据本轮证据和对话回答")
    prompt = model_input(
        cfg,
        report | dict(findings=findings),
        report.get("basis", "")
        + "\n"
        + history
        + "\n本地界面会附上已核验数值。优先用三到五句话回答最新问题，需要详细说明时再展开，不得编造数据。\n最新问题："
        + q["question"],
    )
    try:
        with db() as c:
            run = (
                q["parent"]
                if private
                else one(c, "SELECT job FROM submissions WHERE id=?", q["parent"])[
                    "job"
                ]
            )
            plan = one(c, "SELECT plan FROM agents WHERE job=?", run)
            access = (
                one(
                    c,
                    "SELECT pdf,data FROM access_files WHERE submission=?",
                    q["parent"],
                )
                if not private
                else {}
            )
        if plan and json.loads(plan["plan"]).get("context"):
            idx = agent.pages(run)
            allowed = {
                k: v
                for k, v in idx.items()
                if private or access and access["pdf" if k.endswith(".pdf") else "data"]
            }
            source = []
            for f in findings[:4]:
                for a in f.get("anchors", [])[:1]:
                    if a["file"] in allowed:
                        source += agent.tool(
                            allowed, report, dict(tool="read_page", **a)
                        )
            match = re.search(r"第\s*(\d+)\s*页", q["question"])
            if match:
                file = next(
                    (n for n in allowed if n in q["question"]), next(iter(allowed), "")
                )
                source = (
                    agent.tool(
                        allowed,
                        report,
                        dict(tool="read_page", file=file, page=match[1]),
                    )
                    + source
                )
            if not source and allowed:
                source = agent.tool(allowed, report, dict(tool="read_page", page=1))
            prompt = (
                agent.GUARD
                + "\n"
                + cfg["prompt"]
                + "\n报告证据："
                + dump(findings[:4])[:3400]
                + "\n授权原文："
                + dump(source)[:4000]
                + "\n对话记录："
                + history[-1500:]
                + "\n请结合已核实证据和页码回答："
                + q["question"]
            )
        advice = (await agent.call(j["id"], cfg, "报告追问", prompt, 4096))["text"]
        return {"text": evidence + "\n\n" + advice, "advice": advice}
    except GatewayError as e:
        return {"text": evidence + "\n\n模型未能回答。" + str(e)}


async def process(j):
    cfg = json.loads(j["config"])
    if j["kind"] == "message":
        return await message(j, cfg)
    if j["kind"] == "doctor":
        step(j["id"], "audit", "离线环境检查与脚本自测")
        return await runtime.doctor(j["id"])
    if j["kind"] == "probe":
        step(j["id"], "model", "正在向所选模型发送测试请求")
        import secrets

        challenge = secrets.token_hex(8)
        result = await agent.call(
            j["id"],
            cfg,
            "测试连接",
            "连通性测试。请仅逐字重复这串随机字符，不添加解释：" + challenge,
            1024,
        )
        if challenge not in result["text"]:
            raise Failed("收到回复但未回显本次随机校验码，请检查网关或缓存")
        return dict(
            requested=cfg["model"], reply=result["text"][:90], **result.get("meta", {})
        )
    if j["kind"] in ("question", "follow"):
        return await chat(j, cfg)
    with db() as c:
        row = one(c, "SELECT * FROM agents WHERE job=?", j["id"])
    a = json.loads(row["plan"]) if row else None
    if a and a["stage"] == "plan":
        return await planning(j, cfg, a)
    if a and a["focus"] != "all":
        cfg = cfg | dict(images=False, deep=False, rng=False)
    if a and row["checkpoint"]:
        report = json.loads(row["checkpoint"])
    else:
        report = await audit(j, cfg, a)
        if a:
            if a.get("incomplete"):
                report["partial"] = True
                report["warnings"].append(
                    "部分附件无法建立文本索引，仅能使用可读的脚本证据。"
                )
            scope = a["focus"]
            if scope != "all":
                report["findings"] = [
                    f for f in report["findings"] if f["code"] == scope
                ]
                report["warnings"].append("仅展示" + SCOPE[scope] + "范围内的线索。")
            report.update(
                focus=SCOPE[scope],
                skill=cfg.get("skill_name", "综合审查"),
                revision=j["rev"],
                model=cfg.get("model_name", cfg.get("model")),
            )
            if a.get("priority"):
                report["findings"].sort(key=lambda f: f["code"] != a["priority"])
            av = (
                averages(j["id"])
                if any(f["code"] == "average" for f in report["findings"])
                else []
            )
            a.update(stage="explain", n=len(av[0]) if len(av) == 1 else 0)
            if av:
                a["question"] = "均值与等权复算结果不一致。原表采用什么口径？"
                a["evidence"] = [
                    dict(where=f["where"], observation=f["observation"])
                    for f in report["findings"]
                    if f["code"] == "average"
                ][:5]
                checkpoint(j, a, "clarify", a["question"], report)
                return None
            if checkpoint(j, a, None, "", report):
                return None
    if a and a.get("basis"):
        apply_basis(j["id"], a, report)
    if a and report.get("packages"):
        notes = "\n".join(x.get("notes", "")[:2600] for x in report["packages"])
        cfg = cfg | dict(
            prompt=cfg["prompt"]
            + "\n本次仅本地核对文献，执行以下规程。机器候选必须回查原件。\n"
            + notes[:3500]
        )
    if a and a.get("depth"):
        idx = await agent.index(j["id"], args_for(DATA / "runs" / j["id"], cfg))
        cfg = cfg | dict(prompt=cfg["prompt"] + "\n" + native.GUIDE)
        done = await depth.run(j, cfg, a, report, idx)
        if done:
            return await runtime.finalize(j["id"], cfg, done, True)
        return
    if cfg["protocol"] != "offline":
        if j["kind"] == "audit":
            backup = report | {
                "partial": True,
                "warnings": report["warnings"] + ["解读中断，已保留离线证据。"],
            }
            with db(True) as c:
                c.execute(
                    "UPDATE jobs SET result=? WHERE id=?", (dump(backup), j["id"])
                )
        step(j["id"], "model", "复算已完成，正在生成分类建议")
        try:
            prompt = model_input(
                cfg,
                report,
                "本轮范围："
                + report.get("focus", "综合审查")
                + "。"
                + report.get("basis", "")
                + " 请给出复核建议。",
            )
            if a and a.get("context"):
                answer = await agent.investigate(
                    j["id"], cfg, a, report, agent.pages(j["id"])
                )
            elif a or j["kind"] == "test":
                answer = await agent.call(j["id"], cfg, "分类解读", prompt)
            else:
                answer = await infer(cfg, prompt, "report")
            report["requested"] = cfg["model"]
            report["returned"] = answer.get("meta", {}).get("returned")
            report["review_mode"] = "原文取证" if a and a.get("context") else "分类解读"
            report["interpretation"] = answer["text"]
            report["response_mode"] = "SSE" if answer["stream"] else "JSON"
        except Exception as exc:
            if j["kind"] == "test" or getattr(exc, "code", "") in ("identity", "usage"):
                raise
            report["partial"] = True
            report["warnings"].append("模型解读暂不可用，已保留脚本复算结果。")
            logging.warning(
                "model error %s on %s",
                getattr(exc, "code", type(exc).__name__),
                j["id"],
            )
    if not report.get("interpretation"):
        report["review_mode"] = "仅脚本检查"
    return await runtime.finalize(j["id"], cfg, report, False) if a else report


async def watch(j, task):
    while not task.done():
        await asyncio.sleep(0.5)
        with db() as c:
            current = one(c, "SELECT state FROM jobs WHERE id=?", j)
            if not current or current["state"] == "cancelled":
                task.cancel()
                return


async def worker():
    while True:
        with db(True) as c:
            j = one(c, "SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1")
            if j:
                event(c, j["id"], "running", "正在准备本轮审查")
        if not j:
            await asyncio.sleep(0.4)
            continue
        task = asyncio.create_task(process(j))
        watchdog = asyncio.create_task(watch(j["id"], task))
        try:
            result = await task
            if result is None:
                continue
            payload = dump(result)
            status = "done"
            note = (
                "已生成结果"
                if j["kind"] != "audit"
                else ("部分完成 · " if result.get("partial") else "")
                + result.get("review_mode", "审查完成")
            )
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            continue
        except (Failed, GatewayError) as exc:
            status = "failed"
            note = str(exc)
            payload = None
        except Exception as e:
            logging.error("job %s failed (%s)", j["id"], type(e).__name__)
            status = "failed"
            note = "审查处理失败，请检查文件或联系管理员。"
            payload = None
        finally:
            watchdog.cancel()
        with db(True) as c:
            current = one(c, "SELECT state FROM jobs WHERE id=?", j["id"])
            if current and current["state"] != "cancelled":
                c.execute("UPDATE jobs SET result=? WHERE id=?", (payload, j["id"]))
                event(c, j["id"], status, note)


async def main():
    with (DATA / "runner.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with db(True) as c:
            for row in c.execute(
                "SELECT id,state FROM jobs WHERE state in ('running','audit','model','planning','deep')"
            ).fetchall():
                if row["state"] == "deep":
                    event(c, row["id"], "paused", "服务重启，继续后补跑未完成项")
                elif row["state"] == "planning":
                    event(c, row["id"], "failed", "计划生成中断，请重新上传")
                elif row["state"] == "model":
                    saved = one(c, "SELECT result FROM jobs WHERE id=?", row["id"])
                    if saved["result"]:
                        event(c, row["id"], "done", "解读中断，保留离线报告")
                    else:
                        event(c, row["id"], "failed", "模型请求状态不明，未重复发送。")
                elif runtime.packages(row["id"]):
                    event(
                        c,
                        row["id"],
                        "failed",
                        "Skill 执行中断，为避免重复调用请重新提交",
                    )
                else:
                    out = DATA / "runs" / row["id"] / "out"
                    if out.exists():
                        out.rename(out.with_name("interrupted-" + str(time.time_ns())))
                    event(c, row["id"], "queued", "服务恢复，重新进行离线检查")

        async def ping():
            while True:
                heartbeat()
                await asyncio.sleep(4)

        await asyncio.gather(ping(), worker(), worker())


if __name__ == "__main__":
    asyncio.run(main())
