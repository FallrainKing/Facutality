"""Protocol routing and one-shot CLI supervisor for online inference."""

import asyncio
import json
import os
import re
from pathlib import Path

from . import gateway
from .db import ROOT, dump
from .gateway import GatewayError

ENGINES = {"chat": "codex", "responses": "codex", "messages": "claude"}


_slots = asyncio.Semaphore(2)


def command(cli, *, workspace=None):
    binary = Path(os.getenv("FAC_CLI_DIR", ROOT / "var" / "cli")) / cli
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise GatewayError(
            "cli_missing", "未安装或无法执行 " + cli + "，请联系管理员。"
        )
    mounts = []
    if workspace is not None:
        mounts = [
            "--ro-bind",
            str(ROOT / ".venv"),
            "/venv",
            "--ro-bind",
            str(workspace),
            "/work",
            "--size",
            "134217728",
            "--tmpfs",
            "/work/output",
        ]
    return [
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
        str(binary),
        "/cli/" + cli,
        "--ro-bind",
        str(ROOT / ("app/session_relay.py" if workspace else "app/cli_sandbox.py")),
        "/relay.py",
        *mounts,
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--size",
        "536870912",
        "--tmpfs",
        "/tmp",
        "--chdir",
        "/work" if workspace else "/tmp",
        "--clearenv",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/venv/bin:/usr/bin" if workspace else "/usr/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "TOKIO_WORKER_THREADS",
        "2",
        "--setenv",
        "RAYON_NUM_THREADS",
        "2",
        "--setenv",
        "BUN_JSC_useJIT",
        "0",
        "/usr/bin/prlimit",
        "--cpu=1200" if workspace else "--cpu=90",
        "--fsize=33554432",
        "--nofile=512",
        "--",
        "/usr/bin/python3",
        "-IB",
        "/relay.py",
    ]


def user_message(request, protocol, prompt):
    """Accept just this turn. Never send CLI environment, tools or side requests."""
    key = "messages" if protocol == "messages" else "input"
    last = request[key][-1]
    parts = last["content"]
    if isinstance(parts, str):
        text = parts
    else:
        text = "".join(
            p["text"] for p in parts if p.get("type") in ("text", "input_text")
        )
    if last["role"] != "user" or not text.strip() or text.strip() != prompt.strip():
        raise GatewayError("cli_input", "执行器请求与原审查指令不一致，未发往模型。")
    return text


async def _send(proc, packet):
    proc.stdin.write((dump(packet) + "\n").encode())
    await proc.stdin.drain()


async def _read(proc):
    line = await proc.stdout.readline()
    if not line:
        raise GatewayError("cli_exit", "执行器异常退出，请检查安装版本和运行环境。")
    return json.loads(line)


async def complete(cfg, prompt, transport=None):
    """The sole online route. CLI initiates the request and must finish the turn."""
    async with _slots:
        return await _turn(cfg, prompt, transport)


async def _turn(cfg, prompt, transport):
    cli = ENGINES.get(cfg.get("protocol"))
    if not cli:
        raise GatewayError("protocol", "该协议不能调用在线执行器。")
    proc = None
    receipt = {"executor": cli}
    try:
        async with asyncio.timeout(cfg.get("timeout", 210)):
            proc = await asyncio.create_subprocess_exec(
                *command(cli),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=64 * 1024 * 1024,
                env={"PATH": "/usr/bin"},
            )
            await _send(proc, {"cli": cli, "model": cfg["model"], "prompt": prompt})
            version = (await _read(proc))["started"]
            match = re.fullmatch(
                (
                    r"codex-cli (\d+\.\d+\.\d+)"
                    if cli == "codex"
                    else r"(\d+\.\d+\.\d+) \(Claude Code\)"
                ),
                version,
            )
            if not match:
                raise GatewayError("cli_version", "执行器版本验证失败。")
            receipt["cli_version"] = match[1]
            request = (await _read(proc))["request"]
            message = user_message(request, cfg["protocol"], prompt)
            receipt["forwarded"] = True
            upstream = await gateway.forward(cfg, message, transport)
            receipt.update(upstream["meta"])
            await _send(proc, {**upstream, "model": cfg["model"]})
            proc.stdin.close()
            text = (await _read(proc))["final"]
            if (
                await proc.wait()
                or not isinstance(text, str)
                or text.strip() != upstream["text"]
            ):
                raise GatewayError(
                    "cli_result", "执行器输出与上游回执不一致，未重复请求。"
                )
            return {
                "text": text.strip(),
                "stream": upstream["stream"],
                "meta": receipt | {"cli_completed": True},
            }
    except GatewayError as exc:
        exc.meta = receipt | getattr(exc, "meta", {})
        raise
    except (
        TimeoutError,
        OSError,
        ValueError,
        AttributeError,
        KeyError,
        IndexError,
        TypeError,
    ) as exc:
        err = (
            GatewayError("timeout", "执行器或模型响应超时，未自动重发。")
            if isinstance(exc, TimeoutError)
            else GatewayError("cli_error", "执行器启动或通信失败，未自动重发。")
        )
        err.meta = receipt
        raise err from None
    finally:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.communicate()
