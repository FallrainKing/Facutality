"""Offline temporary-workspace checks. Pass --docker for Linux container tests."""

import base64
import hashlib
import json
from pathlib import Path
import socket
import socketserver
import sys
import tempfile
import threading
from unittest.mock import patch
import zipfile

import tool_broker as broker
import tool_worker as worker


def fixture(folder):
    archive = folder / "test.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("example/Docs/版本.txt", "零一二三四五")
        z.writestr("example/helper/check.py", "import sys;print(sys.stdin.read())")
        z.writestr("other/unshared.txt", "separate")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    packages = folder / "skill-packages"
    packages.mkdir()
    archive.rename(packages / (digest + ".zip"))
    source = "a" * 24 + "-" + "b" * 24 + ".txt"
    (folder / source).write_bytes(b"sample")
    return dict(
        skills=[dict(root="example/", sha256=digest)],
        inputs=[
            dict(
                source=source,
                alias="试稿 1.txt",
                sha256=hashlib.sha256(b"sample").hexdigest(),
            )
        ],
    )


def test_workspace():
    with tempfile.TemporaryDirectory() as tmp, patch.object(broker, "STORE", Path(tmp).resolve()):
        spec = fixture(Path(tmp))
        root = (Path(tmp) / "workspace").resolve()
        root.mkdir()
        with patch.object(worker, "ROOT", root), patch.object(
            worker, "TMP", root / "tmp"
        ):
            broker.stage(root, spec)
            assert worker.handle("list", {})["files"] == [
                "Docs/版本.txt",
                "helper/check.py",
            ]
            assert (
                worker.handle("read", dict(path="Docs/版本.txt", offset=2, limit=2))[
                    "text"
                ]
                == "二三"
            )
            assert (
                worker.handle("read", dict(path="input/试稿 1.txt"))["text"] == "sample"
            )
            worker.handle("write", dict(path="output/demo/file", text="123"))
            worker.handle(
                "write", dict(path="output/demo/file", text="45", append=True)
            )
            result = worker.handle("collect", dict(path="demo/file", offset=2, limit=2))
            assert base64.b64decode(result["data"]) == b"34" and result["next"] == 4
            (root / "output/link").symlink_to(root / "input/试稿 1.txt")
            assert set(worker.handle("collect", {})["files"]) == {"demo/file"}
            for action, path in [
                ("write", "input/f"),
                ("read", "../etc/passwd"),
                ("read", "output/link"),
                ("write", "skills/1/test"),
            ]:
                try:
                    worker.handle(action, dict(path=path, text="bad"))
                except ValueError:
                    pass
                else:
                    raise AssertionError("unexpected access")
        args = broker.docker_args(root, "demo", False)
        assert "--network=none" in args and not any("egress.sock" in x for x in args)
        print("PASS manifest, original filenames, path confinement, chunked collection")


def container_test():
    with tempfile.TemporaryDirectory() as tmp, patch.object(broker, "STORE", Path(tmp).resolve()):
        spec = fixture(Path(tmp))
        path = tmp + "/broker.sock"
        with socketserver.ThreadingUnixStreamServer(path, broker.Handler) as srv:
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                for online in (False, True):
                    with socket.socket(socket.AF_UNIX) as conn:
                        conn.settimeout(75)
                        conn.connect(path)
                        with conn.makefile("rwb") as stream:

                            def send(msg):
                                stream.write(json.dumps(msg).encode() + b"\n")
                                stream.flush()
                                res = json.loads(stream.readline())
                                assert res["ok"], res
                                return res

                            def call(action, **payload):
                                return send(dict(action=action, payload=payload))

                            send(
                                dict(spec, online=online)
                                if not online
                                else dict(skills=[])
                            )
                            result = call(
                                "exec",
                                command="pwd; bash --version | head -1; python3.12 -I -V",
                            )
                            assert (
                                result["code"] == 0 and "GNU bash" in result["stdout"]
                            )
                            assert result["stdout"].startswith(
                                "/work/job" if online else "/work/skills/1"
                            )
                            if online:
                                # .local is denied by local proxy policy before DNS.
                                code = """import urllib.request
try:
    urllib.request.urlopen('https://blocked.test.local/',timeout=5)
except OSError as e:
    print(e)
"""
                                result = call(
                                    "exec", argv=["python3.12", "-I", "-c", code]
                                )
                                assert "403" in result["stdout"], result
                                assert result["network"] == [
                                    dict(
                                        host="blocked.test.local",
                                        port=443,
                                        status=403,
                                        bytes=0,
                                    )
                                ], result
                                print(
                                    "PASS urllib HTTPS via task socket, local refusal, no public requests"
                                )
                                continue
                            assert (
                                call("read", path="input/试稿 1.txt")["text"]
                                == "sample"
                            )
                            result = call(
                                "exec",
                                command="python3.12 -I helper/check.py",
                                stdin="check",
                            )
                            assert result["stdout"].strip() == "check", result
                            assert (
                                call("exec", command="echo blocked > /work/input/test")[
                                    "code"
                                ]
                                != 0
                            )
                            assert call("exec", command="sleep 3", timeout=1)[
                                "timed_out"
                            ]
                            call("write", path="/work/job/a", text="persistent")
                            call(
                                "exec", command="cp /work/job/a /work/output/report.txt"
                            )
                            assert (
                                base64.b64decode(call("collect")["files"]["report.txt"])
                                == b"persistent"
                            )
                            print(
                                "PASS isolated script, read-only mount, timeout, persistent workspace"
                            )
            finally:
                srv.shutdown()
                thread.join()


if __name__ == "__main__":
    test_workspace()
    if "--docker" in sys.argv:
        container_test()
