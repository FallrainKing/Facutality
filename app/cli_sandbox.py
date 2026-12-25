"""One official CLI turn inside a network namespace. No app imports, keys or files."""

import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

INSTRUCTIONS = (
    "你是论文审查助手。严格按用户给定的审查任务、证据和输出格式回答。不要调用外部工具。"
)


def emit(data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def events(result, claude):
    """Translate a verified provider reply to the CLI's local streaming interface."""
    text, meta = result["text"], result["meta"]
    usage = {k: meta[k] for k in ("input_tokens", "output_tokens") if k in meta}
    model = meta.get("returned", result["model"])
    if claude:
        msg = {
            "id": "msg_local",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [],
            "usage": usage,
            "stop_reason": None,
            "stop_sequence": None,
        }
        yield {"type": "message_start", "message": msg}
        yield {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        }
        yield {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": text},
        }
        yield {"type": "content_block_stop", "index": 0}
        yield {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": usage,
        }
        yield {"type": "message_stop"}
    else:
        rsp = {
            "id": "resp_local",
            "object": "response",
            "status": "in_progress",
            "model": model,
            "output": [],
        }
        item = {
            "id": "msg_local",
            "type": "message",
            "role": "assistant",
            "content": [],
            "status": "in_progress",
        }
        yield {"type": "response.created", "response": rsp}
        yield {"type": "response.output_item.added", "output_index": 0, "item": item}
        yield {
            "type": "response.output_text.delta",
            "item_id": item["id"],
            "output_index": 0,
            "content_index": 0,
            "delta": text,
        }
        item.update(
            status="completed",
            content=[{"type": "output_text", "text": text, "annotations": []}],
        )
        yield {"type": "response.output_item.done", "output_index": 0, "item": item}
        rsp.update(status="completed", output=[item])
        if len(usage) == 2:
            rsp["usage"] = usage | {"total_tokens": sum(usage.values())}
        yield {"type": "response.completed", "response": rsp}


class Relay(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        route = "/v1/messages" if server.claude else "/v1/responses"
        if server.used or urlsplit(self.path).path != route:
            self.send_error(403)
            return
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 48 * 1024 * 1024:
            self.send_error(413)
            return
        body = json.loads(self.rfile.read(size))
        server.used = True
        emit({"request": body})
        result = json.loads(sys.stdin.readline())
        packets = []
        for i, event in enumerate(events(result, server.claude)):
            if not server.claude:
                event["sequence_number"] = i
            packets.append(
                "event: "
                + event["type"]
                + "\ndata: "
                + json.dumps(event, ensure_ascii=False)
                + "\n\n"
            )
        raw = "".join(packets).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main():
    job = json.loads(sys.stdin.readline())
    cli = "/cli/" + job["cli"]
    version = subprocess.check_output([cli, "--version"], text=True).strip()
    with http.server.HTTPServer(("127.0.0.1", 0), Relay) as server:
        server.used = False
        server.claude = job["cli"] == "claude"
        url = "http://127.0.0.1:" + str(server.server_port)
        env = dict(os.environ)
        if server.claude:
            env.update(
                ANTHROPIC_BASE_URL=url,
                ANTHROPIC_API_KEY="sandbox-only",
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                CLAUDE_CODE_MAX_RETRIES="0",
            )
            args = [
                cli,
                "--bare",
                "-p",
                "--model",
                job["model"],
                "--tools",
                "",
                "--system-prompt",
                INSTRUCTIONS,
                "--no-session-persistence",
                "--strict-mcp-config",
                "--output-format",
                "json",
            ]
        else:
            env["CODEX_HOME"] = "/tmp/codex"
            Path("/tmp/codex").mkdir(exist_ok=True)
            Path("/tmp/instructions").write_text(INSTRUCTIONS)
            provider = (
                'model_providers.fac={name="Facutality",base_url="'
                + url
                + '/v1",wire_api="responses",request_max_retries=0,stream_max_retries=0,'
                "stream_idle_timeout_ms=1900000}"
            )
            args = [
                cli,
                "exec",
                "--json",
                "--ephemeral",
                "--ignore-user-config",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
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
                'model_instructions_file="/tmp/instructions"',
                "-c",
                "features.shell_tool=false",
                "-",
            ]
        emit({"started": version})
        threading.Thread(target=server.serve_forever, daemon=True).start()
        proc = subprocess.run(
            args, input=job["prompt"], text=True, stdout=subprocess.PIPE, env=env, check=False
        )
        if proc.returncode:
            sys.exit(2)
        if server.claude:
            answer = json.loads(proc.stdout)
            if answer.get("is_error") or answer.get("subtype") != "success":
                sys.exit(3)
            emit({"final": answer["result"]})
        else:
            text = None
            done = False
            for line in proc.stdout.split("\n"):
                if not line:
                    continue
                e = json.loads(line)
                if (
                    e["type"] == "item.completed"
                    and e["item"]["type"] == "agent_message"
                ):
                    text = e["item"]["text"]
                if e["type"] == "turn.completed":
                    done = True
            if done and text:
                emit({"final": text})
            else:
                sys.exit(3)


if __name__ == "__main__":
    main()
