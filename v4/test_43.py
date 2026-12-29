"""Run on a disposable MySQL database only. No poller or external requests."""

from unittest.mock import patch
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit
from fastapi.testclient import TestClient
from db import *
import api, governance, plaza, identity, io, zipfile


def suite():
    init()
    init()
    with engine.connect() as c:
        tr = c.begin()

        @contextmanager
        def connection():
            yield c

        def person(level, parent=None):
            i = uid()
            run(
                c,
                "insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,%s,'!',%s,%s,'{}',%s)",
                i,
                i,
                i,
                level,
                parent,
                now(),
            )
            return i

        root = person(0)
        manager = person(1, root)
        owner = person(2, manager)
        peer = person(2, manager)
        governance.membership(c)

        def browser(i=None):
            req = TestClient(api.app, base_url="https://app.invalid")
            if i:
                t = uid()
                req.cookies.set("fac4", t)
                run(c, "insert into logins values(%s,%s,%s)", sha(t), i, now() + 60000)
            return req

        with (
            patch.object(api, "tx", connection),
            patch.object(plaza, "tx", connection),
            patch.object(identity, "tx", connection),
        ):
            a, b, admin, supervisor, guest = [
                browser(i) for i in [owner, peer, manager, root, None]
            ]

            def post(client, url, data):
                res = client.post("/api/" + url, json=data)
                assert res.is_success, (url, res.text[:120])
                return res.json()

            def save(k, n, d):
                return post(a, "assets", dict(kind=k, name=n, data=d))["id"]

            s = save("skill", "方法", {"prompt": "检查单位"})
            h, e = [
                save("expert", x, dict(skills=[s], role=x)) for x in ["主持", "复核"]
            ]
            t = save("team", "复核组", dict(host=h, experts=[e]))

            def model(i):
                return create(
                    c,
                    i,
                    "model",
                    "test",
                    {"model": "demo", "protocol": "chat", "vision": False},
                    uid(),
                )

            own = model(owner)
            shared = post(
                admin,
                "grants",
                dict(id=model(manager), audience="domain", target=manager),
            )["id"]
            private = {"X-Workspace": "personal"}

            def room_request(client, team, connection, headers=None):
                return client.post(
                    "/api/rooms",
                    data=dict(team=team, goal="demo", connection=connection, cmd=uid()),
                    headers=headers or {},
                )

            assert room_request(a, t, shared, private).status_code == 403
            p = room_request(a, t, own, private)
            assert p.is_success, p.text
            pid = p.json()["id"]
            gid = room_request(a, t, shared).json()["id"]
            # Even a follow-up sent outside the selected UI context must honor the
            # immutable workspace of the room.
            session = room(c, {"id": owner}, pid)
            try:
                governance.prepare(
                    c,
                    session,
                    dict(cmd=uid(), connection=shared, op="say", text="test"),
                    [],
                    "follow",
                )
            except HTTPException as exc:
                assert exc.status_code == 403
            else:
                raise AssertionError("shared model used in personal follow-up")
            for req in [b, admin, supervisor]:
                assert req.get("/api/rooms/" + pid).status_code == 403
                assert (
                    req.get("/api/rooms/" + pid + "/files/missing").status_code == 403
                )
                assert pid not in req.get("/api/desk").text
            assert b.get("/api/rooms/" + gid).status_code == 403
            assert (
                admin.get("/api/rooms/" + gid).is_success
                and supervisor.get("/api/rooms/" + gid).is_success
            )
            assert [
                x["id"] for x in a.get("/api/desk", headers=private).json()["rooms"]
            ] == [pid]
            assert a.get("/api/metrics", headers=private).json()["total"] == 1
            assert supervisor.get("/api/metrics?person=" + owner).json()["total"] == 1
            assert shared not in a.get("/api/desk", headers=private).text
            assert a.post(
                "/api/settings",
                headers=private,
                json=dict(display="example", team=t, model=own),
            ).is_success
            assert (
                a.get("/api/desk", headers=private).json()["me"]["prefs"]["model"]
                == own
            )
            assert "model" not in a.get("/api/desk").json()["me"]["prefs"]
            print("PASS private / group rooms, models, defaults, metrics, file guards")
            post(a, "grants", dict(id=t, audience="all"))
            assert all(x["id"] != t for x in guest.get("/api/plaza").json())
            assert guest.get("/api/plaza/manage").status_code == 401
            assert a.get("/api/plaza/preview/" + own).status_code == 422
            for prompt in [
                "https://example.invalid",
                "api_key=placeholder",
                "/home/demo",
            ]:
                blocked = save("skill", "restricted", dict(prompt=prompt))
                assert a.get("/api/plaza/preview/" + blocked).status_code == 422
            blocked = create(
                c, owner, "skill", "script", {"prompt": "test", "script": "dGVzdA=="}
            )
            assert a.get("/api/plaza/preview/" + blocked).status_code == 422
            preview = a.get("/api/plaza/preview/" + t).json()
            assert len(preview["body"]["resources"]) == 4
            values = dict(license="CC0-1.0", digest=preview["digest"])
            assert (
                a.post(
                    "/api/plaza/submit/" + t, json=dict(values, digest="stale")
                ).status_code
                == 409
            )
            rid = post(a, "plaza/submit/" + t, values)["id"]
            url = "/api/plaza/" + rid
            assert guest.get(url + "/download").status_code == 404
            assert (
                supervisor.post(url + "/state", json={"action": "public"}).status_code
                == 403
            )
            run(c, "insert into publication_reviewers values(%s),(%s)", owner, manager)
            assert a.post(url + "/state", json={"action": "public"}).status_code == 403
            assert admin.post(url + "/state", json={"action": "public"}).is_success
            assert any(x["id"] == rid for x in guest.get("/api/plaza").json())
            body = guest.get(url + "/download")
            assert sha(body.content) == preview["digest"]
            assert all(
                key not in body.text
                for key in [own, t, s, h, e, owner, manager, shared, "cred", "_pin"]
            )
            assert guest.post(url + "/install").status_code == 401
            new = b.post(url + "/install").json()["id"]
            assert new == b.post(url + "/install").json()["id"] and new != t
            assert room_request(b, new, model(peer), private).is_success
            assert a.post(url + "/state", json={"action": "withdraw"}).is_success
            assert (
                guest.get(url + "/download").status_code == 404
                and b.post(url + "/install").status_code == 404
            )
            print(
                "PASS release preview, independent review, frozen dependency graph, install, reuse, withdrawal"
            )
            package = io.BytesIO()
            with zipfile.ZipFile(package, "w") as z:
                z.writestr("SKILL.md", "test")
                z.writestr(
                    "facutality.json",
                    dump(
                        dict(
                            version="1.0",
                            skill_id="a",
                            mode="model",
                            plan=[dict(check_id="a.b", label="b", required=True)],
                        )
                    ),
                )
            i = a.post(
                "/api/import", files={"file": ("demo.zip", package.getvalue())}
            ).json()[0]
            for suffix, expected in [
                ("?format=4.3", "factuality.json"),
                ("?format=4.2", "facutality.json"),
                ("", "facutality.json"),
            ]:
                z = zipfile.ZipFile(io.BytesIO(a.get("/api/zip/" + i + suffix).content))
                assert sorted(z.namelist()) == ["SKILL.md", expected]
            print("PASS legacy ZIP import and reversible exports")
            assert not guest.get("/api/identity").json()["enabled"]
            with (
                patch.dict(
                    os.environ,
                    FAC_OIDC_ISSUER="https://id.invalid/realms/test",
                    FAC_APP_ORIGIN="https://app.invalid",
                    FAC_OIDC_CLIENT="test",
                ),
                patch.object(identity, "secret", return_value=b"test"),
            ):
                q = parse_qs(urlsplit(post(guest, "identity/login", {})["url"]).query)
                assert q["code_challenge_method"] == ["S256"] and q["nonce"]
                secret_browser = guest.cookies["__Host-fac-login"]

                def denied(fn, *args):
                    try:
                        fn(*args)
                    except HTTPException:
                        return
                    raise AssertionError("expected denial")

                denied(identity.consume, c, q["state"][0], "other")
                payload = identity.consume(c, q["state"][0], secret_browser)
                assert payload["nonce"] == q["nonce"][0]
                denied(identity.consume, c, q["state"][0], secret_browser)
                issuer = payload["issuer"]
                denied(identity.identify, c, issuer, owner, "", "")
                denied(
                    identity.identify, c, issuer, "subject", owner, b.cookies["fac4"]
                )
                assert (
                    identity.identify(c, issuer, "subject", owner, a.cookies["fac4"])
                    == owner
                )
                assert identity.identify(c, issuer, "subject", "", "") == owner
                denied(identity.identify, c, issuer, "SUBJECT", "", "")
                denied(identity.identify, c, "other", "subject", "", "")
            another = browser(owner)
            post(a, "logout-others", {})
            assert (
                not another.get("/api/session").json() and a.get("/api/session").json()
            )
            print(
                "PASS PKCE, nonce, challenge binding, one-time use, issuer/sub isolation, login revocation"
            )
        tr.rollback()
        assert not one(c, "select id from members where id=%s", owner)
        print("PASS isolated rollback")


if __name__ == "__main__":
    suite()
