"""Container-only workspace operations. No host credentials or control socket."""

import base64
import contextlib
import json
import os
import selectors
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path("/work")
TMP = Path("/tmp")
UPSTREAM = "/egress.sock"
PROXY = "127.0.0.1", 18080
CHUNK = 1024 * 1024
BULK = 12 * CHUNK


def need(condition, error):
    if not condition:
        raise ValueError(error)


def default_dir():
    first = ROOT / "skills/1"
    return first if first.is_dir() else ROOT / "job"


def path_for(name, writing=False):
    path = Path(name)
    need(".." not in path.parts, "不允许返回上级目录")
    if not path.is_absolute():
        if not path.parts:
            path = default_dir()
        elif path.parts[0] in ("input", "skills", "job", "output"):
            path = ROOT / path
        else:
            path = (ROOT / "job" if writing else default_dir()) / path
    roots = (ROOT / "job", ROOT / "output", TMP) if writing else (ROOT, TMP)
    need(any(path.is_relative_to(p) for p in roots), "路径不可访问")
    need(path.resolve() == path, "不能跟随符号链接")
    return path


def regular(path):
    need(stat.S_ISREG(path.lstat().st_mode), "仅支持普通文件")


def listing(folder, recursive=True):
    need(folder.is_dir(), "目录不存在")
    sizes = {}
    for file in folder.rglob("*") if recursive else folder.glob("*"):
        info = file.lstat()
        if stat.S_ISREG(info.st_mode):
            sizes[str(file.relative_to(folder))] = info.st_size
    return dict(files=sorted(sizes), sizes=sizes)


def portion(data, cap):
    start, size = int(data.get("offset", 0)), int(data.get("limit", cap))
    need(start >= 0 and size > 0, "读取范围无效")
    return start, min(size, cap)


def binary(path, data):
    regular(path)
    start, size = portion(data, BULK)
    with path.open("rb") as f:
        total = os.fstat(f.fileno()).st_size
        f.seek(start)
        value = f.read(size)
    return dict(
        data=base64.b64encode(value).decode(),
        offset=start,
        total=total,
        next=start + len(value),
        truncated=start + len(value) < total,
    )


def read(data):
    path = path_for(data["path"])
    if data.get("encoding") == "base64":
        return binary(path, data)
    regular(path)
    start, size = portion(data, CHUNK)
    parts, total = [], 0
    with path.open("r", encoding="utf-8-sig", errors="replace") as f:
        while buf := f.read(65536):
            if total < start + size and total + len(buf) > start:
                parts.append(buf[max(0, start - total) : start + size - total])
            total += len(buf)
    text = "".join(parts)
    return dict(
        text=text,
        offset=start,
        total=total,
        next=start + len(text),
        truncated=start + len(text) < total,
    )


def write(data):
    path = path_for(data["path"], True)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists():
        regular(path)
    payload = (
        base64.b64decode(data["data"], validate=True)
        if "data" in data
        else data["text"].encode("utf-8")
    )
    flags = os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    flags |= os.O_APPEND if data.get("append") else os.O_TRUNC
    with os.fdopen(os.open(path, flags, 0o600), "wb") as f:
        f.write(payload)
    return dict(bytes=len(payload), total=path.stat().st_size)


def collect(data):
    folder = ROOT / "output"
    if data.get("path"):
        path = Path(data["path"])
        path = path_for(folder / path if not path.is_absolute() else path)
        need(path.is_relative_to(folder), "仅能收取输出区文件")
        if path != folder:
            return binary(path, data)
    index = listing(folder)
    need(
        sum(index["sizes"].values()) <= BULK, "输出较大，请列出输出目录后按文件分块读取"
    )
    result, total = {}, 0
    for name in index["files"]:
        page = binary(path_for(folder / name), {})
        total += page["total"]
        need(total <= BULK and not page["truncated"], "请按文件分块读取")
        result[name] = page["data"]
    return dict(files=result)


def environment():
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/tmp",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
    }
    if Path(UPSTREAM).is_socket():
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
            env[key] = f"http://{PROXY[0]}:{PROXY[1]}"
        env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
    return env


def preview(f, limit):
    length = f.seek(0, os.SEEK_END)
    f.seek(0)
    if length <= limit:
        value = f.read(limit)
    else:
        value = f.read(limit // 2) + b"\n[... truncated ...]\n"
        f.seek(length - limit // 2)
        value += f.read(limit // 2)
    return value.decode("utf-8", "replace"), length


def execute(data):
    command = data.get("argv") or data.get("command")
    if isinstance(command, str) and command.strip():
        command = ["/bin/bash", "-c", command]
    need(
        isinstance(command, list)
        and command
        and all(isinstance(x, str) for x in command),
        "请提供命令或参数数组",
    )
    cwd = path_for(data.get("cwd") or default_dir())
    need(cwd.is_dir(), "命令工作目录不存在")
    seconds = min(1400, max(1, int(data.get("timeout", 300))))
    limit = min(CHUNK, max(512, int(data.get("max_output", 128 * 1024))))
    timed_out = False
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with subprocess.Popen(
            command,
            cwd=cwd,
            env=environment(),
            start_new_session=True,
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=err,
        ) as proc:
            try:
                proc.communicate(data.get("stdin", "").encode(), timeout=seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                # Jobs share files for the session, not background subprocesses.
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        stdout, a = preview(out, limit)
        stderr, b = preview(err, limit)
        # Store large streams before TemporaryFile closes. Never follow job symlinks.
        paths = {}
        for key, stream, length in (("stdout",out,a),("stderr",err,b)):
            if length > limit:
                import shutil
                stream.seek(0)
                folder = path_for(str(ROOT/"job"), writing=True)
                with tempfile.NamedTemporaryFile(dir=folder,prefix="stream-",delete=False) as dst:
                    shutil.copyfileobj(stream,dst)
                    paths[key+"_path"]=dst.name
    return dict(
        code=124 if timed_out else proc.returncode,
        stdout=stdout,
        stderr=stderr,
        stdout_bytes=a,
        stderr_bytes=b,
        timed_out=timed_out,
        truncated=max(a, b) > limit, **paths,
    )


def handle(action, data):
    if action == "list":
        return listing(
            path_for(data.get("path") or default_dir()), data.get("recursive", True)
        )
    return {"read": read, "write": write, "exec": execute, "collect": collect}[action](
        data
    )


class Relay(socketserver.BaseRequestHandler):
    # The only network route is a per-job socket into the host policy proxy.
    def handle(self):
        with socket.socket(
            socket.AF_UNIX
        ) as upstream, selectors.DefaultSelector() as sel:
            left = self.request
            upstream.settimeout(90)
            left.settimeout(90)
            with contextlib.suppress(OSError):
                upstream.connect(UPSTREAM)
                sel.register(left, selectors.EVENT_READ, upstream)
                sel.register(upstream, selectors.EVENT_READ, left)
                while events := sel.select(timeout=90):
                    for key, _ in events:
                        buf = key.fileobj.recv(65536)
                        if not buf:
                            return
                        key.data.sendall(buf)


def serve():
    deadline = int(sys.argv[2])
    signal.alarm(deadline)
    if Path(UPSTREAM).is_socket():
        with socketserver.ThreadingTCPServer(PROXY, Relay) as server:
            server.daemon_threads = True
            server.serve_forever()
    else:
        threading.Event().wait(deadline)


if __name__ == "__main__":
    os.umask(0o077)
    if not Path("/.dockerenv").exists() or os.getuid() != 65534:
        raise SystemExit("container required")
    if sys.argv[1] == "serve":
        serve()
    else:
        try:
            result = dict(ok=True, **handle(sys.argv[1], json.load(sys.stdin)))
        except Exception as exc:
            result = dict(ok=False, error=str(exc)[:512] or type(exc).__name__)
        print(json.dumps(result, ensure_ascii=False))
