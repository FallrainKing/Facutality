"""Manage one disposable, isolated filesystem per authenticated driver connection."""

import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socketserver
import select
import time
from collections import deque
import stat
import subprocess
import tempfile
import threading
import zipfile

HERE = Path(__file__).resolve().parent
STORE = HERE.parent / "store"
SOCK = STORE / "tools.sock"
IMAGE = os.environ.get("FAC_TOOLS_IMAGE", "fac-tools:1")
def capacity():
    """Leave headroom for the DB, worker and child processes on a shared host."""
    if os.getenv("FAC_WORKERS"):
        return max(1, int(os.environ["FAC_WORKERS"]))
    try:
        mb = int(next(x.split()[1] for x in Path("/proc/meminfo").read_text().splitlines()
                      if x.startswith("MemAvailable:"))) // 1024
        return max(1, min(len(os.sched_getaffinity(0)) // 2, (mb - 4096) // 2304))
    except (AttributeError, OSError, StopIteration, ValueError):
        return 3


class Admission:
    def __init__(self, size):
        self.size, self.active = size, 0
        self.cv, self.queue = threading.Condition(), deque()

    @contextlib.contextmanager
    def reserve(self, connection, notify, interval=4):
        ticket = object()
        start = time.monotonic()
        acquired = False
        with self.cv:
            self.queue.append(ticket)
        try:
            while True:
                # A dead caller must never start an orphan container.
                if select.select([connection], [], [], 0)[0]:
                    raise ConnectionAbortedError()
                with self.cv:
                    if self.queue[0] is ticket and self.active < self.size:
                        self.queue.popleft()
                        self.active += 1
                        acquired = True
                        self.cv.notify_all()
                        break
                    position = self.queue.index(ticket) + 1
                if notify:
                    notify(dict(queued=position, waited=int(time.monotonic()-start)))
                with self.cv:
                    self.cv.wait_for(lambda: self.queue[0] is ticket and self.active < self.size,
                                     timeout=interval)
            yield
        finally:
            with self.cv:
                if acquired:
                    self.active -= 1
                else:
                    self.queue.remove(ticket)
                self.cv.notify_all()


SLOTS = Admission(capacity())
CHILDREN = Admission(3)
ACTIONS = {"exec", "read", "list", "write", "collect"}
FRAME = 24 * 1024 * 1024


def check(ok, error="无效工作区参数"):
    if not ok:
        raise ValueError(error)


def checked_file(path, digest):
    check(re.fullmatch("[a-f0-9]{64}", digest))
    check(
        not path.is_symlink()
        and path.is_file()
        and path.parent.resolve() == path.parent,
        "工作区源文件不可用",
    )
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            h.update(block)
    check(h.hexdigest() == digest, "工作区源文件版本不匹配")


def extract(base, spec):
    digest = spec["sha256"]
    check(re.fullmatch("[a-f0-9]{64}", digest))
    archive = STORE / "skill-packages" / (digest + ".zip")
    checked_file(archive, digest)
    root = spec.get("root") or ""
    if root and not root.endswith("/"):
        root += "/"
    base.mkdir()
    expanded = 0
    with zipfile.ZipFile(archive) as z:
        for e in z.infolist():
            if not e.filename.startswith(root) or e.filename == root:
                continue
            name = e.filename[len(root) :]
            check(
                e.orig_filename == e.filename
                and "\\" not in name
                and all(
                    x and x not in (".", "..")
                    for x in name.removesuffix("/").split("/")
                )
                and stat.S_IFMT(e.external_attr >> 16)
                in (0, stat.S_IFREG, stat.S_IFDIR),
                "不安全的归档路径",
            )
            dest = base / name
            if e.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            expanded += e.file_size
            check(
                shutil.disk_usage(base).free > e.file_size + 2**29
                and expanded <= 2**26 + 400 * archive.stat().st_size,
                "工作区空间不足或压缩比异常",
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(e) as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
            dest.chmod(
                0o555
                if ((e.external_attr >> 16) & 0o111 or name.endswith(".sh"))
                else 0o444
            )
    check(any(base.iterdir()), "找不到指定的归档目录")


def stage(base, spec):
    skills = spec.get("skills", [spec] if "sha256" in spec else [])
    (base / "skills").mkdir()
    for index, skill in enumerate(skills, 1):
        extract(base / "skills" / str(index), skill)
    inputs = base / "input"
    inputs.mkdir()
    for item in spec.get("inputs", []):
        source = item["source"]
        alias = item["alias"]
        check(
            re.fullmatch(r"[a-f0-9]{24}-[a-f0-9]{24}\.[a-z0-9]+", source)
            and alias
            and alias not in (".", "..")
            and not re.search(r"[/\\\x00-\x1f\x7f]", alias),
            "无效的原件路径",
        )
        src = STORE / source
        checked_file(src, item["sha256"])
        check(
            shutil.disk_usage(base).free > src.stat().st_size + 2**29,
            "原件工作区空间不足",
        )
        with src.open("rb") as f, (inputs / alias).open("xb") as out:
            shutil.copyfileobj(f, out)
        (inputs / alias).chmod(0o444)
    shutil.copyfile(HERE / "tool_worker.py", base / "worker.py")
    (base / "worker.py").chmod(0o444)
    for p in base.rglob("*"):
        if p.is_dir():
            p.chmod(0o755)


class Network:
    def __init__(self):
        self.lock = threading.Condition()
        self.open = 0
        self.records = []

    def log(self, item):
        # Retain only connection outcomes. URLs, headers and body never enter logs.
        host = str(item.get("host", "")).lower()
        status = str(item.get("status", ""))
        entry = dict(
            host=host if re.fullmatch(r"[a-z0-9.:-]{1,253}", host) else "",
            status=int(status) if re.fullmatch("[0-9]{3}", status) else 0,
        )
        for key in ("port", "bytes"):
            value = item.get(key, 0)
            entry[key] = (
                int(value) if str(value).isdigit() and len(str(value)) <= 18 else 0
            )
        with self.lock:
            self.records.append(entry)

    def drain(self):
        with self.lock:
            self.lock.wait_for(lambda: not self.open, timeout=0.35)
            records, self.records = self.records, []
        return records


@contextlib.contextmanager
def proxy(base, network, online):
    if not online:
        yield
        return
    from http_proxy import handle_proxy

    slots = threading.BoundedSemaphore(24)

    class Egress(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(90)
            if slots.acquire(blocking=False):
                with network.lock:
                    network.open += 1
                try:
                    handle_proxy(self.request, network.log)
                finally:
                    with network.lock:
                        network.open -= 1
                        network.lock.notify_all()
                    slots.release()

    path = base / "egress.sock"
    with socketserver.ThreadingUnixStreamServer(str(path), Egress) as server:
        # Only this job can see the socket. Its host parent is private (0700).
        path.chmod(0o666)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def docker_args(base, name, online):
    args = [
        "docker",
        "run",
        "--rm",
        "-d",
        "--name",
        name,
        "--network=none",
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--pids-limit=96",
        "--cpus=2",
        "--memory=2304m",
        "--memory-swap=2304m",
        "--init",
        "--log-driver=none",
    ]
    mounts = {
        "skills": "/work/skills",
        "input": "/work/input",
        "worker.py": "/worker.py",
    }
    if online:
        mounts["egress.sock"] = "/egress.sock"
    for src, dest in mounts.items():
        args += ["--mount", f"type=bind,src={base/src},dst={dest},readonly"]
    for vol in ["/tmp", "/work/job", "/work/output"]:
        args += [
            "--tmpfs",
            vol + ":rw,noexec,nosuid,nodev,uid=65534,gid=65534,size=1024m",
        ]
    return args + [IMAGE, "python", "-I", "/worker.py", "serve", "21600"]


def invoke(name, msg):
    action = msg["action"]
    check(action in ACTIONS, "未知工作区操作")
    command = ["docker", "exec", "-i", name, "python", "-I", "/worker.py", action]
    with tempfile.TemporaryFile() as out:
        proc = subprocess.run(
            command,
            input=json.dumps(msg.get("payload") or {}, ensure_ascii=False).encode(),
            stdout=out,
            stderr=subprocess.DEVNULL,
            timeout=1500,
        )
        if proc.returncode or out.tell() > FRAME:
            return dict(ok=False, error="工作区进程异常或返回过大，请分块读取")
        out.seek(0)
        result = json.load(out)
        check(type(result.get("ok")) is bool)
        return result


class Handler(socketserver.StreamRequestHandler):
    def respond(self, obj):
        self.wfile.write(json.dumps(obj, ensure_ascii=False).encode() + b"\n")

    def receive(self):
        line = self.rfile.readline(FRAME + 1)
        check(len(line) <= FRAME, "请分块请求")
        if not line:
            return None
        value = json.loads(line)
        check(isinstance(value, dict))
        return value

    def handle(self):
        self.connection.settimeout(7200)
        name = "fac-tools-" + secrets.token_hex(12)
        try:
            spec = self.receive()
        except (OSError, ValueError):
            return
        if not spec:
            return
        pool = CHILDREN if spec.get("child") else SLOTS
        notify = self.respond if spec.pop("admission_events", False) else None
        try:
            with pool.reserve(self.connection, notify):
                self.serve_workspace(spec, name)
        except OSError:
            return

    def serve_workspace(self, spec, name):
        with tempfile.TemporaryDirectory(
            prefix="fac-tools-"
        ) as tmp:
            started = False
            try:
                base = Path(tmp)
                online = spec.get("online", True) is True
                stage(base, spec)
                network = Network()
                with proxy(base, network, online):
                    started = True
                    subprocess.run(
                        docker_args(base, name, online),
                        capture_output=True,
                        check=True,
                        timeout=50,
                    )
                    self.respond(dict(ok=True, online=online, network=[]))
                    while (msg := self.receive()) is not None:
                        result = invoke(name, msg)
                        result["network"] = network.drain()
                        print(
                            "tools.worker",
                            msg["action"],
                            result["ok"],
                            len(result["network"]),
                            flush=True,
                        )
                        self.respond(result)
            except Exception as exc:
                print("tools.worker", type(exc).__name__, flush=True)
                with contextlib.suppress(OSError):
                    self.respond(
                        dict(
                            ok=False,
                            error=(
                                str(exc)
                                if type(exc) is ValueError
                                else "执行工作区异常 " + type(exc).__name__
                            ),
                            network=[],
                        )
                    )
            finally:
                if started:
                    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                        subprocess.run(
                            ["docker", "rm", "-f", name],
                            capture_output=True,
                            timeout=20,
                        )


if __name__ == "__main__":
    os.umask(0o077)
    if SOCK.is_socket():
        SOCK.unlink()
    with socketserver.ThreadingUnixStreamServer(str(SOCK), Handler) as srv:
        SOCK.chmod(0o600)
        srv.serve_forever()
