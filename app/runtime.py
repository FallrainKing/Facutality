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


def info(paths):
    tools = sorted(t for t in TOOLS if "scripts/" + t + ".py" in paths)
    refs = sorted(
        p
        for p in paths
        if p.startswith("references/")
        and Path(p).suffix.lower() in {".md", ".txt", ".csv", ".json"}
    )
    return dict(tools=tools, refs=refs)


def freeze(c, j, cfg, kind):
    if kind not in ("audit", "test", "doctor"):
        return
    for seq, pid in enumerate(cfg.get("skill_ids") or [cfg.get("skill_id")]):
        rows = many(
            c, "select path,content from skill_files where profile=? order by path", pid
        )
        p = one(c, "select name,payload from profiles where id=?", pid)
        if not p or (
            not rows and (kind == "doctor" or cfg.get("protocol") in ("offline", None))
        ):
            continue
        prompt = json.loads(p["payload"])["prompt"]
        files = {r["path"]: r["content"] for r in rows}
        # The editable body is the entry point in the version approved by the admin.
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
    entry = next((name for name in ("audit", "check") if name in spec["tools"]), None)
    if not entry or not all(
        flag in files["scripts/" + entry + ".py"]
        for flag in (b"--doctor", b"--self-test")
    ):
        if not files.get("SKILL.md"):
            fail("缺少 SKILL.md")
        return dict(
            version=pkg["version"],
            tools=[],
            logs=["已校验包结构，未执行自定义脚本，实际运行由 Runner 按 Skill 决定。"],
        )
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


def store_outputs(j, prefix, results):
    for name, content in results.items():
        if re.fullmatch(r"[A-Za-z0-9_./-]{1,160}", name) and not any(
            s in ("", ".", "..") or s.startswith(".") for s in name.split("/")
        ):
            save(j, prefix + "/" + name, content)


async def screen(j, cfg, a, folder):
    """Return primary audit data and bounded context for downstream checks."""
    idx = agent.pages(j["id"])
    if cfg["protocol"] != "offline":
        fail("仅供离线复算使用")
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
            else "check" if "check" in spec["tools"] else None
        )
        if entry and not pkg["enabled"]:
            fail(pkg["name"] + " 的脚本尚未启用，请管理员在 Skill 库自检并启用。")
        if not entry:
            if any(p.startswith("scripts/") and p.endswith(".py") for p in files):
                record["gap"] = "包内脚本缺少受支持的审查入口"
            continue
        rc, log, _ = await invoke(pkg, files, entry, ["--doctor"])
        if rc:
            fail("Skill 环境检查失败")
        save(j["id"], prefix + "/doctor.txt", log.encode())
        args = ["/input/" + p.name for p in sorted((folder / "in").iterdir())]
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
        agent.trace(
            j["id"],
            "读取初筛 · audit.json",
            hits=record["candidates"],
            artifacts=len(out),
        )
        if spec["refs"]:
            record["gap"] = "未进行模型规程阅读，只有脚本初筛"
    if not primary and any(record.get("attempted") for record in records):
        primary = (0, native.fallback(idx), native.VERSION)
    return primary, records


def normalize_sections(text):
    """Reserve H1 for the title and H2 for concern cards and the signed appendix."""
    text = re.sub(r"^# [^\n]*\n*", "", text).strip()
    # Do not infer any finding, move cards into the appendix or fix their substance.
    return re.sub(r"(?mi)^#{1,2}[ \t]+(?!Concern\b|核验附录)", "### ", text)


def caption_evidence(index):
    """Supply raw text around table captions if region detection was inconclusive."""
    from .inventory import CAP

    out = []
    for name, pages in index.items():
        for page in pages:
            body = page["text"]
            for match in CAP.finditer(body):
                if match[1].lower() in ("table", "表"):
                    out.append(
                        f"{name} 第{page['page']}页\n"
                        + body[max(0, match.start() - 850) : match.end() + 850]
                    )
                    if len(out) >= 4:
                        return "\n".join(out)
    return "\n".join(out)
