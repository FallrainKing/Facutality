"""Use real isolated CLI processes with controlled upstream responses."""

import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest

from app import executors, gateway, inventory, runtime
from app.db import ROOT


def config(protocol):
    return {
        "url": "https://gateway.example/v1",
        "protocol": protocol,
        "auth": "bearer",
        "key": "unused",
        "model": "demo",
        "limit": 2000,
        "stream": False,
        "timeout": 40,
    }


def test_no_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("FAC_CLI_DIR", str(tmp_path))
    monkeypatch.setattr(gateway, "forward", lambda *args: pytest.fail("direct request"))
    for protocol in executors.ENGINES:
        with pytest.raises(gateway.GatewayError) as failure:
            asyncio.run(executors.complete(config(protocol), "test"))
        assert failure.value.code == "cli_missing"
        assert not failure.value.meta.get("forwarded")


def test_reject_wrong_prompt():
    with pytest.raises(gateway.GatewayError):
        executors.user_message(
            {"input": [{"role": "user", "content": "other"}]}, "chat", "expected"
        )


@pytest.mark.parametrize(
    "protocol,cli,denied",
    [
        ("messages", "claude", False),
        ("chat", "codex", False),
        ("responses", "codex", False),
        ("chat", "codex", True),
    ],
)
def test_cli(monkeypatch, protocol, cli, denied):
    if not (Path(os.getenv("FAC_CLI_DIR", ROOT / "var/cli")) / cli).is_file():
        pytest.skip("Install the official CLI binaries first")
    monkeypatch.setattr(gateway, "secret", lambda *args: "mock-only")
    calls = []

    def adapter(req):
        calls.append(req)
        d = json.loads(req.content)
        assert req.headers["Authorization"] == "Bearer mock-only"
        assert d["model"] == "demo" and "tools" not in d
        assert d.get("max_tokens", d.get("max_output_tokens")) == 2000
        assert (
            d["input"] if protocol == "responses" else d["messages"][-1]["content"]
        ) == "测试 123"
        if denied:
            return httpx.Response(401)
        x = {
            "id": "mock",
            "model": "demo",
            "usage": {"input_tokens": 184, "output_tokens": 3},
        }
        out = {"type": "output_text", "text": "正文 123"}
        if protocol == "chat":
            x.update(
                choices=[{"message": {"content": out["text"]}, "finish_reason": "stop"}]
            )
        elif protocol == "responses":
            x.update(status="completed", output=[{"content": [out]}])
        else:
            x.update(content=[dict(out, type="text")], stop_reason="end_turn")
        return httpx.Response(200, json=x)

    turn = executors.complete(
        config(protocol), "测试 123", httpx.MockTransport(adapter)
    )
    if denied:
        with pytest.raises(gateway.GatewayError) as failure:
            asyncio.run(turn)
        assert failure.value.code == "http_401"
    else:
        answer = asyncio.run(turn)
        assert answer["text"] == "正文 123"
        meta = answer["meta"]
        assert meta["executor"] == cli and meta["cli_completed"] and meta["cli_version"]
        assert meta["output_tokens"] == 3 and meta["input_tokens"] == 184
    assert len(calls) == 1


def test_roman_table_and_uncertainties():
    page = "a\n2 ± 1\n1(1)\nb\n1 ± 1\n2(1)\nc\n2 ± 1\n2(1)\nTABLE IV. Example"
    assert "3 组" in inventory.vertical_rows(page)
    assert "-1、1、0" in inventory.vertical_rows(page)
    assert "TABLE IV" in runtime.caption_evidence(
        {"a.pdf": [{"text": page, "page": 1}]}
    )
    assert not inventory.vertical_rows("a\n1\n2")
    assert not inventory.CAP.search("Table in the manuscript")


def test_bibliography_without_heading():
    refs, _ = inventory.bibliography(
        [
            {
                "page": 1,
                "text": "See [2].\n[1] A. Author (1999)\n[2] B. Author (2001)\n[3] C. Author (2002)",
            }
        ]
    )
    assert len(refs) == 3 and "引用页 1" in refs[1][-1]
    assert not inventory.bibliography(
        [{"page": 1, "text": "[1] term\n[2] list\n[3] list"}]
    )[0]


def test_section_scope():
    assert (
        runtime.normalize_sections("# 稿件\n## 概述\n## Concern F-001｜内容")
        == "### 概述\n## Concern F-001｜内容"
    )
