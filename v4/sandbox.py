"""Unprivileged local control socket. Only fixed, networkless jobs and stdin payloads."""

from pathlib import Path
import os, json, subprocess, socketserver, secrets, selectors, time

SOCK = Path(__file__).resolve().parent.parent / "store" / "sandbox.sock"
ENTRY = r"""
import base64, json, pathlib, subprocess, sys, resource, os
root=pathlib.Path('/work')
for key,data in json.load(sys.stdin).items():
 p=root/key
 if not p.resolve().is_relative_to(root):raise ValueError()
 p.parent.mkdir(exist_ok=True,parents=True)
 p.write_bytes(base64.b64decode(data,validate=True))
resource.setrlimit(resource.RLIMIT_FSIZE,(8*1024*1024,)*2)
# Separate data plane. A Skill never writes a broker status or a model receipt.
rd,wr=os.pipe()
with open('script.log','wb') as out:
 child=subprocess.Popen([sys.executable,'-I','scripts/run.py'],stdout=out,stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL,pass_fds=(wr,),env=dict(os.environ,FAC_EVENT_FD=str(wr)))
 os.close(wr)
 with os.fdopen(rd,'rb') as pipe:
  remaining=2000000
  while True:
   line=pipe.readline(524289)
   if not line:break
   remaining-=len(line)
   if len(line)>524288 or remaining<0:raise ValueError()
   print(json.dumps(dict(record=line.decode('utf8')),ensure_ascii=False),flush=True)
 status=child.wait()
print(json.dumps(dict(status=status,out=open('script.log','rb').read(16000).decode('utf-8','replace'))))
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
        proc = None
        try:
            proc = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            proc.stdin.write(payload)
            proc.stdin.close()
            end = time.monotonic() + 40
            pending = b""
            budget = 5000000
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                while sel.select(max(0, end - time.monotonic())):
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    budget -= len(chunk)
                    if budget < 0 or time.monotonic() > end:
                        raise TimeoutError()
                    pending += chunk
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        data = json.loads(line)
                        if "record" in data:
                            self.wfile.write(line + b"\n")
                        else:
                            result = dict(
                                status=int(data["status"]), out=str(data["out"])[:16000]
                            )
                if proc.wait(timeout=max(0.1, end - time.monotonic())):
                    result = dict(status=-1, out="")
        except Exception:
            result = dict(status=-1, out="")
            if proc and proc.poll() is None:
                subprocess.run(["docker", "kill", name], capture_output=True, timeout=8)
                proc.kill()
                proc.wait()
        print("script sandbox", name, result["status"], flush=True)
        self.wfile.write(json.dumps(result).encode() + b"\n")


if __name__ == "__main__":
    os.umask(0o177)
    if SOCK.is_socket():
        SOCK.unlink()
    with socketserver.UnixStreamServer(str(SOCK), Handler) as server:
        server.serve_forever()
