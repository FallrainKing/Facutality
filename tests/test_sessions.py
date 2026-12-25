import asyncio
import json
import pytest
from app import sessions, session_wire as wire
from app.gateway import GatewayError


def test_original_name_is_text_in_pdf(monkeypatch):
    from app import report_pdf

    pdfs = []

    class Capture:
        def __init__(self, string, **kw):
            pdfs.append(string)

        def write_pdf(self, **kw):
            return b"test"

    monkeypatch.setattr(report_pdf, "HTML", Capture)
    report_pdf.render_report(
        dict(
            formal="## Concern F-001｜01.pdf 第 1 页",
            rules=[
                dict(
                    id="T01", title="示例项目", state="已核验", reason="01.pdf 第 1 页"
                )
            ],
        ),
        [dict(name="<a>中文_表.pdf", alias="01.pdf")],
    )
    assert "01.pdf" not in pdfs[0] and "&lt;a&gt;中文_表.pdf" in pdfs[0]
    assert "<a>中文" not in pdfs[0]


@pytest.mark.parametrize("protocol", ["messages", "responses", "chat"])
def test_tool_relay_retains_result_and_locks_model(protocol):
    cfg = dict(model="configured", protocol=protocol, limit=8192, stream=True)
    if protocol == "messages":
        body = dict(
            messages=[
                dict(
                    role="user",
                    content=[
                        dict(type="tool_result", tool_use_id="1", content="result")
                    ],
                )
            ],
            tools=[dict(name="Read", input_schema={"type": "object"})],
        )
    else:
        body = dict(
            input=[
                dict(type="function_call", call_id="1", name="read", arguments="{}"),
                dict(type="function_call_output", call_id="1", output="result"),
            ],
            tools=[dict(type="function", name="read", parameters={"type": "object"})],
        )
    data = wire.payload(cfg, body | dict(model="untrusted", url="other", store=True))
    assert data["model"] == "configured" and "url" not in data and not data.get("store")
    assert data["tools"] and "result" in json.dumps(data)
    assert data.get("max_tokens", data.get("max_output_tokens")) == cfg["limit"]
    assert list(sessions.tool_results(body)) == [("1", "result", False)]


def test_chat_produces_native_function_call():
    data = dict(
        id="req",
        model="a",
        choices=[
            dict(
                finish_reason="tool_calls",
                message=dict(
                    tool_calls=[
                        dict(
                            id="i",
                            function=dict(
                                name="exec_command", arguments='{"cmd":"ls"}'
                            ),
                        )
                    ]
                ),
            )
        ],
    )
    meta = {}
    answer = wire.unpack(json.dumps(data), "chat", meta, True)
    assert "function_call" in answer["wire"] and "response.completed" in answer["wire"]
    assert meta["returned"] == "a"


def test_abort_incomplete_provider_stream():
    with pytest.raises(GatewayError, match="未正常结束"):
        wire.unpack('data: {"type":"message_start"}\n\n', "messages", {}, True)


@pytest.mark.parametrize("missing", ["SKILL.md", "01.pdf", "tools", "report", None])
def test_no_fabricated_report(monkeypatch, tmp_path, missing):
    from app import runtime

    def prepare(work, *unused):
        (work / "output").mkdir()
        return "prompt", ["01.pdf"], ["SKILL.md"], []

    async def fake(cfg, work, *args):
        if missing != "report":
            (work / "output/report.md").write_text("# Arbitrary result")
        return dict(
            tools=0 if missing == "tools" else 1,
            turns=2,
            seen=[x for x in ("01.pdf", "SKILL.md") if x != missing],
            returned="m",
            answer="summary",
        )

    monkeypatch.setattr(sessions, "DATA", tmp_path)
    monkeypatch.setattr(sessions, "trace", lambda *a, **k: None)
    monkeypatch.setattr(sessions, "prepare", prepare)
    monkeypatch.setattr(sessions, "session", fake)
    monkeypatch.setattr(runtime, "save", lambda *a: None)
    audit = sessions.execute(dict(id="j", rev=0), dict(model="m"), {})
    if missing:
        with pytest.raises(GatewayError):
            asyncio.run(audit)
    else:
        r = asyncio.run(audit)
        assert (
            r["formal"] == "# Arbitrary result"
            and "rules" not in r
            and "coverage" not in r
        )


def test_kernel_evidence_distinguishes_unused_files(tmp_path):
    for item in ("skills", "input"):
        (tmp_path / item).mkdir()
    path = tmp_path / "skills/SKILL.md"
    path.write_text("task")
    (tmp_path / "input/example.csv").write_text("1")
    watch = sessions.Reads(tmp_path)
    try:
        assert watch.collect() == []
        path.read_text()
        assert watch.collect() == ["skills/SKILL.md"]
        assert watch.collect() == []
    finally:
        watch.close()
