"""The composer can send files or plain messages without per-request approval."""

import asyncio
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import runner
from app.db import DATA, db, dump, event, init, one, profile
from app.main import app


@pytest.fixture(scope="module")
def sender():
    init()
    creds = dict(line.split() for line in (DATA / "initial.txt").read_text().splitlines())
    with TestClient(app, headers={"X-Facutality": "1"}) as client:
        response = client.post("/v1/login", json={"name": "teacher", "password": creds["teacher"]})
        assert response.is_success
        with db(True) as c:
            course = one(c, "SELECT id FROM courses")["id"]
            cfg = {
                "protocol": "chat", "url": "https://provider.example/v1",
                "model": "test-model", "limit": 8192, "context": 65536,
            }
            mid = profile(c, course, "model", "external", cfg)
        sid = client.post("/v1/sessions", json={}).json()["id"]
        yield client, "/v1/sessions/" + sid, mid
        with db(True) as c:
            c.execute("DELETE FROM profiles WHERE id=?", (mid,))


def finish(j, result):
    with db(True) as c:
        c.execute("UPDATE jobs SET result=? WHERE id=?", (dump(result), j))
        event(c, j, "done", "完成")


def run(j):
    with db() as c:
        row = one(c, "SELECT * FROM jobs WHERE id=?", j)
    return asyncio.run(runner.process(row))


def test_text_turns_are_private_and_do_not_count_as_reports(sender, monkeypatch):
    client, path, mid = sender
    prompts = []

    async def answer(j, cfg, stage, prompt):
        prompts.append(prompt)
        assert cfg["model"] == "test-model"
        return {"text": "测试回复"}

    monkeypatch.setattr(runner.agent, "call", answer)
    assert client.post(path + "/messages", json={"question": "   "}).status_code == 422
    for question in ("准备哪些材料？", "支持什么格式？"):
        body = {"model_id": mid, "question": question}
        response = client.post(path + "/messages", json=body)
        assert response.status_code == 202
        assert client.post(path + "/messages", json=body).status_code == 409
        j = response.json()["id"]
        finish(j, run(j))
        assert client.post("/v1/submissions/preview", json={"job_id": j}).status_code == 409
    assert "准备哪些材料" in prompts[1] and "测试回复" in prompts[1]
    dialog, = client.get(path + "/reports").json()
    assert dialog["kind"] == "dialog" and len(dialog["messages"]) == 2
    assert dialog["messages"][0]["external"]
    session = next(s for s in client.get("/v1/sessions").json() if path.endswith(s["id"]))
    assert session["completed"] == session["rounds"] == 0


def test_default_full_and_explicit_quick(sender, monkeypatch):
    client, path, mid = sender
    library = client.get("/v1/library").json()
    skill = next(p["id"] for p in library["profiles"]
                 if p["kind"] == "skill" and p["spec"].get("scope", "all") == "all")
    files = {"files": ("test.csv", b"score\n2\n", "text/csv")}

    from app import sessions
    outgoing = []

    async def execute(job, cfg, plan):
        outgoing.append((job["id"], cfg["model"], plan["goal"],plan["depth"]))
        return {"autonomous":True}

    monkeypatch.setattr(sessions, "execute", execute)
    for fields, full in [
        ({}, True),
        ({"mode": "full", "goal": "重点核对样本量"}, True),
        ({"mode": "quick"}, False),
    ]:
        request = dict(headers={"Idempotency-Key": uuid4().hex}, files=files,
                       data={"model_id": mid, "skill_ids": [skill], **fields})
        response = client.post(path + "/batches", **request)
        assert response.status_code == 202
        j = response.json()["id"]
        assert client.post(path + "/batches", **request).json()["id"] == j
        status = "/v1/runs/" + j
        row = client.get(status).json()
        assert row["plan"]["depth"] is full
        assert row["plan"]["auto_start"] and row["plan"]["autonomous"]
        assert run(j)["autonomous"]
        assert outgoing[-1] == (j,"test-model",fields.get("goal",""),full)
        assert client.post(status + "/cancel", json={}).is_success


def test_switch_provider_for_followup(sender):
    client, path, mid = sender
    rev = client.get("/v1/workspace").json()["rev"]
    response = client.post(
        path + "/batches", headers={"Idempotency-Key": uuid4().hex},
        files={"files": ("test.csv", b"score\n2\n", "text/csv")},
    )
    j = response.json()["id"]
    finish(j, {"findings": []})
    body = {"model_id": mid, "revision": rev, "question": "请解释复算过程"}
    result = client.post("/v1/runs/" + j + "/questions", json=body)
    assert result.status_code == 202
    with db() as c:
        cfg = json.loads(one(c, "SELECT config FROM jobs WHERE id=?", result.json()["id"])["config"])
    assert cfg["model_id"] == mid
    finish(result.json()["id"], {"text": "OK"})
    assert client.delete(path).is_success
    assert client.get(path + "/reports").status_code == 404


def test_switch_api_then_skill_preserves_earlier_snapshots(sender):
    """One session, identical uploads. Change only one profile at a time."""
    from app.executors import ENGINES

    client, _, first = sender
    with db(True) as c:
        course = one(c, "SELECT id FROM courses")["id"]
        cfg = json.loads(one(c, "SELECT payload FROM profiles WHERE id=?", first)["payload"])
        second = profile(c, course, "model", "messages-demo", cfg | {"protocol": "messages"})
    skills = client.get("/v1/library").json()["profiles"]
    standard, focused = (
        next(p["id"] for p in skills if p["kind"] == "skill" and p["spec"]["scope"] == scope)
        for scope in ("all", "average")
    )
    sid = client.post("/v1/sessions", json={}).json()["id"]
    path = "/v1/sessions/" + sid
    snapshots = {}
    for mid, skill, engine, scope in [
        (first, standard, "codex", "all"),
        (second, standard, "claude", "all"),
        (second, focused, "claude", "average"),
    ]:
        response = client.post(
            path + "/batches", headers={"Idempotency-Key": uuid4().hex},
            files={"files": ("measurement.csv", b"score\n1\n2\n3\n", "text/csv")},
            data={"model_id": mid, "skill_ids": [skill], "mode": "quick"},
        )
        assert response.status_code == 202
        j = response.json()["id"]
        row = client.get("/v1/runs/" + j).json()
        assert (row["model_id"], row["skill_ids"]) == (mid, [skill])
        assert (ENGINES[row["mode"]], row["scope"]) == (engine, scope)
        finish(j, {"findings": [], "skill": row["skill"]})
        with db() as c:
            snapshots[j] = one(c, "SELECT config,result FROM jobs WHERE id=?", j)
            for old, expected in snapshots.items():
                assert one(c, "SELECT config,result FROM jobs WHERE id=?", old) == expected
    assert len(snapshots) == 3
    assert client.delete(path).is_success
    with db(True) as c:
        c.execute("DELETE FROM profiles WHERE id=?", (second,))


def test_owner_original_names_and_duplicate_files(sender):
    from urllib.parse import unquote

    client, _, mid = sender
    path = "/v1/sessions/" + client.post("/v1/sessions", json={}).json()["id"]
    name = "原始数据 (v2)_test.csv"
    data = [b"x,y\n1,2", b"x,y\n3,4"]
    response = client.post(
        path + "/batches",
        headers={"Idempotency-Key": uuid4().hex},
        data={"model_id": mid},
        files=[("files", (name, d, "text/csv")) for d in data],
    )
    assert response.status_code == 202, response.text
    j = response.json()["id"]
    item = next(r for r in client.get(path + "/reports").json() if r["id"] == j)
    assert [f["name"] for f in item["files"]] == [name, name]
    assert item["model_id"] == mid and item["display"] == "external"
    assert len({f["alias"] for f in item["files"]}) == 2
    for entry, content in zip(item["files"], data, strict=True):
        file = client.get("/v1/papers/" + j + "/" + entry["alias"])
        assert file.content == content
        assert name in unquote(file.headers["content-disposition"])
    finish(j, {})
