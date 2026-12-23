"""Single-owner durable queue. A crashed model request is never retried silently."""

import asyncio
import fcntl
import json
import logging
import re
import time
from collections import Counter

from .db import COMMIT, DATA, ROOT, SKILL, db, dump, event, now, one
from .gateway import GatewayError, complete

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


def normalize(raw, cfg, files):
    if raw.get("skill") != "ai-gengtongxue":
        raise Failed("无法识别审查结果")
    partial = bool(raw["failed"])
    warn = raw.get("warnings", [])[:]
    sources = raw.get("sources", {})
    if not sources or all(x.get("status") != "已读取" for x in sources.values()):
        raise Failed("没有可读取的材料，请检查文件是否加密、损坏或格式有误。")
    if any(x.get("status") != "已读取" for x in sources.values()):
        partial = True
    pdf = any(f["alias"].endswith(".pdf") for f in files)
    data = any(not f["alias"].endswith(".pdf") for f in files)
    counts = raw["counts"]
    if pdf and not counts.get("text_characters"):
        warn.append("未获得可提取的 PDF 正文，扫描页和图表需人工回看。")
        partial = True
    if not pdf:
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
        "commit": COMMIT,
        "created": raw["created"],
        "scope": ("论文与原始数据" if data else "论文") if pdf else "原始数据",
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


async def audit(j, cfg):
    folder = DATA / "runs" / j["id"]
    files = json.loads(j["files"])
    if j["kind"] == "test":
        (folder / "in").mkdir(parents=True, exist_ok=True)
        (folder / "in" / "01.csv").write_text(FIXTURE)
        files = [{"alias": "01.csv"}]
    (folder / "out").mkdir()
    step(j["id"], "audit", "正在隔离环境中读取材料并运行 ai-gengtongxue")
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
        rc not in (0, 2)
        or not out.is_file()
        or out.is_symlink()
        or out.parent.is_symlink()
        or out.stat().st_size > 32 * 1024 * 1024
    ):
        raise Failed("审查脚本未生成有效报告，请核对材料格式和资源限制。")
    raw = json.loads(out.read_text())
    report = normalize(raw, cfg, files)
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
            "你是论文核查助手。依据下面实际命中的检查类别与数量，给出简短的中文复核建议。只写命中的类别，不推断具体数值、实验事实或作者动机。没有命中时说明范围有限。不要复述内部字段，不使用 Markdown 标记，不超过 180 字。",
            cfg["prompt"],
            cfg["format"],
            "检查项目和条数：" + dump(summary),
            "部分检查未完成"
            if r["partial"]
            else "本轮流程完成，不代表论文真实性已验证。",
            question or "给出简明复核建议。",
        ]
    )


async def process(j):
    cfg = json.loads(j["config"])
    if j["kind"] == "question":
        with db() as c:
            q = one(
                c,
                "SELECT q.question,s.report FROM questions q JOIN submissions s ON s.id=q.submission WHERE q.id=?",
                j["id"],
            )
        report = json.loads(q["report"])
        if cfg["protocol"] == "offline":
            advice = list(
                dict.fromkeys(
                    f["followup"] for f in report["findings"] if f["followup"]
                )
            )
            return {
                "text": "离线复核清单（未接入问答模型）\n"
                + "\n".join(
                    advice[:8] or report["warnings"][:4] or ["请结合原始材料人工复核。"]
                )
            }
        step(j["id"], "model", "正在生成教师复核建议")
        return await complete(cfg, model_input(cfg, report, q["question"]))
    report = await audit(j, cfg)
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
            answer = await complete(cfg, model_input(cfg, report))
            report["interpretation"] = answer["text"]
            report["response_mode"] = "SSE" if answer["stream"] else "JSON"
        except Exception as exc:
            if j["kind"] == "test":
                raise
            report["partial"] = True
            report["warnings"].append("模型解读暂不可用，已保留脚本复算结果。")
            logging.warning(
                "model error %s on %s",
                getattr(exc, "code", type(exc).__name__),
                j["id"],
            )
    return report


async def watch(j, task):
    while not task.done():
        await asyncio.sleep(0.5)
        with db() as c:
            if one(c, "SELECT state FROM jobs WHERE id=?", j)["state"] == "cancelled":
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
            payload = dump(result)
            status = "done"
            note = "已生成结果"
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
            note = "审查处理失败，请检查文件或联系教师。"
            payload = None
        finally:
            watchdog.cancel()
        with db(True) as c:
            if (
                one(c, "SELECT state FROM jobs WHERE id=?", j["id"])["state"]
                != "cancelled"
            ):
                c.execute("UPDATE jobs SET result=? WHERE id=?", (payload, j["id"]))
                event(c, j["id"], status, note)


async def main():
    with (DATA / "runner.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with db(True) as c:
            for row in c.execute(
                "SELECT id,state FROM jobs WHERE state in ('running','audit','model')"
            ).fetchall():
                if row["state"] == "model":
                    saved = one(c, "SELECT result FROM jobs WHERE id=?", row["id"])
                    if saved["result"]:
                        event(c, row["id"], "done", "解读中断，保留离线报告")
                    else:
                        event(c, row["id"], "failed", "模型请求状态不明，未重复发送。")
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
