"""Carry tool calls and tool results all the way through the configured gateway."""

import json
from .db import dump, uid
from .gateway import GatewayError, metadata, stop


def payload(cfg, request):
    protocol = cfg["protocol"]
    p = dict(model=cfg["model"], stream=cfg["stream"] if protocol != "chat" else False)
    tools = request.get("tools", [])
    if protocol == "messages":
        p.update(
            messages=request["messages"],
            system=request.get("system", []),
            tools=[t for t in tools if t.get("input_schema")],
            max_tokens=cfg["limit"],
        )
        if cfg.get("no_thinking"):
            p["thinking"] = {"type": "disabled"}
    elif protocol == "responses":
        p.update(
            input=request["input"],
            instructions=request.get("instructions", ""),
            store=False,
            tools=[t for t in tools if t["type"] in ("function", "custom")],
            max_output_tokens=cfg["limit"],
        )
    else:
        messages = [dict(role="system", content=request.get("instructions", ""))]
        for item in request["input"]:
            kind = item.get("type", "message")
            if kind == "message":
                content = item["content"]
                if isinstance(content, list):
                    if any("text" not in x for x in content):
                        raise GatewayError(
                            "media", "此 Chat 接口暂不支持媒体工具结果。"
                        )
                    content = "".join(x["text"] for x in content)
                messages.append(
                    dict(
                        role="system" if item["role"] == "developer" else item["role"],
                        content=content,
                    )
                )
            elif kind == "function_call":
                if not messages[-1].get("tool_calls"):
                    messages.append(dict(role="assistant", content=None, tool_calls=[]))
                messages[-1]["tool_calls"].append(
                    dict(
                        type="function",
                        id=item["call_id"],
                        function=dict(name=item["name"], arguments=item["arguments"]),
                    )
                )
            elif kind == "function_call_output":
                messages.append(
                    dict(
                        role="tool",
                        tool_call_id=item["call_id"],
                        content=item["output"],
                    )
                )
        p.update(
            messages=messages,
            tools=[
                dict(
                    type="function",
                    function={
                        k: t[k] for k in ("name", "description", "parameters") if k in t
                    },
                )
                for t in tools
                if t["type"] == "function"
            ],
        )
        p[
            (
                "max_completion_tokens"
                if cfg.get("token_field") == "max_completion_tokens"
                else "max_tokens"
            )
        ] = cfg["limit"]
        if cfg.get("no_thinking"):
            p["chat_template_kwargs"] = {"enable_thinking": False}
    if cfg.get("temperature") is not None:
        p["temperature"] = cfg["temperature"]
    return p


def to_response(data):
    choice = data["choices"][0]
    if choice.get("finish_reason") != "tool_calls":
        stop(choice.get("finish_reason"))
    msg = choice["message"]
    out = []
    if msg.get("content"):
        out.append(
            dict(
                type="message",
                id="msg_" + uid(),
                role="assistant",
                status="completed",
                content=[dict(type="output_text", text=msg["content"], annotations=[])],
            )
        )
    for call in msg.get("tool_calls", []):
        out.append(
            dict(
                type="function_call",
                id="fc_" + uid(),
                call_id=call["id"],
                status="completed",
                **call["function"]
            )
        )
    return dict(
        id=data.get("id", "resp_" + uid()),
        status="completed",
        model=data.get("model"),
        output=out,
        object="response",
    )


def expand(data, claude):
    if claude:
        yield dict(
            type="message_start", message=data | dict(content=[], stop_reason=None)
        )
        for i, b in enumerate(data["content"]):
            if b["type"] == "tool_use":
                yield dict(
                    type="content_block_start",
                    index=i,
                    content_block=b | dict(input={}),
                )
                yield dict(
                    type="content_block_delta",
                    index=i,
                    delta=dict(type="input_json_delta", partial_json=dump(b["input"])),
                )
            elif b["type"] == "text":
                yield dict(
                    type="content_block_start", index=i, content_block=b | dict(text="")
                )
                yield dict(
                    type="content_block_delta",
                    index=i,
                    delta=dict(type="text_delta", text=b["text"]),
                )
            else:
                yield dict(type="content_block_start", index=i, content_block=b)
            yield dict(type="content_block_stop", index=i)
        yield dict(
            type="message_delta",
            delta=dict(stop_reason=data["stop_reason"], stop_sequence=None),
            usage=data.get("usage", {}),
        )
        yield dict(type="message_stop")
    else:
        yield dict(
            type="response.created",
            response=data | dict(status="in_progress", output=[]),
        )
        for i, b in enumerate(data["output"]):
            yield dict(type="response.output_item.added", output_index=i, item=b)
            yield dict(type="response.output_item.done", output_index=i, item=b)
        yield dict(type="response.completed", response=data)


def encode(events):
    return "".join(
        "event: " + e["type"] + "\ndata: " + dump(e) + "\n\n" for e in events
    )


def unpack(raw, protocol, meta, stream):
    def usable(item):
        if not isinstance(item, dict):
            return False
        if item.get("type") in ("tool_use", "function_call", "custom_tool_call"):
            return bool(item.get("name"))
        return bool(str(item.get("text") or "").strip()) or any(
            usable(c) for c in item.get("content") or []
        )

    claude = protocol == "messages"
    meaningful = False
    if raw.lstrip().startswith("{"):
        data = json.loads(raw)
        if "error" in data:
            raise GatewayError("provider", "服务商拒绝了工具请求。")
        metadata(data, meta)
        if protocol == "chat":
            data = to_response(data)
        if claude and data.get("stop_reason") == "max_tokens":
            stop("max_tokens")
        if not claude and data.get("status") != "completed":
            raise GatewayError("incomplete", "模型回复中断。")
        meaningful = any(
            usable(c) for c in data.get("content" if claude else "output", [])
        )
        raw = encode(expand(data, claude)) if stream else dump(data)
    else:
        done = False
        for line in raw.splitlines():
            if not line.startswith("data:") or line[5:].strip() in ("", "[DONE]"):
                continue
            e = json.loads(line[5:])
            metadata(e, meta)
            t = e.get("type")
            meaningful |= (
                usable(e.get("item"))
                or usable(e.get("content_block"))
                or usable(e.get("delta"))
                or any(usable(c) for c in (e.get("response") or {}).get("output", []))
                or (
                    t == "response.output_text.delta"
                    and bool(str(e.get("delta") or "").strip())
                )
            )
            if t in ("error", "response.failed", "response.incomplete"):
                raise GatewayError("incomplete", "模型回复中断或输出超过限制。")
            if (
                isinstance(e.get("delta"), dict)
                and e["delta"].get("stop_reason") == "max_tokens"
            ):
                stop("max_tokens")
            if t == ("message_stop" if claude else "response.completed"):
                done = True
        if not done:
            raise GatewayError("incomplete", "模型流未正常结束。")
        if not stream:
            raise GatewayError("format", "模型忽略了非流式请求。")
    if not meaningful:
        raise GatewayError("empty", "服务未返回有效文本或工具调用。")
    if not meta.get("returned"):
        meta["identity"] = "未返回型号"
    return dict(wire=raw, stream=stream, meta=meta)
