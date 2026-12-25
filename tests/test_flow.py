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
        adduser(c, "other", "another-student", "user", course)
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
        if x["state"] in ("planned", "clarify"):
            payload = (
                {"action": "confirm"}
                if x["state"] == "planned"
                else {"action": "answer", "basis": "equal"}
            )
            assert c.post("/v1/runs/" + j + "/action", json=payload).status_code == 200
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
    assert t.get("/v1/sessions").status_code == 200
    assert s.post("/v1/settings/preview", json={"version": 1}).status_code == 403
    cfg = t.get("/v1/settings").json()["draft"]
    cfg.pop("has_key")
    cfg.update(
        url="http://127.0.0.1:18611/v1",
        model=os.getenv("FAC_TEST_MODEL", "local-model"),
        protocol="chat" if os.getenv("FAC_TEST_MODEL") else "offline",
        no_thinking=False,
        context=24576,
    )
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
    if cfg["protocol"]=="offline":
        assert report["findings"][0]["code"]=="average"
    else:
        assert report["autonomous"] and report["formal"] and report["session_tools"]
        assert report["turns"]>=2 and "input/sample.csv" in report["access"]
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
    print("Published V2",cfg["protocol"])


def select_offline(t):
    # Fixed numerical expectations exercise only the explicitly offline calculator.
    if t.get("/v1/workspace").json()["mode"]=="offline":return
    lib=t.get("/v1/library").json()
    pair=dict(model_id=next(x["id"] for x in lib["profiles"] if x["kind"]=="model" and x["spec"]["protocol"]=="offline"),
              skill_id=next(x["id"] for x in lib["profiles"] if x["kind"]=="skill"),version=lib["version"])
    wait(t,t.post("/v1/library/test",json=pair).json()["id"])
    assert t.post("/v1/library/activate",json=pair).is_success


def test_lifecycle(env):
    t, s, o = env
    from app.runner import FIXTURE
    select_offline(t)

    sid = s.post("/v1/sessions", json={"name": "PRIVATE-SESSION"}).json()["id"]
    base = "/v1/sessions/" + sid
    assert o.get(base + "/reports").status_code == 404
    assert t.get(base + "/reports").status_code == 404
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
        resp = s.post(base + "/batches", files=batch, headers=h, data={"mode": "quick"})
        assert resp.status_code == 202, resp.text
        j = resp.json()["id"]
        assert s.post(base + "/batches", files=batch, headers=h, data={"mode": "quick"}).json()["id"] == j
        assert t.get("/v1/runs/" + j).status_code == 404
        assert o.get("/v1/runs/" + j + "/events").status_code == 404
        result = wait(s, j)
        print(
            result["scope"],
            result["counts"],
            result["warnings"],
            result.get("response_mode"),
        )
        assert result["review_mode"]=="仅脚本检查"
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
        base + "/batches", files=[csv], data={"mode": "quick"}, headers={"Idempotency-Key": uuid.uuid4().hex}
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


def test_explicit_offline_and_no_silent_fallback(env, monkeypatch):
    import asyncio

    from app import runner
    from app.db import DATA, db, dump, one
    from app.gateway import GatewayError

    with db() as c:
        cfg = json.loads(one(c, "SELECT draft FROM courses")["draft"])

    from app import sessions
    async def broken(job, cfg, plan):
        assert cfg["protocol"]=="chat"
        raise GatewayError("timeout", "test timeout")

    monkeypatch.setattr(sessions, "execute", broken)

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

    with pytest.raises(GatewayError, match="test timeout"):
        asyncio.run(check("chat"))
    asyncio.run(check("offline"))


def test_profiles_and_permissions(env):
    t, s, o = env
    assert s.get("/v1/library").status_code == 403
    library = t.get("/v1/library").json()
    l = library["profiles"]
    assert all("key" not in p["spec"] for p in l)
    model = next(x for x in l if x["kind"] == "model")
    skill = next(x for x in l if x["kind"] == "skill")
    extra = dict(
        name="Long context", spec=model["spec"] | dict(limit=32768, context=65536)
    )
    assert s.post("/v1/library", json=extra).status_code == 403
    m = t.post("/v1/library", json=extra).json()["id"]
    pair = dict(version=library["version"], model_id=m, skill_id=skill["id"])
    assert t.post("/v1/library/activate", json=pair).status_code == 409
    third = dict(
        name="API",
        spec=model["spec"] | dict(url="https://example.com/v1"),
        key="example-key",
    )
    mid = t.post("/v1/library", json=third).json()["id"]
    assert "example-key" not in t.get("/v1/library").text
    third.update(source=mid, key="")
    mid = t.put("/v1/library/" + mid, json=third).json()["id"]
    row = next(p for p in t.get("/v1/library").json()["profiles"] if p["id"] == mid)
    assert row["has_key"] and "key" not in row["spec"]
    third["source"] = mid
    third["spec"]["url"] = "https://other.example.com/v1"
    assert t.post("/v1/library", json=third).status_code == 422
    member = o.get("/v1/me").json()
    assert (
        t.patch(
            "/v1/members/" + t.get("/v1/me").json()["id"],
            json=dict(role="user", disabled=False),
        ).status_code
        == 409
    )
    assert (
        t.patch(
            "/v1/members/" + member["id"], json=dict(role="user", disabled=True)
        ).status_code
        == 200
    )
    assert o.get("/v1/me").status_code == 401


def test_agent(env):
    from app.runner import FIXTURE

    t, s, o = env

    select_offline(t)

    def until(path, expected):
        for _ in range(350):
            r = t.get(path).json()
            if r["state"] == expected:
                return r
            assert r["state"] != "failed", r["note"]
            time.sleep(0.2)
        pytest.fail("timeout")

    sid = t.post("/v1/sessions", json={}).json()["id"]
    p = "/v1/sessions/" + sid
    f = {"files": ("private.csv", FIXTURE.encode(), "text/csv")}
    h = {"Idempotency-Key": uuid.uuid4().hex}
    assert (
        t.post(p + "/batches", headers=h, files=f, data={"revision": -1}).status_code
        == 409
    )
    run = t.post(
        p + "/batches", headers=h, files=f, data={"mode": "quick", "goal": "仅核查均值"}
    ).json()["id"]
    path = "/v1/runs/" + run

    def act(action, **kw):
        return t.post(path + "/action", json=dict(action=action, **kw))

    assert until(path, "planned")["plan"]["focus"] == "average"
    assert s.post(path + "/action", json={"action": "confirm"}).status_code == 404
    assert act("pause").status_code == 200
    assert act("confirm").status_code == 409
    assert act("resume").status_code == 200
    assert act("revise", goal="请核对加权均值", focus="average").status_code == 200
    assert until(path, "planned")["plan"]["history"]
    assert act("confirm").status_code == 200
    assert until(path, "clarify")["plan"]["n"] == 4
    assert act("answer", basis="weighted", weights=[1, 1]).status_code == 422
    assert act("answer", basis="weighted", weights=[1, 5, 1, 1]).status_code == 200
    result = until(path, "done")["result"]
    assert result["findings"][0]["weighted"] == 87
    assert "private.csv" not in str(result)
    assert t.post("/v1/submissions/preview", json={"job_id": run}).status_code == 422
    lib = t.get("/v1/library").json()
    pair = dict(
        model_id=lib["profiles"][1]["id"],
        skill_id=lib["profiles"][2]["id"],
        version=lib["version"],
    )
    wait(t, t.post("/v1/library/test", json=pair).json()["id"])
    assert t.post("/v1/library/activate", json=pair).status_code == 200
    assert t.post("/v1/library/activate", json=pair).status_code == 409
    assert t.get("/v1/workspace").json()["mode"] == "offline"
    q = t.post(path + "/questions", json={"question": "均值如何复算？"}).json()["id"]
    answer = wait(t, q)
    assert "÷" in answer["text"] and "离线模式" in answer["text"]
    assert t.get(p + "/reports").json()[0]["messages"][0]["result"] == answer


def test_passwords_and_audit_log(env):
    t, s, _ = env
    name = "reset-separate"
    assert s.post("/v1/members", json={"name": name}).status_code == 403
    first = t.post("/v1/members", json={"name": name}).json()
    members = t.get("/v1/library").json()["members"]
    user = next(x for x in members if x["name"] == name)
    assert user["created"]
    path = "/v1/members/" + user["id"] + "/reset"
    assert (
        t.post(
            "/v1/members/" + t.get("/v1/me").json()["id"] + "/reset", json={}
        ).status_code
        == 409
    )
    assert s.post(path, json={}).status_code == 403
    second = t.post(path, json={}).json()
    data = dict(password="replace-this-password", token=second["token"])
    assert s.post("/v1/reset", json=data | {"token": first["token"]}).status_code == 400
    assert s.post("/v1/reset", json=data).status_code == 200
    assert s.post("/v1/reset", json=data).status_code == 400
    from app.main import app

    x = TestClient(app, headers={"X-Facutality": "1"})
    assert (
        x.post("/v1/login", json=dict(name=name, password=data["password"])).status_code
        == 200
    )
    third = t.post(path, json={}).json()
    assert x.get("/v1/me").status_code == 200
    assert x.post("/v1/reset", json=data | {"token": third["token"]}).status_code == 200
    assert x.get("/v1/me").status_code == 401
    assert second["token"] not in t.get("/v1/library").text


def test_grants(env):
    t, s, o = env
    # Running this test alone must not require a network model or another test's state.
    if t.get("/v1/workspace").json()["mode"] != "offline":
        lib = t.get("/v1/library").json()
        pair = dict(
            model_id=next(x["id"] for x in lib["profiles"] if x["kind"]=="model" and x["spec"]["protocol"]=="offline"),
            skill_id=next(x["id"] for x in lib["profiles"] if x["kind"]=="skill"),
            version=lib["version"],
        )
        wait(t, t.post("/v1/library/test", json=pair).json()["id"])
        assert t.post("/v1/library/activate", json=pair).status_code == 200
    doc = pymupdf.open()
    doc.new_page().insert_text((30, 30), "A real PDF for testing file access and notes")
    sid = s.post("/v1/sessions", json={"name": "private"}).json()["id"]
    j = s.post(
        "/v1/sessions/" + sid + "/batches",
        files={"files": ("private.pdf", doc.tobytes(), "application/pdf")},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    ).json()["id"]
    wait(s, j)
    path = "/v1/papers/" + j + "/01.pdf"
    assert t.get(path).status_code == 404
    assert "private.pdf" in s.get(path).headers["content-disposition"]
    assert s.get(path).content == doc.tobytes() or s.get(path).content.startswith(
        b"%PDF"
    )
    body = {"job_id": j}

    def preview(body):
        return s.post("/v1/submissions/preview", json=body).json()["digest"]

    d = preview(body)
    assert (
        s.post("/v1/submissions", json=body | dict(pdf=True, digest=d)).status_code
        == 409
    )
    sub = s.post("/v1/submissions", json=body | dict(digest=d)).json()["id"]
    shared = path + "?submission=" + sub
    api = "/v1/submissions/" + sub
    assert t.get(shared).status_code == 403
    assert t.post(api + "/open", json={}).json()["files"] == []
    assert t.get(shared).status_code == 404
    assert s.post(api + "/grant", json={"pdf": True}).status_code == 200
    assert t.get(shared).content.startswith(b"%PDF")
    assert "private.pdf" not in t.get(shared).headers["content-disposition"]
    assert (
        t.get(path.replace("01.pdf", "02.pdf") + "?submission=" + sub).status_code
        == 404
    )
    note = dict(page=1, rects=[[0.1, 0.1, 0.1, 0.1]], content="private-note")
    assert s.post(path + "/notes", json=note).status_code == 200
    notes = path + "/notes?submission=" + sub
    assert t.get(notes).json() == []
    assert t.post(notes, json=note | dict(content="feedback")).status_code == 200
    assert len(s.get(path + "/notes").json()) == 2
    assert len(t.get(notes).json()) == 1
    assert s.delete("/v1/notes/" + t.get(notes).json()[0]["id"]).status_code == 403
    # Deleting a private view must not destroy the administrator's snapshot.
    assert t.delete("/v1/sessions/" + sid).status_code == 404
    assert s.delete("/v1/sessions/" + sid).json() == {"retained": 1}
    assert s.get(path).status_code == 404
    assert s.get("/v1/runs/" + j).status_code == 404
    assert s.get("/v1/sessions/" + sid + "/reports").status_code == 404
    assert t.get(shared).content.startswith(b"%PDF")
    assert "private.pdf" not in t.get(shared).headers["content-disposition"]
    assert len(t.get(notes).json()) == 1
    assert t.post(api + "/open", json={}).json()["report"]


def test_composer_and_delete(env):
    from app.db import db, one, DATA

    t, s, _ = env
    original = s.get("/v1/workspace").json()
    library = t.get("/v1/library").json()
    spec = next(p["spec"] for p in library["profiles"] if p["kind"] == "skill")
    offline = next(
        p
        for p in library["profiles"]
        if p["kind"] == "model" and p["spec"]["protocol"] == "offline"
    )
    items = [
        dict(name=x, spec=spec | dict(prompt="unique-" + x, scope="all"))
        for x in ("One", "Two")
    ]
    assert s.post("/v1/skills/import", json=dict(items=items)).status_code == 403
    imported = t.post("/v1/skills/import", json=dict(items=items)).json()["ids"]
    sid = s.post("/v1/sessions", json={}).json()["id"]
    path = "/v1/sessions/" + sid

    def batch(ids):
        return s.post(
            path + "/batches",
            headers={"Idempotency-Key": uuid.uuid4().hex},
            files={"files": ("sample.csv", b"a,b\n1,2\n", "text/csv")},
            data={"model_id": offline["id"], "skill_ids": ids},
        )

    assert batch(imported).status_code == 403
    for pid in imported + [offline["id"]]:
        assert (
            t.patch(
                "/v1/library/" + pid + "/visibility", json={"shared": True}
            ).status_code
            == 200
        )
    assert "unique-" not in s.get("/v1/workspace").text
    assert batch([imported[0]] * 2).status_code == 422
    j = batch(imported).json()["id"]
    assert s.delete(path).status_code == 409
    wait(s, j)
    with db() as c:
        cfg = json.loads(one(c, "select config from jobs where id=?", j)["config"])
        assert all(x["spec"]["prompt"] in cfg["prompt"] for x in items)
    assert cfg["protocol"] == "offline"
    assert original["rev"] == s.get("/v1/workspace").json()["rev"]
    url = "/v1/library/" + imported[0]
    assert s.delete(url).status_code == 403
    assert s.put(url, json=items[0]).status_code == 403
    updated = t.put(url, json=items[0] | dict(name="Renamed")).json()["id"]
    assert updated != imported[0] and batch(imported).status_code == 403
    assert t.delete("/v1/library/" + updated).status_code == 200
    assert s.get("/v1/runs/" + j).json()["skill"] == "One + Two"
    question = dict(
        question="核对",
        model_id=offline["id"],
        skill_ids=[imported[1]],
        revision=original["rev"],
    )
    q = s.post("/v1/runs/" + j + "/questions", json=question).json()["id"]
    wait(s, q)
    assert s.get("/v1/runs/" + j).json()["messages"][0]["skill"] == "Two"
    assert s.delete(path).json() == dict(retained=0)
    assert not (DATA / "runs" / j).exists()
    assert s.get("/v1/runs/" + q).status_code == 404
    assert s.delete(path).status_code == 404
    with db() as c:
        assert not c.execute("pragma foreign_key_check").fetchall()


def test_active_profile_guard_and_visibility(env):
    t, s, _ = env
    lib = t.get("/v1/library").json()
    cfg = next(
        p
        for p in lib["profiles"]
        if p["kind"] == "model" and p["spec"]["protocol"] == "offline"
    )
    skill = next(p for p in lib["profiles"] if p["kind"] == "skill")
    pair = dict(model_id=cfg["id"], skill_id=skill["id"], version=lib["version"])
    wait(t, t.post("/v1/library/test", json=pair).json()["id"])
    assert t.post("/v1/library/activate", json=pair).status_code == 200
    assert t.delete("/v1/library/" + skill["id"]).status_code == 409
    assert t.delete("/v1/library/" + cfg["id"]).status_code == 409
    choice = s.get("/v1/workspace").json()
    assert choice["mode"] == "offline" and skill["id"] in choice["skill_ids"]
    assert all("key" not in p and "url" not in p for p in choice["options"])
    model = next(
        p
        for p in lib["profiles"]
        if p["kind"] == "model" and p["spec"]["protocol"] == "chat"
    )
    new = dict(
        name="example",
        spec=model["spec"] | dict(url="https://provider.example/v1"),
        key="placeholder",
    )
    mid = t.post("/v1/library", json=new).json()["id"]
    assert (
        t.patch("/v1/library/" + mid + "/visibility", json={"shared": True}).status_code
        == 409
    )
    updated = t.put(
        "/v1/library/" + mid, json=new | dict(key="", name="example2")
    ).json()["id"]
    assert (
        t.put(
            "/v1/library/" + updated,
            json=new
            | dict(key="", spec=new["spec"] | dict(url="https://another.example/v1")),
        ).status_code
        == 422
    )
    assert t.delete("/v1/library/" + updated).status_code == 200


def test_pdf_permissions_and_snapshot(env):
    from app.db import db, job, uid
    t, s, _ = env
    user = s.get("/v1/me").json()["id"]
    teacher = t.get("/v1/me").json()["id"]
    sub = uid()
    with db(True) as c:
        j = job(c, user, "audit", {}, 1)
        c.execute("UPDATE jobs SET state='done',result=? WHERE id=?",
                  (json.dumps({"formal": "# 论文审查\n\nPrivateVersion", "validated": True}), j))
        c.execute("INSERT INTO submissions(id,job,teacher,report,ts) VALUES(?,?,?,?,1)",
                  (sub, j, teacher, json.dumps({"interpretation": "SharedSnapshot"})))
    path = "/v1/runs/" + j + "/report.pdf"
    shared = "/v1/submissions/" + sub + "/report.pdf"
    assert TestClient(t.app).get(path).status_code == 401
    assert t.get(path).status_code == 404
    assert s.get(shared).status_code == 403
    assert t.get(shared).status_code == 409
    with db(True) as c:
        c.execute("UPDATE submissions SET opened=1 WHERE id=?", (sub,))
    for client, url, expected, hidden in [(s, path, "PrivateVersion", "SharedSnapshot"),
                                           (t, shared, "SharedSnapshot", "PrivateVersion")]:
        response = client.get(url)
        assert response.headers["content-type"] == "application/pdf"
        with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
            text = "".join(p.get_text() for p in pdf)
            assert expected in text and hidden not in text
