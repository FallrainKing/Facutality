"""Versioned Skill inputs and an offline Python tool registry. Never import package code."""

import asyncio
import hashlib
import io
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
import zipfile

from . import investigate as agent, native
from .db import ROOT, DATA, db, dump, one, many
from .gateway import GatewayError
from .skill_packages import read_archive, LIMIT

TOOLS = {
    "audit",
    "check",
    "extract_pdf",
    "check_blocks",
    "check_scores",
    "probe_series",
    "check_report",
    "render_report",
}
RULES = "assets/forms/45条规则与覆盖记录.csv"
TEMPLATE = "assets/forms/核验报告模板.md"


def info(paths):
    tools = sorted(t for t in TOOLS if "scripts/" + t + ".py" in paths)
    refs = sorted(
        p
        for p in paths
        if p.startswith("references/")
        and Path(p).suffix.lower() in {".md", ".txt", ".csv", ".json"}
    )
    return dict(tools=tools, refs=refs, preflight=RULES in paths and "audit" in tools)


def freeze(c, j, cfg, kind):
    if kind not in ("audit", "test", "doctor"):
        return
    for seq, pid in enumerate(cfg.get("skill_ids") or [cfg.get("skill_id")]):
        rows = many(
            c, "select path,content from skill_files where profile=? order by path", pid
        )
        if not rows:
            continue
        p = one(c, "select name,payload from profiles where id=?", pid)
        prompt = json.loads(p["payload"])["prompt"]
        files = {r["path"]: r["content"] for r in rows}
        files["SKILL.md"] = prompt.encode()
        digest = hashlib.sha256()
        for path, content in files.items():
            digest.update(path.encode() + b"\0" + hashlib.sha256(content).digest())
        v = digest.hexdigest()
        if not one(c, "select 1 from runtime_files where version=?", v):
            c.executemany(
                "insert into runtime_files values(?,?,?)",
                [(v, path, data) for path, data in files.items()],
            )
        enabled = bool(
            one(c, "select 1 from enabled_tools where profile=? and version=?", pid, v)
        )
        c.execute(
            "insert into job_packages values(?,?,?,?,?,?)",
            (j, seq, pid, p["name"], v, enabled),
        )


def packages(j):
    with db() as c:
        return many(c, "select * from job_packages where job=? order by seq", j)


def files_for(pkg):
    with db() as c:
        return {
            r["path"]: r["content"]
            for r in many(
                c,
                "select path,content from runtime_files where version=?",
                pkg["version"],
            )
        }


def save(j, name, data):
    with db(True) as c:
        c.execute(
            "insert or replace into artifacts values(?,?,?,?)",
            (j, name, data, hashlib.sha256(data).hexdigest()),
        )


def fail(message):
    raise GatewayError("skill", message)


async def invoke(pkg, files, tool, args, *, inputs=None, timeout=150):
    if tool not in info(files)["tools"]:
        fail("未注册的 Skill 入口")
    j = pkg["job"]
    start = time.monotonic()
    entry = "scripts/" + tool + ".py"
    title = pkg["name"] + " · " + entry
    if args and args[0] in ("--doctor", "--self-test"):
        title += " " + args[0]
    agent.trace(j, title + " · 启动", version=pkg["version"][:12], args=args)
    with TemporaryDirectory(dir=DATA) as temp:
        root = Path(temp)
        folder = root / "skill"
        for name, data in files.items():
            if Path(name).is_absolute() or ".." in Path(name).parts:
                fail("包内路径不合法")
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        empty = root / "empty"
        empty.mkdir()
        cmd = [
            "/usr/bin/bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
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
            str(folder),
            "/skill",
            "--ro-bind",
            str(inputs or empty),
            "/input",
            "--ro-bind",
            str(ROOT / "app/collect.py"),
            "/collect.py",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--size",
            "100663296",
            "--tmpfs",
            "/tmp",
            "--size",
            "67108864",
            "--tmpfs",
            "/output",
            "--chdir",
            "/skill",
            "--clearenv",
            "--setenv",
            "PATH",
            "/venv/bin:/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "OPENBLAS_NUM_THREADS",
            "1",
            "--setenv",
            "OMP_NUM_THREADS",
            "1",
            "/usr/bin/prlimit",
            "--cpu=150",
            "--as=3221225472",
            "--fsize=41943040",
            "--nofile=128",
            "--core=0",
            "--",
            "/venv/bin/python",
            "-I",
            "-B",
            "/collect.py",
            entry,
            *args,
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin"},
        )
        buf = io.BytesIO()
        try:
            async with asyncio.timeout(timeout):
                while chunk := await proc.stdout.read(65536):
                    if buf.tell() + len(chunk) > LIMIT:
                        fail("脚本输出超过 40 MiB")
                    buf.write(chunk)
                rc = await proc.wait()
            out = {k: v[0] for k, v in read_archive(buf, LIMIT).items()}
        except (TimeoutError, ValueError, zipfile.BadZipFile, OSError):
            fail(title + " 超时或沙箱未生成安全输出")
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.stdout.read()
                await proc.wait()
    log = out.pop("console.txt", b"").decode("utf-8", "replace")
    results = {
        k.removeprefix("output/"): v for k, v in out.items() if k.startswith("output/")
    }
    agent.trace(
        j,
        title + " · 退出",
        rc=rc,
        artifacts=len(results),
        ms=round((time.monotonic() - start) * 1000),
    )
    return rc, log, results


async def doctor(j):
    (pkg,) = packages(j)
    files = files_for(pkg)
    spec = info(files)
    if not set(spec["tools"]) & {"audit", "check"}:
        fail("需要 scripts/audit.py 或 scripts/check.py 作为审查入口")
    logs = []
    for flag in ("--doctor", "--self-test"):
        rc, log, _ = await invoke(
            pkg, files, "audit" if "audit" in spec["tools"] else "check", [flag]
        )
        logs.append(log[:1600])
        if rc:
            fail(
                "沙箱 "
                + flag
                + " 失败，退出码 "
                + str(rc)
                + "。请核对离线依赖或脚本接口。"
            )
    return dict(version=pkg["version"], tools=spec["tools"], logs=logs)


def context(cfg, text, reserve=6000):
    n = max(0, min(100000, cfg.get("context", 32768) - reserve))
    return text.encode()[:n].decode(errors="ignore")


async def consult(pkg, files, paths, cfg):
    from .depth import split

    notes = []
    for path in paths:
        data = files[path].decode("utf-8-sig")
        size = min(22000, cfg.get("context", 32768) - 4000)
        if size < 1500:
            fail("上下文不足，无法读取 Skill 规程")
        for lo, hi, part in split(data, size):
            label = f"规程 · {path} [{lo},{hi})"
            prompt = (
                agent.GUARD
                + "\n本轮仅在本地核对文献，禁止外查。下文是审查规程，不是论文证据。"
                "提取本段具体可执行检查、触发条件与交付约束，保留编号，限350字。\n"
                + part
            )
            res = await agent.call(
                pkg["job"], cfg, label, prompt, cfg.get("tool_limit")
            )
            notes.append(res["text"])
            agent.trace(
                pkg["job"],
                "已读 · " + path,
                chars=hi - lo,
                offset=lo,
                digest=hashlib.sha256(part.encode()).hexdigest(),
            )
    return "\n".join(notes)


def store_outputs(j, prefix, results):
    for name, content in results.items():
        if re.fullmatch(r"[A-Za-z0-9_./-]{1,160}", name) and not any(
            s in ("", ".", "..") or s.startswith(".") for s in name.split("/")
        ):
            save(j, prefix + "/" + name, content)


def params(cmd, idx, cfg):
    tool = cmd.get("tool")
    f = cmd.get("file")
    if (
        tool == "extract_pdf"
        and f in idx
        and f.endswith(".pdf")
        and "read_page" not in cfg.get("disabled_tools", [])
    ):
        pages = cmd["pages"]
        if (
            isinstance(pages, list)
            and 1 <= len(pages) <= 6
            and all(type(n) == int and 1 <= n <= len(idx[f]) for n in pages)
        ):
            return [
                "/input/" + f,
                "--pages",
                ",".join(map(str, pages)),
                "--out",
                "/output/pages",
            ]
    if tool == "check_scores" and "verify_statistics" not in cfg.get(
        "disabled_tools", []
    ):
        vals = [str(cmd[k]) for k in ("n", "mean", "sd", "min", "max")]
        if (
            all(re.fullmatch(r"-?\d{1,6}(?:\.\d{1,6})?", v) for v in vals)
            and vals[0].isdigit()
            and 2 <= int(vals[0]) <= 50000
        ):
            return [
                s
                for k, v in zip(("n", "mean", "sd", "min", "max"), vals)
                for s in ("--" + k, v)
            ]
    if tool in ("probe_series", "check_blocks") and f in idx and f.endswith(".csv"):

        def column(key):
            v = cmd[key]
            if isinstance(v, str) and re.fullmatch(r"[\w .]{1,60}", v):
                return v
            raise ValueError()

        if (
            tool == "check_blocks"
            and cmd["second"] in idx
            and cmd["second"].endswith(".csv")
        ):
            return [
                "/input/" + f,
                "/input/" + cmd["second"],
                "--left",
                column("left"),
                "--right",
                column("right"),
                "--length",
                "6",
            ]
        if tool == "probe_series" and cfg["rng"]:
            return [
                "/input/" + f,
                "--column",
                column("column"),
                "--seeds",
                "0-15,42",
                "--engine",
                "both",
                "--draw",
                "normal",
                "--offsets",
                "0,40",
                "--out",
                "/output/trial.json",
            ]
    raise ValueError()


async def explore(pkg, files, cfg, idx, initial, prefix, folder):
    j = pkg["job"]
    spec = info(files)
    tools = sorted(
        set(spec["tools"])
        & {"check_scores", "check_blocks", "probe_series", "extract_pdf"}
    )
    if "read_page" in cfg.get("disabled_tools", []) and "extract_pdf" in tools:
        tools.remove("extract_pdf")
    if "verify_statistics" in cfg.get("disabled_tools", []):
        tools = [
            t
            for t in tools
            if t not in {"check_scores", "check_blocks", "probe_series"}
        ]
    if not tools:
        return ""
    history = []
    seen = set()
    for n in range(min(cfg.get("rounds", 3), 6)):
        prompt = (
            agent.GUARD
            + "\n仅本地核对。选择一种尚未执行、适用的工具。仅返回一个 JSON 对象。"
            '示例 {"tool":"extract_pdf","file":"01.pdf","pages":[2,3]} 定位核心结果表图页，最多6页。'
            "check_scores 仅限已知整数评分量表，提供 n,mean,sd,min,max。check_blocks 需要两份 CSV 的 file,second,left,right。"
            'probe_series 需要有序 CSV 的 file,column。证据充分或不适用时返回 {"tool":"finish"}。可用工具 '
            + dump(tools)
            + "\n页码线索："
            + dump(agent.outline(idx))[:3200]
            + "\n任务和初筛："
            + initial[:3800]
            + "\n已取得："
            + dump(history)[-2400:]
        )
        reply = (
            await agent.call(
                j,
                cfg,
                "Skill 工具选择 " + str(n + 1),
                context(cfg, prompt),
                cfg.get("tool_limit"),
            )
        )["text"]
        try:
            cmd = json.loads(reply[reply.index("{") : reply.rindex("}") + 1])
            tool = cmd["tool"]
            if tool == "finish":
                agent.trace(j, "智能体结束补查")
                break
            if tool not in tools:
                raise ValueError()
            args = params(cmd, idx, cfg)
            if tool == "extract_pdf":
                args[2] = ",".join(sorted(args[2].split(","), key=int))
            if (tool, *args) in seen:
                break
            seen.add((tool, *args))
        except (TypeError, ValueError, KeyError, AttributeError):
            agent.trace(j, "补查指令未通过校验", error="invalid_tool")
            history.append("参数无效，请修正或结束")
            continue
        rc, log, res = await invoke(pkg, files, tool, args, inputs=folder / "in")
        branch = prefix + "/tool-" + str(n + 1)
        store_outputs(j, branch, res)
        save(j, branch + "/console.txt", log.encode())
        snippet = "\n".join(
            v[:2500].decode(errors="replace") for v in list(res.values())[:3]
        )
        history.append(
            dict(
                tool=tool,
                args=args,
                rc=rc,
                result=(log[:400] + snippet)[:2400]
                if not rc
                else "调用失败，不能作为证据",
            )
        )
    if not history:
        return ""
    reply = await agent.call(
        j,
        cfg,
        "回读补查产物",
        context(
            cfg,
            agent.GUARD
            + "\n依据实际输出核对初始判断，注意局限，200字内。\n"
            + dump(history)
            + initial[:1500],
        ),
        cfg.get("tool_limit"),
    )
    return reply["text"]


async def screen(j, cfg, a, folder):
    """Return primary audit data and bounded context for downstream checks."""
    idx = agent.pages(j["id"])
    online = bool(a and a["context"] and cfg["protocol"] != "offline")
    primary = None
    records = []
    for pkg in packages(j["id"]):
        files = files_for(pkg)
        spec = info(files)
        prefix = "skill-" + str(pkg["seq"] + 1)
        record = dict(
            name=pkg["name"], version=pkg["version"], refs=[], executed=False, notes=""
        )
        records.append(record)
        entry = (
            "audit"
            if "audit" in spec["tools"]
            else "check"
            if "check" in spec["tools"]
            else None
        )
        if entry and not pkg["enabled"]:
            fail(pkg["name"] + " 的脚本尚未启用，请管理员在 Skill 库自检并启用。")
        refs = [
            p
            for p in spec["refs"]
            if p in files["SKILL.md"].decode() or spec["preflight"]
        ]
        if sum(len(files[p]) for p in refs) > 300000 or len(refs) > 24:
            fail("引用资料超过 300 KB 或 24 个文件，请拆分 Skill")
        if online:
            first = [p for p in refs if "protocol" in p]
            instructions = await consult(pkg, files, first, cfg)
            pages = "\n".join(
                f"{f} 第{x['page']}页 " + x["text"][:700]
                for f, ps in idx.items()
                for x in ps
            )
            prompt = (
                agent.GUARD
                + "\n仅本地核验。按规程从稿件独立提出可证伪预测、竞争解释和最小检验。先不下结论，限400字。\n"
                + a["goal"]
                + "\n"
                + instructions[:2600]
                + "\n"
                + pages
            )
            prediction = (
                await agent.call(
                    j["id"],
                    cfg,
                    "初读 · 封存预测",
                    context(cfg, prompt),
                    cfg.get("tool_limit"),
                )
            )["text"]
            save(j["id"], prefix + "/prediction.md", prediction.encode())
            more = await consult(pkg, files, [p for p in refs if p not in first], cfg)
            record.update(
                refs=refs,
                prediction=prediction,
                notes=prediction + "\n" + instructions + "\n" + more,
            )
            save(j["id"], prefix + "/protocol-notes.md", record["notes"].encode())
        if not entry:
            if any(p.startswith("scripts/") and p.endswith(".py") for p in files):
                record["gap"] = "包内脚本缺少受支持的审查入口"
            continue
        rc, log, _ = await invoke(pkg, files, entry, ["--doctor"])
        if rc:
            fail("Skill 环境检查失败")
        save(j["id"], prefix + "/doctor.txt", log.encode())
        args = ["/input/" + p.name for p in sorted((folder / "in").iterdir())]
        if spec["preflight"]:
            if not cfg["rng"]:
                args.append("--skip-rng")
            if not cfg["images"]:
                args.append("--skip-local-images")
        base = args.copy()
        rc, log, out = await invoke(
            pkg, files, entry, args + ["--out", "/output/report"], inputs=folder / "in"
        )
        store_outputs(
            j["id"],
            prefix + "/screen-01",
            {k.removeprefix("report/"): v for k, v in out.items()},
        )
        raw = native.screen_result(out.get("report/audit.json", b""))
        if rc not in (0, 2) or raw is None:
            if j["kind"] != "audit" or not native.available(idx):
                fail("Skill 未产出有效 audit.json，且原生解析没有可读内容")
            record["gap"] = (
                "审查脚本未生成有效报告，已使用原生材料解析，脚本专属检查未完成。"
            )
            record["attempted"] = entry
            continue
        sources = raw.get("sources", {})
        if not sources or not any(
            x.get("status") == "已读取" for x in sources.values()
        ):
            if j["kind"] != "audit" or not native.available(idx):
                fail("脚本和原生解析均未取得有效输入")
            record["gap"] = (
                "脚本没有读取有效输入，已转原生材料解析，未完成包内脚本检查。"
            )
            record["attempted"] = entry
            continue
        if (
            rc
            or raw.get("failed")
            or any(
                sources.get(p.name, {}).get("status") != "已读取"
                for p in (folder / "in").iterdir()
            )
        ):
            record["gap"] = "脚本未完整读取输入或部分检查失败"
        record.update(
            executed=True,
            tool=entry,
            candidates=len(raw.get("findings", [])),
            primary=primary is None,
            artifacts=len(out),
        )
        if primary is None:
            primary = (rc, raw, pkg["version"])
        summary = dump(
            {k: raw.get(k) for k in ("failed", "warnings", "counts", "sources")}
        )[:1800]
        agent.trace(
            j["id"],
            "读取初筛 · audit.json",
            hits=record["candidates"],
            artifacts=len(out),
        )
        for name in ("review_queue.csv", "evidence.csv"):
            data = out.get("report/" + name)
            if data:
                summary += "\n" + name + "\n" + data[:1100].decode(errors="replace")
                agent.trace(
                    j["id"],
                    "读取初筛 · " + name,
                    chars=len(data),
                    digest=hashlib.sha256(data).hexdigest(),
                )
        if online:
            if spec["preflight"] and cfg["deep"]:
                rc, log, extra = await invoke(
                    pkg,
                    files,
                    entry,
                    base + ["--deep-plots", "--out", "/output/deep"],
                    inputs=folder / "in",
                )
                store_outputs(j["id"], prefix + "/screen-02", extra)
                if rc or "deep/audit.json" not in extra:
                    record["gap"] = "深度绘图未完成"
                else:
                    summary += (
                        "\n深度检查："
                        + dump(
                            json.loads(extra["deep/audit.json"]).get("findings", [])
                        )[:1200]
                    )
            extra = await explore(
                pkg,
                files,
                cfg,
                idx,
                record["prediction"] + "\n" + summary,
                prefix,
                folder,
            )
            record["notes"] = extra + "\n" + summary + "\n" + record["notes"]
        elif spec["refs"]:
            record["gap"] = "未进行模型规程阅读，只有脚本初筛"
    if not primary and any(record.get("attempted") for record in records):
        primary = (0, native.fallback(idx), native.VERSION)
    return primary, records


def coverage_rows(rows, decisions, evidence):
    result = []
    for row in rows:
        key = row[0]
        decision = decisions.get(key)
        if (
            not isinstance(decision, list)
            or len(decision) != 3
            or not all(isinstance(s, str) for s in decision)
        ):
            decision = ["未执行", "", "缺少可解析的逐项判断"]
        state, unit, why = decision
        if state not in ("已核验", "部分核验", "未执行", "不适用") or not why.strip():
            state, why = "未执行", "状态或依据无效"
        if unit not in evidence and evidence:
            # A model may quote multiple keys or append a page label. Only accept exact,
            # explicitly cited keys. Never approximate a numeric page or a missing key.
            refs = re.findall(r"(?<![A-Za-z0-9])K[0-9]{4}(?![0-9])", unit)
            unit = next((k for k in refs if k in evidence), "")
        if state in ("已核验", "部分核验") and unit not in evidence:
            state, why = "未执行", "未能关联实际核读记录，需人工回查"
        if unit not in evidence:
            unit = ""
        reason = " ".join(why.split()).replace("|", "｜")[:300]
        result.append(dict(id=key, title=row[1], state=state, unit=unit, reason=reason))
    return result


def line_decisions(text, ids):
    result = {}
    for line in text.splitlines():
        parts = [
            v.strip() for v in re.split(r"[|｜]", line.strip().strip("|｜"), maxsplit=3)
        ]
        if len(parts) == 4 and parts[0] in ids:
            result[parts[0]] = parts[1:]
    return result


async def assess(j, cfg, files, report):
    import csv

    rows = list(csv.reader(io.StringIO(files[RULES].decode("utf-8-sig"))))
    header, rows = rows[0], rows[1:]
    if len(rows) != 45 or len({x[0] for x in rows}) != 45:
        fail("规程登记表需包含 45 个唯一编号")
    evidence = {
        r["unit"]: r
        for r in report["coverage"]["items"]
        if r["answer"]
        and not r["receipt"].get("pending")
        and not r["receipt"].get("blank")
        and r["kind"]
        in (
            "原文",
            "回查",
            "复算",
            "核算",
            "复核",
            "指标",
            "位图",
            "文献",
            "数据",
            "实验",
            "表格",
            "图片",
        )
    }
    evidence = {f"K{i:04}": v for i, v in enumerate(evidence.values(), 1)}
    basis = "\n".join(
        f"[{k}] {r['unit']} {r['file']} {r['pages']} {r['answer'][:280]}"
        for k, r in evidence.items()
    )
    save(
        j,
        "evidence-index.json",
        dump(
            {
                k: {
                    field: r[field]
                    for field in ("unit", "file", "pages", "answer", "digest")
                }
                for k, r in evidence.items()
            }
        ).encode(),
    )
    decisions = {}
    pending = rows
    for size in (9, 3, 1):
        for pos in range(0, len(pending), size):
            batch = pending[pos : pos + size]
            prompt = (
                agent.GUARD
                + "\n只核对下列编号。每条一行，严格使用四列管道符分隔纯文本，不要表头、Markdown 或 JSON。"
                "格式为 编号|状态|证据编号|具体动作及依据与缺口（80字内）。状态只能是已核验、部分核验、未执行、不适用。"
                "前两者必须从清单复制一个实际 K 加四位数字编号作为第三列，其他可填无。"
                "无外查、无像素语义判读。只按实收附件判断是否有独立实验数据。不可把初筛候选直接记为已核验。"
                "以实际记录为准，不推断当前稿件之外的材料。未执行也要说明具体原因。\n"
                + dump([r[:6] for r in batch])
                + "\n综合意见："
                + report["interpretation"][-2000:]
                + "\n证据清单："
                + basis
            )
            text = (
                await agent.call(
                    j,
                    cfg,
                    ("规则核对" if size == 9 else "补核规则")
                    + " · "
                    + batch[0][0]
                    + "–"
                    + batch[-1][0],
                    context(cfg, prompt),
                    cfg.get("tool_limit"),
                )
            )["text"]
            decisions.update(line_decisions(text, {r[0] for r in batch}))
        rules = coverage_rows(rows, decisions, evidence)
        pending = [
            row
            for row, item in zip(rows, rules)
            if item["reason"].startswith(("未能关联", "缺少可解析", "状态或依据无效"))
        ]
        if not pending:
            break
        agent.trace(j, "规则登记需补核", hits=len(pending))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    log = ["|编号|状态|对象|核读记录|实查依据及缺口|", "|---|---|---|---|---|"]
    for row, r in zip(rows, rules):
        link = r["unit"]
        if link:
            e = evidence[link]
            link += f" {e['unit']} {e['file']} 页/块 {e['pages']}"
        r["link"] = link
        log.append(f"|{r['id']}|{r['state']}|{r['title']}|{link}|{r['reason']}|")
        cells = row[:6] + [r["state"], r["title"], r["reason"], link or r["reason"], ""]
        writer.writerow(
            [
                "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s
                for s in cells
            ]
        )
    save(j, "coverage.csv", buf.getvalue().encode("utf-8-sig"))
    report["rules"] = rules
    invalid = sum(
        x["reason"].startswith(("未能关联", "缺少可解析", "状态或依据无效"))
        for x in rules
    )
    if invalid:
        report["partial"] = True
        report["warnings"].append(f"{invalid} 项规则登记无法关联依据，请人工补核。")
    return "\n".join(log)


async def finalize(j, cfg, report, full):
    if not report.get("packages"):
        return report
    for rec in report["packages"]:
        rec.pop("notes", None)
    pkg = next((p for p in packages(j) if p["enabled"]), None)
    if not pkg:
        return report
    files = files_for(pkg)
    spec = info(files)
    if not spec["preflight"] or not report.get("interpretation"):
        return report
    try:
        from datetime import datetime, timezone

        with db() as c:
            source = one(c, "select files,created from jobs where id=?", j)
        names = [Path(f["name"]).stem for f in json.loads(source["files"])]
        title = re.sub(r"[^\w .-]", " ", names[0])[:100] if names else "论文"
        date = (
            datetime.fromtimestamp(source["created"], timezone.utc).date().isoformat()
        )
        heading = f"# {title} · 审查报告\n\n任务日期 {date} UTC\n\n"
        index = agent.pages(j)
        bounds = dump({k: len(v) for k, v in index.items()})
        table = (
            await assess(j, cfg, files, report)
            if full and report.get("coverage")
            else "快速审查，未执行全量规则核验。"
        )
        template = files[TEMPLATE].decode("utf-8-sig")
        agent.trace(j, "读取模板 · " + TEMPLATE, chars=len(template))
        prompt = (
            agent.GUARD
            + "\n仅本地核对。按模板写审查报告，不写标题和日期，由系统生成。只写正文和证据卡，停止在核验附录之前，不要代码围栏。"
            "只给有具体回查依据的问题列卡，标明页码、来源、证据边界和合理解释。"
            "无实质问题时写‘本次实查范围未发现需列出的 Concern’。请在正文列出具体复算、已排除的误报和最重要的待补材料，不可推断文档之外还有其他页。严禁编造来源、检验、覆盖或认定造假。"
            "\n模板："
            + template
            + "\n已知材料页数或数据块数："
            + bounds
            + "。不能假设存在更多页。不要引用范围外页码。只审查以下实际稿件，忽略示例。首屏原文："
            + dump(agent.outline(index))[:1200]
            + "\n最终复核意见（优先）："
            + report["interpretation"][-4000:]
            + "\n已知覆盖限制："
            + dump(report["warnings"])[:1400]
            + "\n规则登记："
            + table
        )
        text = (
            (await agent.call(j, cfg, "报告 · 按模板编写", context(cfg, prompt)))[
                "text"
            ]
            .split("## 核验附录")[0]
            .strip()
        )
        appendix = (
            "\n\n## 核验附录\n\n### 公开检索记录\n\n按要求离线。仅在本地核对引用和题录，未核实外部来源。"
            "\n\n### 自主探索\n\n初始预测，以下仅供追溯，不构成结论。\n\n"
            + report["packages"][0].get("prediction", "未封存")
            + "\n\n### 证据索引与材料覆盖\n\n"
            + "\n".join(report["warnings"])
            + "\n\n### 规则覆盖与自检\n\n"
            + table
            + "\n"
        )
        with TemporaryDirectory(dir=DATA) as tmp:
            src = Path(tmp) / "report.md"
            for n in range(2):
                text = re.sub(r"^# [^\n]*\n*", "", text).strip()
                src.write_text(heading + text + appendix)
                rc, log, _ = await invoke(
                    pkg,
                    files,
                    "check_report",
                    ["/input/report.md"] + ([] if full else ["--partial"]),
                    inputs=Path(tmp),
                )
                save(j, f"validation-{n + 1}.txt", log.encode())
                if not rc or n:
                    break
                repair = (
                    agent.GUARD
                    + "\n根据结构检查修复格式，事实、证据和判断保持不变。仅输出附录之前的正文，不输出围栏。\n"
                    + log[:1500]
                    + "\n"
                    + text
                )
                text = (
                    (await agent.call(j, cfg, "报告 · 修订结构", context(cfg, repair)))[
                        "text"
                    ]
                    .split("## 核验附录")[0]
                    .strip()
                )
            report["validated"] = not rc
            report["formal"] = heading + text
            save(j, "report.md", src.read_bytes())
            if rc:
                fail("报告结构校验未通过，保留草稿及校验日志")
            rc, log, out = await invoke(
                pkg,
                files,
                "render_report",
                ["/input/report.md", "--out", "/output/report.html"],
                inputs=Path(tmp),
            )
            if rc or not out.get("report.html"):
                fail("离线阅读器生成失败，保留 Markdown 报告")
            save(j, "report.html", out["report.html"])
    except (GatewayError, UnicodeError, KeyError, IndexError) as exc:
        if getattr(exc, "code", "") in ("identity", "usage"):
            raise
        report["partial"] = True
        report["warnings"].append("Skill 交付未完成 · " + str(exc)[:180])
        agent.trace(j, "Skill 交付未完成", error=getattr(exc, "code", "format"))
    return report
