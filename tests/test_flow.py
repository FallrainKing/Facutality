"""Run in a disposable database with the real skill and configured local inference endpoint."""

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def env():
    tmp = os.environ["FAC_DATA"]
    from app.db import adduser, db, init, one
    from app.main import app

    init()
    creds = dict(
        i.split() for i in (Path(tmp) / "initial.txt").read_text().splitlines()
    )
    with db(True) as c:
        course = one(c, "select id from courses")["id"]
        adduser(c, "other", "another-student", "student", course)
    worker = subprocess.Popen([sys.executable, "-m", "app.runner"])

    def login(name, pw):
        client = TestClient(app, headers={"X-facutality": "1"})
        assert (
            client.post("/v1/login", json={"name": name, "password": pw}).status_code
            == 200
        )
        return client

    try:
        yield (
            login("teacher", creds["teacher"]),
            login("student", creds["student"]),
            login("other", "another-student"),
        )
    finally:
        worker.terminate()
        worker.wait(timeout=10)


def wait(c, j):
    for _ in range(400):
        x = c.get("/v1/runs/" + j).json()
        if x["state"] == "failed":
            pytest.fail(x["note"])
        if x["state"] == "done":
            return x["result"]
        time.sleep(0.3)
    pytest.fail("timed out")


def test_course(env):
    t, s, o = env
    assert s.get("/v1/settings").status_code == 403
    assert s.get("/v1/inbox").status_code == 403
    assert t.get("/v1/sessions").status_code == 403
    assert s.post("/v1/settings/preview", json={"version": 1}).status_code == 403
    cfg = t.get("/v1/settings").json()["draft"]
    cfg.pop("has_key")
    cfg["prompt"] = "请给出复核建议，不作动机判断。"
    saved = t.put("/v1/settings", json={"config": cfg, "version": 1})
    assert saved.status_code == 200, saved.text
    v = saved.json()["version"]
    assert (
        t.post(
            "/v1/settings/publish", json={"version": v, "test_id": "invalid"}
        ).status_code
        == 409
    )
    tid = t.post("/v1/settings/preview", json={"version": v}).json()["id"]
    report = wait(t, tid)
    assert report["interpretation"] and report["response_mode"] == "SSE"
    assert (
        t.post("/v1/settings/publish", json={"version": v, "test_id": tid}).json()[
            "rev"
        ]
        == 2
    )
    assert (
        t.post("/v1/settings/publish", json={"version": v, "test_id": tid}).status_code
        == 409
    )
    print("teacher published V2 after real canary")


def test_lifecycle(env):
    t, s, o = env
    from app.runner import FIXTURE

    sid = s.post("/v1/sessions", json={"name": "PRIVATE-SESSION"}).json()["id"]
    base = "/v1/sessions/" + sid
    assert o.get(base + "/reports").status_code == 404
    assert t.get(base + "/reports").status_code == 403
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (60, 85),
        "Our test used four equally weighted data sets. We report t(24) = 2.88, p = .95.",
    )
    pdf = ("files", ("PRIVATE-NAME.pdf", doc.tobytes(), "application/pdf"))
    csv = ("files", ("PRIVATE-DATA.csv", FIXTURE.encode(), "text/csv"))
    assert (
        s.post(
            base + "/batches",
            files=[pdf],
            data={"model": "test"},
            headers={"Idempotency-Key": uuid.uuid4().hex},
        ).status_code
        == 422
    )
    for batch in [[pdf], [csv], [pdf, csv]]:
        h = {"Idempotency-Key": uuid.uuid4().hex}
        resp = s.post(base + "/batches", files=batch, headers=h)
        assert resp.status_code == 202, resp.text
        j = resp.json()["id"]
        assert s.post(base + "/batches", files=batch, headers=h).json()["id"] == j
        assert t.get("/v1/runs/" + j).status_code == 404
        assert o.get("/v1/runs/" + j + "/events").status_code == 404
        result = wait(s, j)
        print(
            result["scope"],
            result["counts"],
            result["warnings"],
            result.get("response_mode"),
        )
        assert result["interpretation"]
        assert "PRIVATE-" not in json.dumps(result)
        if csv in batch:
            assert any(
                f["code"] == "average" and "86" in f["observation"]
                for f in result["findings"]
            )
        assert t.get("/v1/inbox").json() == []
    assert len(s.get(base + "/reports").json()) == 3
    assert o.post("/v1/submissions/preview", json={"job_id": j}).status_code == 404
    p = s.post("/v1/submissions/preview", json={"job_id": j}).json()
    body = {"job_id": j, "digest": p["digest"]}
    assert s.post("/v1/submissions", json=body | {"digest": "stale"}).status_code == 409
    submit = lambda: s.post("/v1/submissions", json=body).json()["id"]
    sub = submit()
    assert s.delete("/v1/submissions/" + sub).status_code == 200
    assert t.get("/v1/inbox").json() == []
    sub = submit()
    assert submit() == sub
    assert len(t.get("/v1/inbox").json()) == 1
    api = "/v1/submissions/" + sub
    got = t.post(api + "/open").json()
    assert got["report"] == p["report"]
    assert s.delete(api).status_code == 409
    assert o.post(api + "/open").status_code == 403
    q = t.post(api + "/questions", json={"question": "均值差异应如何复核？"}).json()[
        "id"
    ]
    assert wait(t, q)["text"]
    assert (
        t.post(
            api + "/reviews", json={"state": "需补证", "feedback": "请提供汇总公式"}
        ).status_code
        == 200
    )
    r = s.get(base + "/reports").json()[-1]
    assert r["feedback"] == "请提供汇总公式" and "questions" not in r
    activity = s.get("/v1/sessions").json()[0]
    assert activity["replies"] == 1 and activity["review"] == "需补证"
    assert t.get("/v1/inbox").json()[0]["edition"] == 1
    assert got["previous"] is None
    finding = next(f for f in got["report"]["findings"] if f["code"] == "average")
    assert finding["comparison"] == {"recomputed": 86, "reported": 87.5}
    # A private round does not increment the teacher's submission number.
    resp = s.post(
        base + "/batches", files=[csv], headers={"Idempotency-Key": uuid.uuid4().hex}
    )
    j = resp.json()["id"]
    wait(s, j)
    preview = s.post("/v1/submissions/preview", json={"job_id": j}).json()
    body = {"job_id": j, "digest": preview["digest"]}
    second = submit()
    latest = t.get("/v1/inbox").json()[0]
    assert latest["edition"] == 2 and latest["series_id"] == sub
    assert sid not in json.dumps(latest) and "PRIVATE" not in json.dumps(latest)
    second_report = t.post("/v1/submissions/" + second + "/open").json()
    assert second_report["previous"]["feedback"] == "请提供汇总公式"
    assert second_report["previous"]["findings"] == len(got["report"]["findings"])
    print(
        "private -> preview -> retract -> submit -> teacher read -> question -> feedback OK"
    )


def test_offline_and_fallback(env, monkeypatch):
    import asyncio

    from app import runner
    from app.db import DATA, db, dump, one
    from app.gateway import GatewayError

    with db() as c:
        cfg = json.loads(one(c, "SELECT draft FROM courses")["draft"])

    async def broken(cfg, body):
        assert "PRIVATE" not in body and "87.5" not in body and "Test," not in body
        raise GatewayError("timeout", "test timeout")

    monkeypatch.setattr(runner, "complete", broken)

    async def check(mode):
        ident = uuid.uuid4().hex
        folder = DATA / "runs" / ident / "in"
        folder.mkdir(parents=True)
        (folder / "01.csv").write_text(runner.FIXTURE)
        payload = dict(
            id=ident,
            kind="audit",
            config=dump(cfg | {"protocol": mode}),
            files=dump([dict(alias="01.csv", name="PRIVATE.csv")]),
        )
        monkeypatch.setattr(runner, "step", lambda *a: None)
        r = await runner.process(payload)
        assert r["findings"][0]["code"] == "average"
        assert r["partial"] == (mode != "offline")
        assert "PRIVATE" not in dump(r)

    asyncio.run(check("chat"))
    asyncio.run(check("offline"))
