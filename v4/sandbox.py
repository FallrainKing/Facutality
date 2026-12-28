"""Unprivileged local control socket. Only fixed, networkless jobs and stdin payloads."""

from pathlib import Path
import os, json, subprocess, socketserver, secrets

SOCK = Path(__file__).resolve().parent.parent / "store" / "sandbox.sock"
ENTRY = """
import base64, json, pathlib, subprocess, sys, resource, os
root=pathlib.Path('/work')
for key,data in json.load(sys.stdin).items():
 p=root/key
 if not p.resolve().is_relative_to(root):raise ValueError()
 p.parent.mkdir(exist_ok=True,parents=True)
 p.write_bytes(base64.b64decode(data,validate=True))
resource.setrlimit(resource.RLIMIT_FSIZE,(8*1024*1024,)*2)
with open('script.log','wb') as out:
 res=subprocess.run([sys.executable,'-I','scripts/run.py'],stdout=out,stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL,timeout=32)
print(json.dumps(dict(status=res.returncode,out=open('script.log','rb').read(16000).decode('utf-8','replace'))))
"""


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(30)
        name = "fac4-script-" + secrets.token_hex(10)
        payload = self.rfile.read(54000001)
        if len(payload) > 54000000:
            return
        args = [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "-i",
            "--network=none",
            "--read-only",
            "--user=65534:65534",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=32",
            "--cpus=1",
            "--memory=512m",
            "--memory-swap=512m",
            "--tmpfs=/work:rw,nosuid,nodev,noexec,size=64m,mode=1777",
            "-w",
            "/work",
            "fac4-base:alt",
            "python",
            "-I",
            "-c",
            ENTRY,
        ]
        result = dict(status=-1, out="")
        try:
            proc = subprocess.run(args, input=payload, capture_output=True, timeout=45)
            if not proc.returncode:
                result = json.loads(proc.stdout)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
        except Exception:
            pass
        print("script sandbox", name, result["status"], flush=True)
        self.wfile.write(json.dumps(result).encode())


if __name__ == "__main__":
    os.umask(0o177)
    if SOCK.is_socket():
        SOCK.unlink()
    with socketserver.UnixStreamServer(str(SOCK), Handler) as server:
        server.serve_forever()
