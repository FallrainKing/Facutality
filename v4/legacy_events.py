"""Explicitly run a v1 script in its existing isolated tools workspace."""

import base64
from collections.abc import Callable
import json
from pathlib import PurePosixPath
import secrets

_CHUNK = 1024 * 1024

# Executed only by the workspace worker. Do not evaluate Skill code in the API.
# Keep the event stream independent of both the CLI preview and its exit code.
_ENTRY = r"""
import json, os, shutil, subprocess, sys
from pathlib import Path

number, work = sys.argv[1:]
root = Path(work)
cwd = root / "skill"
source = Path("/work/skills") / number
with (root / "events.jsonl").open("xb", buffering=0) as events:
    files, aliases = json.loads((root / "inputs.json").read_bytes())
    shutil.copytree(source, cwd)
    cwd.chmod(0o700)
    for item in cwd.rglob("*"):
        item.chmod(0o700 if item.is_dir() or item.stat().st_mode & 0o111 else 0o600)
    (cwd / "input").mkdir(exist_ok=True)
    for i, (meta, alias) in enumerate(zip(files, aliases, strict=True)):
        shutil.copyfile(Path("/work/input") / alias, cwd / "input" / (str(i)+"-"+meta["name"]))
    (cwd / "fac-inputs.json").write_text(json.dumps(files, ensure_ascii=False), encoding="utf8")
    fd = events.fileno()
    child = subprocess.run(
        [sys.executable, "-I", "-B", "scripts/run.py"],
        cwd=cwd, stdin=subprocess.DEVNULL, pass_fds=(fd,),
        env=dict(os.environ, FAC_EVENT_FD=str(fd)),
    )
sys.exit(child.returncode if child.returncode>=0 else 128-child.returncode)
"""


def _filename(name):
    if (
        not isinstance(name, str)
        or name in ("", ".", "..")
        or any(c in name for c in ("/", "\\", "\0"))
    ):
        raise ValueError("无效的输入文件名")
    return name


def _records(worker, path, network):
    # A UTF-8 character, a JSON string, or even one large event may span chunks.
    # Keep only the unfinished line in memory. Never split Unicode line separators.
    pending = bytearray()
    offset = 0
    while True:
        block = worker.call(
            "read", path=path, encoding="base64", offset=offset, limit=_CHUNK
        )
        network.extend(block.get("network", []))
        if not block.get("ok"):
            raise ValueError("无法读取脚本事件")
        chunk = base64.b64decode(block["data"], validate=True)
        start = 0
        while (end := chunk.find(b"\n", start)) != -1:
            pending.extend(chunk[start : end + 1])
            yield pending.decode("utf-8")
            pending.clear()
            start = end + 1
        pending.extend(chunk[start:])
        offset += len(chunk)
        if not block["truncated"]:
            break
        if not chunk or block.get("next") != offset:
            raise ValueError("脚本事件分块不连续")
    if pending.strip():
        # Accept a final JSON record without LF, never a partial write after a crash.
        last = pending.decode("utf-8")
        json.loads(last)
        yield last


def invoke_entry(worker, index: int, files: list[dict], receive: Callable[[str], None]):
    """Run exactly one selected entry. Stream its original JSONL records to receive."""
    if type(index) is not int or index < 1:
        raise ValueError("无效的技能序号")
    mounted = getattr(worker, "spec", {}).get("inputs", [])
    if mounted and len(mounted) != len(files):
        raise ValueError("原件清单与挂载不一致")
    aliases = []
    for i, f in enumerate(files):
        name = _filename(f["name"])
        fallback = f"{i+1:02d}" + PurePosixPath(name).suffix.lower()
        aliases.append(_filename(mounted[i]["alias"] if mounted else fallback))
    root = "/work/job/entry-" + secrets.token_hex(12)
    content = json.dumps([files, aliases], ensure_ascii=False, allow_nan=False).encode(
        "utf8"
    )
    network = []
    for start in range(0, len(content), _CHUNK):
        block = worker.call(
            "write",
            path=root + "/inputs.json",
            data=base64.b64encode(content[start : start + _CHUNK]).decode("ascii"),
            append=bool(start),
        )
        network.extend(block.get("network", []))
        if not block.get("ok"):
            return dict(block, network=network)
    result = worker.call(
        "exec",
        command=["python", "-I", "-B", "-c", _ENTRY, str(index), root],
        cwd="/work/job",
    )
    network.extend(result.get("network", []))
    result.update(network=network, entry_dir=root + "/skill", event_count=0)
    if not result.get("ok"):
        return result
    records = _records(worker, root + "/events.jsonl", network)
    while True:
        try:
            line = next(records)
        except StopIteration:
            break
        except (ValueError, KeyError, RecursionError):
            # Retain the script's actual return code and diagnostics.
            result.update(ok=False, error="脚本事件流不完整或格式错误")
            break
        receive(line)
        result["event_count"] += 1
    return result
