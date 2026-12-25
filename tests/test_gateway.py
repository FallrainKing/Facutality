import asyncio
import socket

import httpx
import pytest


@pytest.mark.parametrize(
    "proto,raw,want",
    [
        ("chat", "/team/v1/", "/team/v1/chat/completions"),
        ("chat", "/team/v1/chat/completions", "/team/v1/chat/completions"),
        ("messages", "/anthropic", "/anthropic/v1/messages"),
        ("messages", "/v1", "/v1/messages"),
        ("messages", "/v1/messages", "/v1/messages"),
    ],
)
def test_endpoint(proto, raw, want):
    from app.gateway import endpoint

    assert (
        endpoint(proto, "https://gateway.example" + raw)
        == "https://gateway.example" + want
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/other",
        "https://a/v1/v1/messages",
        "https://a/chat/completions",
        "https://k:p@a.com/",
        "https://a/v1?key=x",
    ],
)
def test_reject(url):
    from app.gateway import GatewayError, endpoint

    with pytest.raises(GatewayError):
        endpoint("messages", url)


def resolve_model(monkeypatch, *addresses):
    from app.gateway import resolve

    def records(host, port, *args, **kwargs):
        assert (host, port) == ("model.example", 8443)
        return [(None, None, None, "", (ip, port)) for ip in addresses]

    monkeypatch.setattr(socket, "getaddrinfo", records)
    return asyncio.run(resolve("https://model.example:8443/v1/chat/completions"))


@pytest.mark.parametrize(
    "address",
    ["10.20.1.2", "172.16.1.2", "192.168.1.2", "100.64.1.2", "fd00::9", "1.1.1.1"],
)
def test_model_endpoints_need_no_allowlist(monkeypatch, address):
    monkeypatch.delenv("FAC_PRIVATE_MODELS", raising=False)
    assert resolve_model(monkeypatch, address) == address


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "::1", "::ffff:127.0.0.1", "169.254.169.254", "fe80::1",
        "0.0.0.0", "::", "224.0.0.1", "240.0.0.1", "192.0.2.1",
    ],
)
def test_reject_unsafe_mixed_dns(monkeypatch, address):
    from app.gateway import GatewayError

    with pytest.raises(GatewayError) as exc:
        resolve_model(monkeypatch, "10.2.3.4", address)
    assert exc.value.code == "blocked"


@pytest.mark.parametrize(
    "protocol,data,expected",
    [
        (
            "chat",
            'data: {"choices":[{"delta":{"content":"好"}}]}\n\ndata: [DONE]',
            "好",
        ),
        ("chat", 'data: {"choices":[{"delta":{"content":"好"}}]}', "incomplete"),
        (
            "chat",
            'data: {"choices":[{"delta":{"reasoning_content":"private"},"finish_reason":"stop"}]}',
            "empty",
        ),
        (
            "chat",
            'data: {"choices":[{"delta":{"content":"part"},"finish_reason":"length"}]}',
            "truncated",
        ),
        (
            "messages",
            'data: {"type":"content_block_start","content_block":{"type":"text","text":"首"}}\r\n\r\ndata: {"type":"content_block_delta","delta":{"type":"text_delta","text":"末"}}\ndata: {"type":"message_stop"}',
            "首末",
        ),
        (
            "messages",
            'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"private"}}\ndata: {"type":"message_stop"}',
            "empty",
        ),
        (
            "messages",
            'data: {"type":"error","error":{"message":"private"}}',
            "stream_error",
        ),
        ("messages", '{"content":[{"type":"text","text":"消息"}]}', "消息"),
        ("chat", '{"choices":[{"message":{"content":"正文"}}]}', "正文"),
    ],
)
def test_parser(protocol, data, expected):
    from app.gateway import GatewayError, parse

    async def chunks():
        for b in data.encode():
            yield bytes([b])

    async def run():
        try:
            return (await parse(httpx.Response(200, content=chunks()), protocol))[0]
        except GatewayError as exc:
            return exc.code

    assert asyncio.run(run()) == expected


@pytest.mark.parametrize("code", [400, 401, 403, 404, 429, 500])
def test_errors(code):
    import app.gateway as g

    def fn(req):
        assert req.url.path == "/team/v1/chat/completions"
        return httpx.Response(code, text="secret-provider-body")

    with pytest.raises(g.GatewayError) as exc:
        from unittest.mock import patch

        with patch.object(g, "secret", return_value="testkey"):
            asyncio.run(
                g.forward(
                    dict(
                        url="https://gateway.example/team/v1",
                        protocol="chat",
                        auth="bearer",
                        key="test",
                        limit=200,
                        model="model",
                        stream=True,
                    ),
                    "probe",
                    transport=httpx.MockTransport(fn),
                )
            )
    assert exc.value.code == "http_" + str(code)
    assert "secret" not in str(exc.value)


def test_real_metadata():
    from app.gateway import parse, endpoint

    assert (
        endpoint("responses", "https://example.com")
        == "https://example.com/v1/responses"
    )

    async def run():
        meta = {}
        r = httpx.Response(
            200,
            content='data: {"type":"message_start","message":{"model":"provider-v2","usage":{"input_tokens":8}}}\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"你好"}}\ndata: {"type":"message_delta","usage":{"output_tokens":2}}\ndata: {"type":"message_stop"}'.encode(),
        )
        assert await parse(r, "messages", meta) == ("你好", True)
        assert meta == dict(returned="provider-v2", input_tokens=8, output_tokens=2)
        r = httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "answer"}],
                    }
                ],
            },
        )
        assert await parse(r, "responses") == ("answer", False)

    asyncio.run(run())


def test_usage_follows_stop_event():
    from app.gateway import parse

    meta = {}
    stream = (
        'data: {"model":"upstream","id":"req-12","choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n'
        'data: {"choices":[],"usage":{"prompt_tokens":456,"completion_tokens":9}}\n'
        "data: [DONE]\n"
    )
    result = asyncio.run(parse(httpx.Response(200, content=stream), "chat", meta))
    assert result == ("ok", True)
    assert meta == dict(
        returned="upstream", response_id="req-12", input_tokens=456, output_tokens=9
    )


@pytest.mark.parametrize(
    "option,code", [("strict_model", "identity"), ("require_usage", "usage")]
)
def test_strict_model(monkeypatch, option, code):
    from app import investigate
    from app.gateway import GatewayError

    async def answer(*args):
        return {"text": "ok", "meta": {"returned": "other"}}

    rows = []
    monkeypatch.setattr(investigate, "complete", answer)
    # Isolate the gateway schema from persistence. Cache behavior has its own DB test.
    monkeypatch.setattr(investigate, "reserve", lambda *args: None)
    monkeypatch.setattr(investigate, "settle", lambda *args: None)
    monkeypatch.setattr(investigate, "trace", lambda j, s, **v: rows.append(v))
    cfg = dict(model="selected", limit=4096, protocol="chat")
    with pytest.raises(GatewayError) as exc:
        asyncio.run(investigate.call("id", cfg | {option: True}, "test", "hello"))
    assert exc.value.code == code and rows[0]["call_id"] == rows[1]["call_id"]
    assert rows[1]["error"] == code


@pytest.mark.parametrize("protocol,tail", [
    ("responses", "/responses"),
    ("chat", "/chat/completions"),
    ("messages", "/messages"),
])
def test_versioned_gateway(protocol, tail):
    from app.gateway import endpoint

    base = "https://gateway.example/service/v3"
    for raw in [base, base + "/", base + tail]:
        assert endpoint(protocol, raw) == base + tail


@pytest.mark.parametrize("completed", [True, False])
def test_responses_sentinel_needs_completion(completed):
    from app.gateway import parse, GatewayError

    stream = 'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
    if completed:
        stream += 'data: {"type":"response.completed","response":{"status":"completed","model":"test","usage":{"input_tokens":12,"output_tokens":1}}}\n\n'
    stream += "data: [DONE]\n\n"
    meta = {}
    run = parse(httpx.Response(200, content=stream), "responses", meta)
    if completed:
        assert asyncio.run(run) == ("ok", True)
        assert meta == dict(returned="test", input_tokens=12, output_tokens=1)
    else:
        with pytest.raises(GatewayError) as err:
            asyncio.run(run)
        assert err.value.code == "incomplete"
