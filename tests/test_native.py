import io
import zipfile
import asyncio
import pytest
import pymupdf
import openpyxl
from app import native, extract, investigate
from app.gateway import GatewayError


def presentation():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "ppt/presentation.xml",
            '<p xmlns:r="r"><sldIdLst><sldId r:id="b"/><sldId r:id="a"/></sldIdLst></p>',
        )
        z.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<r><x Id="a" Target="slides/slide1.xml" Type="x/slide"/><x Id="b" Target="slides/slide2.xml" Type="x/slide"/></r>',
        )
        z.writestr(
            "ppt/slides/slide2.xml",
            "<s><p><t>Sample size 82</t></p><tbl><tr><tc><p><t>Score</t></p></tc><tc><p><t>65</t></p></tc></tr></tbl></s>",
        )
        z.writestr("ppt/slides/slide1.xml", "<s><p><t>Conclusion</t></p></s>")
        z.writestr(
            "ppt/slides/_rels/slide2.xml.rels",
            '<r><x Id="q" Target="../notesSlides/notesSlide2.xml" Type="x/notesSlide"/><x Id="z" Target="https://example.org/" TargetMode="External" Type="x/image"/></r>',
        )
        z.writestr("ppt/notesSlides/notesSlide2.xml", "<n><p><t>Draft v2</t></p></n>")
    return buf.getvalue()


def workbook():
    book = openpyxl.Workbook()
    book.active.title = "Cohort"
    book.active.append(["score", 82, "=B1+1"])
    book.create_sheet("Validation").append([91, 99])
    f = io.BytesIO()
    book.save(f)
    return f.getvalue()


def test_sheets_and_slides(tmp_path):
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(presentation())
    pages = extract.native(deck)
    assert "Sample size 82" in pages[0]["text"]
    assert "Score | 65" in pages[0]["text"] and "Draft v2" in pages[0]["text"]
    assert pages[1]["text"] == "Conclusion"
    sheet = tmp_path / "data.xlsx"
    sheet.write_bytes(workbook())
    data = extract.native(sheet)
    assert [x["sheet"] for x in data] == ["Cohort", "Validation"]
    assert "=B1+1" in data[0]["text"] and "cached" in data[0]["text"]
    with zipfile.ZipFile(tmp_path / "x.docx", "w") as z:
        z.writestr(
            "word/document.xml", "<body><p><r><t>Study count 42</t></r></p></body>"
        )
    assert extract.native(tmp_path / "x.docx")[0]["text"] == "Study count 42"


def test_blank_folio_not_scan(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page().insert_text((288, 793), "2")
    p = doc.new_page()
    p.insert_text((288, 793), "3")
    p.draw_rect(pymupdf.Rect(100, 200, 300, 400))
    doc.new_page().insert_text((288, 350), "4")
    file = tmp_path / "blank.pdf"
    doc.save(file)
    assert [p["blank"] for p in extract.pdf(file)] == [True, True, False, False]


def test_supplement_keeps_checks_and_honest_gaps(monkeypatch):
    monkeypatch.setattr(investigate, "trace", lambda *a, **k: None)
    sources = {
        "01.pdf": [{"text": "sample"}],
        "02.xlsx": [{"text": "test"}],
        "03.pptx": [],
    }
    raw = {
        "skill": "custom",
        "sources": {"01.pdf": {"status": "已读取"}},
        "findings": [{"code": "statistic"}],
    }
    out = native.supplement("j", raw, sources, True)
    assert [x["fallback"] for x in out["files"]] == [False, True]
    assert out["missing"] == ["03.pptx"] and len(raw["findings"]) == 1


def test_receipt_cache_and_uncertain_outcome(monkeypatch):
    from app.db import init, db, one, job

    init()
    with db(True) as c:
        u = one(c, "select id from users")
        ident = job(c, u["id"], "audit", {}, 1)
    cfg = {"limit": 1024, "protocol": "chat", "model": "demo"}
    seen = []

    async def fake(cfg, prompt):
        seen.append(prompt)
        if prompt == "timeout":
            raise GatewayError("timeout", "timeout")
        if prompt == "limit":
            raise GatewayError("http_429", "limit")
        return {"text": "ok", "stream": False, "meta": {"returned": "demo"}}

    monkeypatch.setattr(investigate, "complete", fake)

    def run(arg):
        return asyncio.run(investigate.call(ident, cfg, "check", arg))

    assert run("ready") == run("ready")
    for step in ("timeout", "held"):
        with pytest.raises(GatewayError) as e:
            run("timeout")
        assert e.value.code == step
    for step in ["http_429"] * 3 + ["held"]:
        with pytest.raises(GatewayError) as e:
            run("limit")
        assert e.value.code == step
    assert seen == ["ready", "timeout", "limit", "limit", "limit"]


def test_legacy_binary_record_types(monkeypatch):
    import olefile, struct

    data = "Sample count 123".encode("utf-16le")
    content = struct.pack("<HHI", 0, 4000, len(data)) + data

    class OLE:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get_size(self, name):
            return len(content)

        def exists(self, name):
            return False

        def openstream(self, name):
            return io.BytesIO(content)

    monkeypatch.setattr(olefile, "OleFileIO", lambda p: OLE())
    assert extract.legacy_ppt("x.ppt")[0]["text"] == "Sample count 123"


def test_uploaded_office_uses_native_skill(monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from app import runner
    from app.main import app
    from app.db import init, db, one, profile, DATA

    init()
    creds = dict(x.split() for x in (DATA / "initial.txt").read_text().splitlines())
    calls = []

    async def response(job, cfg, stage, prompt, limit=None):
        calls.append((stage, prompt))
        answer = "对照数据来源和不同工作表，统计口径与总体样本数需要确认。"
        if stage.startswith("回查"):
            answer = (
                'R1|Sample size 82\nR2|Conclusion\nR3|1 | ["score", 82\nR4|1 | [91, 99]\n'
                + answer
            )
        return dict(text=answer, stream=False, meta=dict(returned="local-test"))

    monkeypatch.setattr(investigate, "call", response)
    with TestClient(app, headers={"X-Facutality": "1"}) as c:
        assert c.post(
            "/v1/login", json={"name": "teacher", "password": creds["teacher"]}
        ).is_success
        with db(True) as conn:
            course = one(conn, "select id from courses")["id"]
            mid = profile(
                conn,
                course,
                "model",
                "local-test",
                {
                    "protocol": "chat",
                    "model": "local-test",
                    "context": 65536,
                    "limit": 8192,
                    "url": "https://example.org/v1",
                },
            )
        sid = c.post("/v1/sessions", json={}).json()["id"]
        profiles = c.get("/v1/library").json()["profiles"]
        skill = next(
            p["id"]
            for p in profiles
            if p["kind"] == "skill" and p["spec"].get("scope", "all") == "all"
        )
        upload = c.post(
            "/v1/sessions/" + sid + "/batches",
            headers={"Idempotency-Key": uuid4().hex},
            data={"model_id": mid, "skill_ids": [skill]},
            files=[
                ("files", ("a.pptx", presentation())),
                ("files", ("b.xlsx", workbook())),
            ],
        )
        assert upload.status_code == 202
        job = upload.json()["id"]

        def run():
            with db() as conn:
                row = one(conn, "select * from jobs where id=?", job)
            return asyncio.run(runner.process(row))

        assert run() is None
        r = run()
        assert r["reader"]["files"][0]["fallback"]
        assert r["coverage"]["windows"] == 1
        assert r["coverage"]["read"] == 4
        assert not any(s.startswith("原文") for s, p in calls)
        joint = [p for s, p in calls if s.startswith("回查")]
        assert len(joint) == 1 and all(
            x in joint[0]
            for x in ["Sample size 82", "Score | 65", "Validation", "=B1+1"]
        )
        calls.clear()
        assert run()["coverage"]["read"] == 4 and not calls
        c.post("/v1/runs/" + job + "/cancel", json={})
