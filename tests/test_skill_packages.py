"""Package boundaries, admin visibility, attachment persistence and round trips."""

import io
import json
import stat
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.db import DATA, db, init, one
from app.main import app


@pytest.fixture(scope="module")
def clients():
    init()
    creds = dict(
        line.split() for line in (DATA / "initial.txt").read_text().splitlines()
    )
    users = []
    for name in ("teacher", "student"):
        c = TestClient(app, headers={"X-Facutality": "1"})
        assert c.post(
            "/v1/login", json={"name": name, "password": creds[name]}
        ).is_success
        users.append(c)
    yield users
    for c in users:
        c.close()


def archive(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, body in files.items():
            z.writestr(path, body)
    return out.getvalue()


def upload(client, payload, names=(), filename="tools.zip"):
    data = {}
    if names:
        data["selection"] = json.dumps(
            {"items": [dict(index=i, name=name) for i, name in enumerate(names)]}
        )
    return client.post(
        "/v1/skills/packages", files={"files": (filename, payload)}, data=data
    )


def export(client, *ids):
    return client.post("/v1/skills/export", json={"ids": ids})


def unpack(res):
    assert res.status_code == 200, res.text[:120]
    return zipfile.ZipFile(io.BytesIO(res.content))


def test_zip_lifecycle(clients):
    admin, member = clients
    script = zipfile.ZipInfo("bundle/scripts/run.py")
    script.external_attr = (stat.S_IFREG | 0o755) << 16
    md = '---\r\nname: "数据复算"\r\ndescription: 读取表格\r\n---\r\n核对表 2。\r\n'.encode()
    data = archive(
        {
            "bundle/skill.md": md,
            script: b"raise RuntimeError('must never run')",
            "bundle/assets/raw.bin": b"\x00\xff",
            "bundle/refs/README.md": b"inner",
            "bundle/.facutality.json": '{"rounds":5,"disabled_tools":["read_page"]}',
            "sibling/SKILL.md": "second instruction",
            "sibling/scripts/check.py": "sibling-secret",
            "__MACOSX/x/SKILL.md": "ignored",
            "outside.txt": "outside",
        }
    )
    assert upload(member, data).status_code == 403
    preview = upload(admin, data).json()["items"]
    assert [p["name"] for p in preview] == ["数据复算", "sibling"]
    assert preview[0]["spec"]["prompt"] == "核对表 2。"
    assert len(preview[0]["attachments"]) == 3
    ids = upload(admin, data, ["数据复算", "sibling"]).json()["ids"]
    pid = ids[0]
    assert export(member, pid).status_code == 403
    assert pid not in member.get("/v1/workspace").text
    packet = unpack(export(admin, pid))
    assert packet.read("SKILL.md") == md
    assert packet.read("assets/raw.bin") == b"\x00\xff"
    assert packet.getinfo("scripts/run.py").external_attr >> 16 & 0o777 == 0o755
    assert set(packet.namelist()) == {
        "SKILL.md",
        "scripts/run.py",
        "refs/README.md",
        "assets/raw.bin",
        ".facutality.json",
    }
    batch = export(admin, *ids)
    reloaded = upload(admin, batch.content).json()["items"]
    assert [p["spec"] for p in preview] == [p["spec"] for p in reloaded]
    assert [p["name"] for p in reloaded] == ["数据复算", "sibling"]
    edited = {
        "source": pid,
        "name": "复制版",
        "spec": preview[0]["spec"] | {"prompt": "新版指令"},
    }
    copied = admin.post("/v1/library", json=edited).json()["id"]
    edited["name"] = "编辑版"
    new = admin.put("/v1/library/" + pid, json=edited).json()["id"]
    assert export(admin, pid).status_code == 404
    for sid, name in [(new, "编辑版"), (copied, "复制版")]:
        packet = unpack(export(admin, sid))
        text = packet.read("SKILL.md").decode()
        assert "新版指令" in text and name in text and "description: 读取表格" in text
        assert packet.read("scripts/run.py").startswith(b"raise RuntimeError")
        assert admin.delete("/v1/library/" + sid).is_success
    with db() as c:
        assert not one(
            c, "SELECT 1 FROM skill_files WHERE profile IN (?,?,?)", pid, new, copied
        )


def test_existing_and_loose_files(clients):
    admin, _ = clients
    profiles = admin.get("/v1/library").json()["profiles"]
    model = next(p for p in profiles if p["kind"] == "model")
    assert export(admin, model["id"]).status_code == 404
    existing = next(p for p in profiles if p["kind"] == "skill")
    packet = export(admin, existing["id"])
    assert (
        upload(admin, packet.content).json()["items"][0]["spec"]["prompt"]
        == existing["spec"]["prompt"]
    )
    for name, raw in [
        ("a.md", "body"),
        ("b.txt", "body"),
        ("c.json", '{"prompt":"body"}'),
    ]:
        assert (
            upload(admin, raw, filename=name).json()["items"][0]["spec"]["prompt"]
            == "body"
        )


def test_invalid_zip(clients):
    admin, _ = clients
    link = zipfile.ZipInfo("scripts/link")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    for bad in [
        b"bad zip",
        archive({"readme.md": "missing"}),
        archive({"SKILL.md": "x", "scripts/../../outside": "bad"}),
        archive({"SKILL.md": "x", link: "target"}),
        archive({"SKILL.md": "x", "skill.MD": "duplicate"}),
        archive({"SKILL.md": " "}),
        archive({"SKILL.md": b"\xff"}),
        archive({"SKILL.md": "x", ".facutality.json": '{"key":"private"}'}),
        archive({f"{i}/skill.md": "x" for i in range(21)}),
    ]:
        assert upload(admin, bad, ["should-not-save"]).status_code == 422
    assert "should-not-save" not in admin.get("/v1/library").text


def test_nested_skill_is_independent(clients):
    admin, _ = clients
    data = archive(
        {
            "./": "",
            "./SKILL.md": "parent",
            "./scripts/parent.py": "# parent",
            "./child/SKILL.md": "child",
            "./child/scripts/child.py": "# child",
        }
    )
    preview = upload(admin, data).json()["items"]
    files = {p["spec"]["prompt"]: p["attachments"] for p in preview}
    assert files == {"parent": ["scripts/parent.py"], "child": ["scripts/child.py"]}
    assert (
        upload(
            admin, archive({"SKILL.md": "a", "file": "b", "file/x": "x"})
        ).status_code
        == 422
    )


def test_execution_isolation_and_freeze(clients):
    import asyncio
    from app import runtime
    from app.db import event, dump

    admin, member = clients
    script = """import os,sys
from pathlib import Path
assert not Path('/input/01.pdf').exists()
assert not Path('/var/fac.db').exists()
assert 'FAC_DATA' not in os.environ
assert not os.access('/skill',os.W_OK)
assert sys.argv[1] in ('--doctor','--self-test')
print('ok')
"""
    raw = archive({"SKILL.md": "test", "scripts/check.py": script})
    pid = upload(admin, raw, ["test"]).json()["ids"][0]
    doctor = "/v1/library/doctor/" + pid
    enable = "/v1/library/enable/" + pid
    assert member.post(doctor, json={}).status_code == 403
    assert member.post(enable, json={}).status_code == 403
    assert admin.post(enable + "?test=bad", json={}).status_code == 409
    j = admin.post(doctor, json={}).json()["id"]
    (pkg,) = runtime.packages(j)
    assert not pkg["enabled"]
    result = asyncio.run(runtime.doctor(j))
    assert result["logs"] == ["ok\n", "ok\n"]
    with db(True) as c:
        event(c, j, "done", "ok")
        c.execute("update jobs set result=? where id=?", (dump(result), j))
    assert admin.post(enable + "?test=" + j, json={}).is_success
    j2 = admin.post(doctor, json={}).json()["id"]
    (pkg2,) = runtime.packages(j2)
    assert pkg2["enabled"]
    with db(True) as c:
        event(c, j2, "cancelled", "end")
    assert admin.delete("/v1/library/" + pid).is_success
    assert runtime.files_for(pkg2)["scripts/check.py"] == script.encode()
    assert member.get("/v1/runs/" + j + "/artifacts").status_code == 404


def test_invalid_rule_and_untrusted_parameters():
    from app.runtime import params, coverage_rows

    with pytest.raises(ValueError):
        params(
            {"tool": "extract_pdf", "file": "../01.pdf", "pages": [1]},
            {"01.pdf": [{}]},
            {},
        )
    with pytest.raises(ValueError):
        params({"tool": "setup_env"}, {}, {})
    rows = coverage_rows(
        [["N01", "mean"]], {"N01": ["已核验", "原文99", "unsupported"]}, {}
    )
    assert rows[0]["state"] == "未执行"


def test_large_context_validation(clients):
    admin, _ = clients
    m = next(
        r for r in admin.get("/v1/library").json()["profiles"] if r["kind"] == "model"
    )
    body = dict(name="budget", spec=m["spec"] | dict(context=1000000, limit=10000000))
    assert admin.post("/v1/library", json=body).status_code == 422
    body["spec"].update(limit=250000)
    response = admin.post("/v1/library", json=body)
    assert response.is_success
    assert admin.delete("/v1/library/" + response.json()["id"]).is_success


def test_receipts_owner_only(clients):
    from app.db import event, job
    from app.investigate import trace
    import csv

    admin, member = clients
    with db(True) as c:
        j = job(c, admin.get("/v1/me").json()["id"], "probe", {}, 0)
        event(c, j, "done", "ok")
    trace(j, "probe · 发送", call_id="12", requested="example")
    trace(
        j, "probe · 完成", call_id="12", request_id="r3", input_tokens=42, reply_chars=5
    )
    url = "/v1/runs/" + j + "/receipts"
    assert member.get(url).status_code == 404
    (row,) = csv.DictReader(io.StringIO(admin.get(url).content.decode("utf-8-sig")))
    assert (row["input_tokens"], row["request_id"], row["state"]) == (
        "42",
        "r3",
        "success",
    )


def test_evidence_keys_are_bounded():
    from app.runtime import coverage_rows

    rows = [["N01", "mean"]]
    keys = {"K0001": {}}
    assert (
        coverage_rows(rows, {"N01": ["部分核验", "[K0001], K0002", "some"]}, keys)[0][
            "unit"
        ]
        == "K0001"
    )
    assert (
        coverage_rows(rows, {"N01": ["已核验", "K00010", "some"]}, keys)[0]["state"]
        == "未执行"
    )


def test_recover_individual_rule_lines():
    from app.runtime import line_decisions

    values = line_decisions(
        "| N01 | 部分核验 | K0011 | 对照原文 |\nbroken\nN02|未执行|无|缺数据\nX01|已核验|K0004|ignored",
        {"N01", "N02"},
    )
    assert values == {
        "N01": ["部分核验", "K0011", "对照原文"],
        "N02": ["未执行", "无", "缺数据"],
    }
