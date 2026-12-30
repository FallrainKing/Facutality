"""Run offline by default. --mysql requires an isolated, disposable test database."""

import base64
import json
import sys
from contextlib import nullcontext
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

import contracts
import skill_packages as packages


def package(entries):
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for path, data in entries.items():
            archive.writestr(path, data)
    return buffer.getvalue()


def envelope(original, sha=None):
    return package(
        {
            "original.zip": original,
            "factuality-adapter.json": json.dumps(
                {
                    "version": "2.0",
                    "name": "test-wrapper",
                    "sha256": sha or sha256(original).hexdigest(),
                }
            ),
        }
    )


def collection():
    files = {}
    for n in range(25):
        name = f"fixture{n}"
        files[f"{name}/SKILL.md"] = name
        files[f"{name}/factuality.json"] = json.dumps(
            dict(
                skill_id=name,
                version="1.0",
                mode="model",
                plan=[
                    dict(check_id=f"{name}.item{x}", label=f"item{x}", required=True)
                    for x in range(250 if n == 0 else 10)
                ],
            )
        )
    return package(files)


def sample():
    # Placeholder files only. These tests do not execute uploaded code.
    return package(
        {
            "demo/SKILL.md": "name: demo",
            "demo/helpers/check.R": "",
            "demo/run-anything.sh": "",
            "demo/examples/table.json": "{}",
        }
    )


def test_private_collection():
    # A native root, a nested native Skill and an ordinary sibling. Prefix-only
    # selection would include private files in the root entry's download.
    root = {
        "SKILL.md": "name: parent",
        "helpers/check.R": "# parent script",
        "run-anything.sh": "# parent adapter",
        "examples/table.json": "{}",
        "docs/说明.txt": "parent notes",
    }
    nested = {"private/" + k: v for k, v in root.items()}
    nested["private/SKILL.md"] = "name: nested"
    nested["private/assets/input.bin"] = bytes(range(256))
    ordinary = {
        "normal/skill.md": "name: ordinary",
        "normal/context.txt": "ordinary notes",
    }
    entries = {"parent": root, "nested": nested, "ordinary": ordinary}
    raw = package(root | nested | ordinary)
    parent_sha = sha256(raw).hexdigest()
    with TemporaryDirectory() as tmp, patch.object(packages, "STORE", Path(tmp)):
        for bad in (envelope(raw), package(root | {"other/SKILL.md": ""})):
            try:
                packages.unpack(bad)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid collection accepted")
        assert not list(Path(tmp).iterdir())

        records = dict(packages.unpack(raw))
        assert records.keys() == entries.keys()
        assert len(list(Path(tmp).iterdir())) == len(records)
        assert not packages._path(parent_sha).exists()
        for name, data in records.items():
            path = packages.download_path(data, "original")
            spec = data["package"]
            assert path.stem == spec["sha256"] == sha256(path.read_bytes()).hexdigest()
            assert spec["single"] and spec["files"] == len(entries[name])
            with ZipFile(path) as archive:
                assert set(archive.namelist()) == set(entries[name])
                for member, contents in entries[name].items():
                    raw_file = (
                        contents if isinstance(contents, bytes) else contents.encode()
                    )
                    assert archive.read(member) == raw_file
            assert packages.unpack(path.read_bytes()) == [(name, data)]
        assert dict(packages.unpack(raw)) == records

        # Simulate an existing immutable record without rewriting its database row.
        packages._path(parent_sha).write_bytes(raw)
        for name in ("parent", "nested"):
            current = records[name]["package"]
            legacy = dict(current, sha256=parent_sha)
            del legacy["single"]
            del legacy["legacy"]
            skill = {"native": legacy}
            assert packages.normalize(skill)["package"] == current
            assert packages.download_path(skill, "original") == packages._path(
                current["sha256"]
            )
            assert legacy["sha256"] == parent_sha
        print(
            "PASS native root, nested Skill and ordinary sibling isolated, legacy safe"
        )


def test_legacy_records():
    with TemporaryDirectory() as tmp, patch.object(packages, "STORE", Path(tmp)):
        content = b"old reference"
        old = dict(
            prompt="notes",
            archive={"refs/memo.txt": base64.b64encode(content).decode()},
            refs={"refs/memo.txt": content.decode()},
        )
        result = packages.normalize(old)
        assert old != result and packages.normalize(old) == result
        assert not packages.needs_exec(result)
        assert not result["refs"] and not result["archive"]
        with ZipFile(packages.download_path(result, "original")) as z:
            assert z.read("refs/memo.txt") == content
            assert z.read("SKILL.md") == b"notes"
        prompt = {"prompt": "notes"}
        assert packages.normalize(prompt) == prompt
        standalone = packages.unpack(package({"SKILL.md": "notes"}))[0][1]
        assert not standalone["package"]["legacy"] and not packages.needs_exec(
            standalone
        )
        entry = {"SKILL.md": "notes", "scripts/run.py": "# inert script"}
        generic = packages.unpack(package(entry))[0][1]
        assert packages.needs_exec(generic) and not generic.get("script")
        entry["facutality.json"] = json.dumps(
            dict(
                version="1.0",
                mode="script",
                skill_id="test",
                plan=[dict(check_id="test.first", label="first", required=True)],
            )
        )
        legacy = packages.unpack(package(entry))[0][1]
        assert legacy["script"] and legacy["package"]["legacy"]
        hydrated = packages.execution_skill(legacy)
        assert (
            base64.b64decode(hydrated["archive"]["scripts/run.py"]) == b"# inert script"
        )
        assert packages.execution_skill(legacy, with_archive=False)["archive"] == {}
        # Historical single-root archives used a different reference field.
        # Exporting a compatibility ZIP must keep every supporting file.
        old = dict(native=generic["package"], prompt=generic["prompt"])
        old["native"].pop("legacy")
        out = BytesIO()
        packages.write_export(old, "4.3", out)
        assert ZipFile(out).read("scripts/run.py") == b"# inert script"
        source = packages.download_path(old, "original")
        source.write_bytes(package({"SKILL.md": "changed"}))
        try:
            packages.download_path(old, "original")
        except ValueError:
            pass
        else:
            raise AssertionError("mismatched original returned")
        print("PASS plain, generic, legacy and historical inline source preservation")


def test_offline():
    with TemporaryDirectory() as tmp, patch.object(packages, "STORE", Path(tmp)):
        raw = sample()
        for bad in [
            envelope(raw, "0" * 64),
            package({"../SKILL.md": "a"}),
            package({"a/SKILL.md": "a", "a/SKiLL.md": "b"}),
            package({"SKILL.md": "a", "a": "one", "a/b": "two"}),
        ]:
            try:
                packages.unpack(bad)
            except ValueError:
                pass
            else:
                raise AssertionError("bad input accepted")
        assert not list(Path(tmp).iterdir())
        for data in (raw, envelope(raw)):
            _, record = packages.unpack(data)[0]
            assert record["package"]["executable"] and not record["package"]["legacy"]
            assert packages.download_path(record, "original").read_bytes() == raw
            assert record["package"]["files"] == 4 and not record.get("script")
            if data != raw:
                assert packages.download_path(record, "adapter").read_bytes() == data
        print(
            "PASS direct and adapted byte-identical archives, invalid digest and paths"
        )

        text = "abcdefghij" * 600_000
        big = package(
            {
                "SKILL.md": "# example",
                "references/long.txt": text,
                **{f"assets/{n}": str(n) for n in range(320)},
            }
        )
        key = "0" * 32
        with packages.upload_part("one", key, 0, BytesIO(big[:10]), False) as f:
            assert f.tell() == 10
        for who, offset in (("one", 8), ("two", 10)):
            try:
                with packages.upload_part(who, key, offset, BytesIO(b"x"), False):
                    raise AssertionError("foreign or out-of-order chunk")
            except ValueError:
                pass
        with packages.upload_part("one", key, 10, BytesIO(big[10:]), True) as f:
            _, record = packages.unpack(f)[0]
        assert packages.download_path(record, "original").read_bytes() == big
        assert record["package"]["files"] == 322
        assert packages.execution_skill(record)["refs"] == {}
        assert (
            record["package"]["extras"] and packages.execution_skill(record) == record
        )
        assert len(json.dumps(record)) < 512
        print(
            "PASS chunk owner isolation, offset check, 322 entries, 6M-char reference"
        )

        records = packages.unpack(collection())
        assert len(records) == 25
        out = BytesIO()
        packages.write_export(records[0][1], "4.2", out)
        assert set(ZipFile(out).namelist()) == {"SKILL.md", "facutality.json"}
        skills = [
            data | {"name": name, "id": str(i)}
            for i, (name, data) in enumerate(records)
        ]
        d = contracts.initial(dict(skills=skills), [])
        assert len(d["plan"]) == 490
        checks = [
            dict(check_id=k, status="blocked", basis="missing", evidence=[])
            for k in d["plan"]
        ]
        expert = dict(
            judgment="insufficient_evidence",
            summary="summary",
            priority_ids=[],
            limitations=[],
            next_step="request",
        )
        contracts.finish(d, json.dumps(dict(checks=checks, findings=[], expert=expert)))
        assert not d["warnings"] and len(d["checks"]) == 490
        print("PASS 25 Skills, 250-item manifest, 490 model checks retained")

        d = contracts.initial(dict(skills=skills), [])
        for n, (i, p) in enumerate(d["plan"].items()):
            p["mode"] = "script"
            sid = p["skill_id"]
            for phase, payload in (
                ("started", dict(check_id=i)),
                ("result", dict(check=checks[n])),
            ):
                e = dict(
                    type="check." + phase, event_id=f"ev{n}.{phase}", payload=payload
                )
                assert contracts.ingest(d, sid, e)
                assert not contracts.ingest(d, sid, e)
        for n in range(24):
            e = dict(
                type="artifact",
                event_id=f"file{n}",
                payload=dict(id=f"{sid}.f{n}", name=f"file{n}.csv", text="test"),
            )
            assert contracts.ingest(d, sid, e)
        assert len(d["artifacts"]) == 24 and len(d["events"]) == 1004
        print("PASS 490 script checks, 1,004 unique events, 24 artifacts, idempotence")


def mysql():
    from fastapi.testclient import TestClient

    import api
    import governance as g
    import plaza
    from db import create, dump, engine, init, now, one, run, sha, uid
    import notices

    init()
    with (
        engine.connect() as c,
        TemporaryDirectory() as tmp,
        patch.object(packages, "STORE", Path(tmp)),
        patch.object(api, "tx", lambda: nullcontext(c)),
        patch.object(plaza, "tx", lambda: nullcontext(c)),
    ):

        def account(level, parent=None):
            key, token = uid(), uid()
            run(
                c,
                "insert into members(id,name,display,pw,lvl,parent,prefs,ts) "
                "values(%s,%s,%s,'!',%s,%s,'{}',%s)",
                key,
                key,
                key,
                level,
                parent,
                now(),
            )
            run(
                c,
                "insert into logins values(%s,%s,%s)",
                sha(token),
                key,
                now() + 120000,
            )
            client = TestClient(api.app)
            client.cookies.set("fac4", token)
            return key, client

        root, _ = account(0)
        owner, a = account(1, root)
        member, b = account(2, owner)
        recent, d = account(2, owner)
        run(c, "insert into new_members values(%s)", recent)
        g.membership(c)
        # Include multibyte text and enough IDs to span the old 64 KiB columns.
        payload = dump(dict(label="演示", skills=[uid() for _ in range(3000)]))
        assert len(payload.encode()) > 65535
        job, call, handle = uid() + "-" + uid()[:11], uid(), uid()
        run(c, "insert into jobs(id,state,body) values(%s,'done',%s)", job, payload)
        run(c, "insert into calls(id,job,details) values(%s,%s,%s)", call, job, payload)
        run(
            c,
            "insert into published_items values(%s,%s,%s,%s)",
            uid(),
            handle,
            uid(),
            payload,
        )
        assert one(c, "select body from jobs where id=%s", job)["body"] == payload
        assert (
            one(c, "select details from calls where id=%s", call)["details"] == payload
        )
        assert (
            one(c, "select links from published_items where handle=%s", handle)["links"]
            == payload
        )
        for _ in range(2):
            notices.send(c, owner, "complete", job)
        assert (
            one(
                c,
                "select count(*) n from inbox where person=%s and ref_id=%s",
                owner,
                job,
            )["n"]
            == 1
        )
        print(
            "PASS 3,000 IDs in each grant, job and receipt, 36-character notification idempotence"
        )
        data = collection()
        chunk_id = "4" * 32
        route = "/api/import/chunks/" + chunk_id
        part = a.post(route, files={"file": ("chunk", data[:20])})
        assert part.json() == {"offset": 20}, part.text
        done = a.post(route + "?offset=20&last=1", files={"file": ("chunk", data[20:])})
        assert done.is_success, done.text
        skills = done.json()
        assert len(skills) == 25
        res = a.post(
            "/api/assets",
            json=dict(
                kind="expert",
                name="expert",
                data=dict(role="reviewer", skills=skills[:20]),
            ),
        )
        assert res.is_success, res.text
        expert = res.json()["id"]
        model = create(
            c, owner, "model", "offline", dict(model="test", protocol="chat")
        )
        p = g.bind(c, owner, g.profile(c, owner, expert), model, skills[20:])
        assert len(p["skills"]) == 25
        assert len(contracts.initial(p, [])["plan"]) == 490
        print("PASS API chunk import 25, bind 20, add 5, plan 490")

        def grant(asset):
            res = a.post(
                "/api/grants", json=dict(id=asset, audience="domain", target=owner)
            )
            assert res.is_success, res.text

        grant(expert)
        handle = next(
            x["id"] for x in b.get("/api/desk").json()["items"] if x["kind"] == "expert"
        )
        assert len(g.profile(c, member, handle)["skills"]) == 20
        preview = a.post(f"/api/plaza/preview/{expert}", json=dict(gid=owner))
        assert preview.is_success, preview.text[:120]
        release = a.post(
            f"/api/plaza/submit/{expert}",
            json=dict(
                gid=owner,
                license="CC0-1.0",
                direct=True,
                digest=preview.json()["digest"],
            ),
        )
        assert release.is_success, release.text[:120]
        resp = b.post("/api/plaza/" + release.json()["id"] + "/install")
        assert resp.is_success, resp.text[:120]
        assert len(g.profile(c, member, resp.json()["id"])["skills"]) == 20
        print(
            "PASS group and public expert with 20 dependencies, install preserved all links"
        )
        # Use a public list with 201 additional tiny synthetic entries, and
        # inspect one real preview whose content crosses the former 1 MB cap.
        tmp_skill = create(c, owner, "skill", "long", {"prompt": "# probe\n" * 140000})
        large = a.post("/api/plaza/preview/" + tmp_skill, json={"gid": owner})
        assert large.is_success and len(large.content) > 1_000_000
        body = json.dumps({"resources": [{"spec": {"prompt": "placeholder"}}]})
        for n in range(201):
            run(
                c,
                "insert into releases values(%s,%s,%s,'stage','skill',%s,'public',%s,%s,NULL,%s)",
                uid(),
                owner,
                tmp_skill,
                n + 1,
                sha(body),
                body,
                now(),
            )
        listing = b.get("/api/plaza")
        assert listing.is_success and len(listing.json()) >= 202
        print("PASS 1.12 MB public preview, all 202 public entries visible")

        native = sample()
        own_text = d.post(
            "/api/import",
            files={"file": ("plain.zip", package({"SKILL.md": "plain"}))},
        )
        text_profile = g.skill(c, recent, own_text.json()[0])
        assert text_profile["package"]["files"] == 1
        assert not packages.needs_exec(text_profile)
        saved_copy = d.post("/api/import", files={"file": ("source.zip", native)})
        assert saved_copy.is_success
        own_id = saved_copy.json()[0]
        assert d.get("/api/zip/" + own_id).content == native
        assert (
            d.post(
                "/api/grants",
                json=dict(
                    id=own_id,
                    audience="domain",
                    target=owner,
                ),
            ).status_code
            == 403
        )
        print(
            "PASS restricted account can use text, store a script and cannot grant its execution"
        )
        for package_bytes in (native, envelope(native)):
            saved = a.post("/api/import", files={"file": ("demo.zip", package_bytes)})
            assert saved.is_success, saved.text
            i = saved.json()[0]
            assert a.get("/api/zip/" + i).content == native
            assert b.get("/api/zip/" + i).status_code == 409
            if package_bytes != native:
                assert (
                    a.get("/api/zip/" + i + "?format=adapter").content == package_bytes
                )
            assert a.get("/api/plaza/preview/" + i).status_code == 422
            spec = g.skill(c, owner, i)["package"]
            assert spec["files"] == 4 and spec["executable"]
            forged = b.post(
                "/api/assets",
                json=dict(
                    kind="skill",
                    name="copy",
                    data=dict(package=spec, native=spec, script=True, prompt="plain"),
                ),
            )
            clean = g.skill(c, member, forged.json()["id"])
            assert not clean.get("package") and not clean["script"]
            assert native != b.get("/api/zip/" + forged.json()["id"]).content
            grant(i)
            exposed = [
                x
                for x in d.get("/api/desk").json()["items"]
                if x["kind"] == "skill"
                and x.get("shared")
                and x["name"] in ("demo", "test-wrapper")
            ]
            assert exposed and all(not item["data"] for item in exposed)
            denied = d.post(
                "/api/assets",
                json=dict(
                    kind="expert",
                    name="test",
                    data=dict(role="reviewer", skills=[exposed[-1]["id"]]),
                ),
            )
            if denied.is_success:
                from fastapi import HTTPException

                try:
                    g.profile(c, recent, denied.json()["id"])
                except HTTPException as err:
                    assert err.status_code == 403
                else:
                    raise AssertionError("untrusted script execution permitted")
        print(
            "PASS native import, download, shared redaction, public release and execution denied"
        )
        c.rollback()


if __name__ == "__main__":
    test_private_collection()
    test_legacy_records()
    test_offline()
    if "--mysql" in sys.argv:
        mysql()
