"""Inside a single-use network namespace. Only the parent can contact the configured API."""

import http.server
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from urllib.parse import urlsplit


def send(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


class Relay(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        s = self.server
        if urlsplit(self.path).path != s.route:
            return self.send_error(403)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size < 32 * 1024 * 1024:
            return self.send_error(413)
        body = json.loads(self.rfile.read(size))
        send(request=body)
        reply = json.loads(sys.stdin.readline())
        raw = reply["wire"].encode()
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "text/event-stream" if reply["stream"] else "application/json",
        )
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def collect():
    files = {}
    root = Path("/work/output")
    total = 0
    for path in [root / "report.md", *root.rglob("*")]:
        if path.is_symlink() or not path.is_file() or path.resolve() != path:
            continue
        name = path.relative_to(root).as_posix()
        if name in files or len(files) >= 300 or "\\" in name or not name.isprintable():
            continue
        if path.suffix.lower() not in {
            ".md",
            ".txt",
            ".csv",
            ".tsv",
            ".json",
            ".jsonl",
            ".pdf",
            ".png",
            ".jpg",
            ".xlsx",
            ".docx",
            ".svg",
            ".html",
        }:
            continue
        with path.open("rb") as f:
            data = f.read(24 * 1024 * 1024 - total + 1)
        if total + len(data) > 24 * 1024 * 1024:
            continue
        files[name] = base64.b64encode(data).decode()
        total += len(data)
    return files


def launch():
    job = json.loads(sys.stdin.readline())
    cli = "/cli/" + job["cli"]
    version = subprocess.check_output([cli, "--version"], text=True).strip()
    send(started=version)
    with http.server.HTTPServer(("127.0.0.1", 0), Relay) as server:
        url = "http://127.0.0.1:" + str(server.server_port)
        env = dict(
            os.environ,
            PYTHONDONTWRITEBYTECODE="1",
            MPLBACKEND="Agg",
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
        )
        claude = job["cli"] == "claude"
        if claude:
            server.route = "/v1/messages"
            env.update(
                ANTHROPIC_BASE_URL=url,
                ANTHROPIC_API_KEY="local-placeholder",
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                CLAUDE_CODE_MAX_RETRIES="0",
                CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(job["limit"]),
            )
            tools = "Read,Write,Edit,Bash,Glob,Grep"
            args = [
                cli,
                "--bare",
                "-p",
                "--model",
                job["model"],
                "--tools",
                tools,
                "--allowedTools",
                tools,
                "--no-session-persistence",
                "--strict-mcp-config",
                "--output-format",
                "json",
            ]
        else:
            server.route = "/v1/responses"
            env.update(CODEX_HOME="/tmp/codex", SHELL="/bin/bash")
            Path("/tmp/codex").mkdir(exist_ok=True)
            provider = (
                'model_providers.fac={name="Factuality",base_url="'
                + url
                + '/v1",wire_api="responses",request_max_retries=0,stream_max_retries=0,stream_idle_timeout_ms=1900000}'
            )
            # The outer OS namespace, not a nested user namespace, is the security boundary.
            args = [
                cli,
                "exec",
                "--json",
                "--ephemeral",
                "--ignore-user-config",
                "--skip-git-repo-check",
                "--sandbox",
                "danger-full-access",
                "--web-search",
                "disabled",
                "--no-subagents",
                "--model",
                job["model"],
                "-c",
                'model_provider="fac"',
                "-c",
                provider,
                "-c",
                "analytics.enabled=false",
                "-c",
                "feedback.enabled=false",
                "-c",
                "model_context_window=" + str(job["context"]),
                "-c",
                "features.shell_tool=true",
                "-",
            ]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        proc = subprocess.run(
            args,
            input=job["prompt"],
            text=True,
            stdout=subprocess.PIPE,
            env=env,
            check=False,
        )
        server.shutdown()
        if proc.returncode:
            send(failed=proc.returncode)
            return
        if claude:
            data = json.loads(proc.stdout)
            if data.get("is_error") or data.get("subtype") != "success":
                send(failed=3)
                return
            send(final=data.get("result", ""), artifacts=collect())
        else:
            done = False
            answer = ""
            for line in proc.stdout.splitlines():
                if not line:
                    continue
                e = json.loads(line)
                if (
                    e["type"] == "item.completed"
                    and e["item"]["type"] == "agent_message"
                ):
                    answer = e["item"]["text"]
                if e["type"] == "turn.completed":
                    done = True
            send(final=answer, artifacts=collect()) if done else send(failed=4)


if __name__ == "__main__":
    launch()
