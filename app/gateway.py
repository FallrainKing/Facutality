"""Credential boundary for the CLI relay. No direct inference entry point."""

import asyncio
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

import httpx

from .db import secret
from .firework_stream import LiveText


class GatewayError(Exception):
    def __init__(self, code, hint):
        self.code = code
        super().__init__(hint)


LOCAL = "http://127.0.0.1:8000"


BACKUP = "http://127.0.0.1:18611"


def local(url):
    return url in (LOCAL + "/v1/chat/completions", BACKUP + "/v1/chat/completions")


def endpoint(protocol, raw):
    if protocol == "chat" and raw.strip().rstrip("/") in (
        BACKUP,
        BACKUP + "/v1",
        BACKUP + "/v1/chat/completions",
    ):
        return BACKUP + "/v1/chat/completions"
    if protocol == "chat" and raw.strip().rstrip("/") in (
        LOCAL,
        LOCAL + "/v1",
        LOCAL + "/v1/chat/completions",
    ):
        return LOCAL + "/v1/chat/completions"

    try:
        u = urlsplit(raw.strip().rstrip("/"))
        if (
            u.scheme != "https"
            or not u.hostname
            or u.username != None
            or u.password != None
            or u.query
            or u.fragment
            or u.port == 0
            or not re.fullmatch(r"[a-zA-Z0-9.:-]+", u.hostname)
            or not re.fullmatch(r"[/A-Za-z0-9._~-]*", u.path)
            or ".." in u.path
            or "//" in u.path
            or "\\" in raw
        ):
            raise ValueError()
    except ValueError:
        raise GatewayError(
            "address", "地址必须为 HTTPS，不能含凭据、查询、片段或相对路径。"
        )
    tail = {
        "messages": "/messages",
        "chat": "/chat/completions",
        "responses": "/responses",
    }[protocol]
    p = u.path
    if p.endswith(("/messages", "/chat/completions", "/responses")) and not p.endswith(
        tail
    ):
        raise GatewayError("protocol", "请求路径与所选协议不一致，请确认接口类型。")
    if not p.endswith(tail):
        # Preserve a provider's explicit version, including OpenAI-compatible v3.
        p += ("" if re.search(r"/v[0-9]+$", p) else "/v1") + tail
    if "/v1/v1/" in p or p.count(tail) > 1:
        raise GatewayError("duplicate", "地址包含重复端点。")
    return "https://" + u.netloc + p


# Administrators can configure LAN, shared-address and IPv6 ULA endpoints.
# is_private also covers special-purpose addresses that are not LANs.
_INTRANET = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
        "100.64.0.0/10", "fc00::/7",
    )
)


def _model_address(ip):
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if (
        ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_reserved
    ):
        return False
    return ip.is_global or any(ip in net for net in _INTRANET)


async def resolve(url):
    if local(url):
        return "127.0.0.1"
    u = urlsplit(url)
    port = u.port or 443
    records = await asyncio.get_running_loop().getaddrinfo(
        u.hostname, port, type=socket.SOCK_STREAM
    )
    ips = [ipaddress.ip_address(x[4][0]) for x in records]
    if not ips or not all(map(_model_address, ips)):
        raise GatewayError("blocked", "不能使用本机、链路本地或保留地址。")
    return str(next((i for i in ips if i.version == 4), ips[0]))


def stop(reason):
    if reason in ("max_tokens", "length"):
        raise GatewayError("truncated", "输出触及上限，建议调整输出预算。")
    if reason in (
        "refusal",
        "content_filter",
        "tool_calls",
        "tool_use",
        "function_call",
        "pause_turn",
    ):
        raise GatewayError("no_answer", "上游未完成文本回答，请检查模型与任务。")


def text_json(data, protocol):
    if "error" in data:
        raise GatewayError("provider", "上游在成功响应中返回错误。")
    if protocol == "messages":
        stop(data.get("stop_reason"))
        return "".join(
            x.get("text", "") for x in data["content"] if x["type"] == "text"
        )
    if protocol == "responses":
        if data.get("status") != "completed":
            raise GatewayError("incomplete", "Responses 未完整返回")
        return "".join(
            p["text"]
            for m in data.get("output", [])
            for p in m.get("content", [])
            if p.get("type") == "output_text"
        )
    item = data["choices"][0]
    stop(item.get("finish_reason"))
    return item["message"]["content"]


def metadata(data, meta):
    msg = data.get("message") or data.get("response") or data
    rid = msg.get("id")
    if isinstance(rid, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,160}", rid):
        meta["response_id"] = rid
    model = msg.get("model")
    if isinstance(model, str) and re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,150}", model):
        meta["returned"] = model
    for k, v in (msg.get("usage") or {}).items():
        if type(v) == int and k in (
            "prompt_tokens",
            "completion_tokens",
            "input_tokens",
            "output_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        ):
            meta[
                {
                    "prompt_tokens": "input_tokens",
                    "completion_tokens": "output_tokens",
                }.get(k, k)
            ] = v


async def parse(resp, protocol, meta=None):
    if meta is None:
        meta = {}
    stream = "text/event-stream" in resp.headers.get("content-type", "").lower()
    n = 0
    chunks = []
    live = LiveText()
    finish = False
    async for line in resp.aiter_lines():
        n += len(line)
        if n > 32 * 1024 * 1024:
            raise GatewayError("size", "模型响应超出上限。")
        if not line.strip():
            continue
        if line.startswith(("data:", ":", "event:")):
            stream = True
        if not stream:
            chunks.append(line)
            continue
        if not line.startswith("data:"):
            continue
        s = line[5:].strip()
        if not s:
            continue
        if s == "[DONE]" and protocol in ("chat", "responses"):
            # A sentinel terminates transport only. Responses must have its
            # own response.completed event to certify a complete answer.
            if protocol == "chat":
                finish = True
            break
        data = json.loads(s)
        metadata(data, meta)
        if "error" in data or data.get("type") == "error":
            raise GatewayError("stream_error", "网关在流内报告错误。")
        if protocol == "responses":
            if data.get("type") == "response.output_text.delta":
                chunks.append(data["delta"])
            if data.get("type") == "response.completed":
                final = data.get("response") or {}
                if final.get("status", "completed") != "completed":
                    raise GatewayError("incomplete", "Responses 返回不完整")
                if not chunks and final.get("output"):
                    chunks.append(text_json(final, protocol))
                finish = True
            if data.get("type") in ("response.failed", "response.incomplete"):
                raise GatewayError("incomplete", "Responses 返回不完整")
        elif protocol == "messages":
            stop((data.get("delta") or {}).get("stop_reason"))
            if data.get("type") == "message_stop":
                finish = True
                break
            live.consume({"type": "stream_event", "event": data})
        else:
            for choice in data.get("choices", []):
                if choice.get("index", 0) != 0:
                    continue
                reason = choice.get("finish_reason")
                stop(reason)
                value = choice.get("delta", {}).get("content")
                if isinstance(value, str):
                    chunks.append(value)
                if reason == "stop":
                    finish = True
            # Usage-only chunks follow finish_reason on OpenAI-compatible streams.
    if not stream:
        body = json.loads("\n".join(chunks))
        metadata(body, meta)
        answer = text_json(body, protocol)
    elif not finish:
        raise GatewayError(
            "incomplete", "缺少结束事件，请核对协议、网关超时和流式支持。"
        )
    else:
        answer = live.text() if protocol == "messages" else "".join(chunks)
    if not isinstance(answer, str) or not answer.strip():
        raise GatewayError("empty", "未收到可见正文，请核对模型和输出预算。")
    return answer.strip(), stream


async def forward(cfg, prompt, transport=None, *, session=None):
    url = endpoint(cfg["protocol"], cfg["url"])
    token = secret(cfg["key"], True)
    if not token and not local(url):
        raise GatewayError("key", "请填写密钥。")
    u = urlsplit(url)
    headers = {
        "host": u.netloc,
        "accept": "text/event-stream, application/json",
        "content-type": "application/json",
    }
    if not token:
        pass
    elif cfg["auth"] == "bearer":
        headers["Authorization"] = "Bearer " + token
    else:
        headers["x-api-key"] = token
    if cfg["protocol"] == "messages":
        headers["anthropic-version"] = "2023-06-01"
    payload = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": prompt}],
        "stream": cfg["stream"],
        "max_tokens": cfg["limit"],
    }
    if cfg.get("include_usage") and cfg["stream"] and cfg["protocol"] == "chat":
        payload["stream_options"] = {"include_usage": True}
    if cfg.get("temperature") is not None:
        payload["temperature"] = cfg["temperature"]
    if cfg.get("no_thinking") and cfg["protocol"] == "chat":
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    if cfg.get("token_field") == "max_completion_tokens" and cfg["protocol"] == "chat":
        payload["max_completion_tokens"] = payload.pop("max_tokens")
    if cfg["protocol"] == "responses":
        payload.pop("messages")
        payload.update(
            input=prompt, max_output_tokens=payload.pop("max_tokens"), store=False
        )
    if cfg["protocol"] == "messages" and cfg.get("no_thinking"):
        payload["thinking"] = {"type": "disabled"}
    if session is not None:
        from . import session_wire
        payload=session_wire.payload(cfg,session)
    try:
        async with asyncio.timeout(cfg.get("timeout", 210)):
            # Connect to the validated address without a second DNS lookup. TLS uses the original name.
            dest = (
                httpx.URL(url).copy_with(host=await resolve(url))
                if transport is None
                else httpx.URL(url)
            )
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(cfg.get("timeout", 90), connect=10),
                trust_env=False,
                transport=transport,
                follow_redirects=False,
            ) as client:
                async with client.stream(
                    "POST",
                    dest,
                    headers=headers,
                    json=payload,
                    extensions={"sni_hostname": u.hostname},
                ) as resp:
                    code = resp.status_code
                    meta = {"http": code}
                    for header in (
                        "x-request-id",
                        "request-id",
                        "x-ds-trace-id",
                        "x-trace-id",
                    ):
                        ident = resp.headers.get(header, "")
                        if re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,160}", ident) and (
                            not token or token not in ident
                        ):
                            meta["request_id"] = ident
                            break
                    if code != 200:
                        hints = {
                            400: "请求参数不兼容，请核对输出参数名、流式开关和模型。",
                            401: "认证失败，请核对密钥和鉴权方式。",
                            403: "无权限，请检查套餐与访问范围。",
                            404: "模型或接口地址不存在。",
                            422: "请求字段与服务商协议不一致。",
                            429: "服务商限流或额度不足。",
                        }
                        error = GatewayError(
                            "http_" + str(code),
                            f"HTTP {code} · "
                            + hints.get(code, "服务商响应异常或发生重定向。"),
                        )
                        error.meta = meta
                        raise error
                    try:
                        if session is not None:
                            buf=bytearray()
                            async for chunk in resp.aiter_bytes():
                                if len(buf)+len(chunk)>24*1024*1024:
                                    raise GatewayError("size","执行器响应超过限制。")
                                buf.extend(chunk)
                            wire=buf.decode()
                            if token:wire=wire.replace(token,"[hidden]")
                            return session_wire.unpack(wire,cfg["protocol"],meta,session.get("stream",False))
                        text, stream = await parse(resp, cfg["protocol"], meta)
                    except GatewayError as exc:
                        exc.meta = meta
                        raise
                    finally:
                        if token:
                            for k, v in list(meta.items()):
                                if isinstance(v, str) and token in v:
                                    del meta[k]
                    return {
                        "text": (text.replace(token, "[已隐藏]") if token else text),
                        "stream": stream,
                        "meta": meta,
                    }
    except (TimeoutError, httpx.TimeoutException):
        raise GatewayError("timeout", "连接或回复超时，未自动重复请求。")
    except (httpx.HTTPError, OSError):
        raise GatewayError("network", "网络、DNS 或 TLS 验证失败。")
    except (ValueError, KeyError, AttributeError, IndexError, TypeError):
        raise GatewayError("format", "返回内容与所选协议不匹配。")
