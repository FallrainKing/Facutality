"""Run on a disposable MySQL database only. No poller or external requests."""

from unittest.mock import patch
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit
from fastapi.testclient import TestClient
from db import *
import api, governance, plaza, identity, io, zipfile, spaces, accounts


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
            patch.object(spaces, "tx", connection),
            patch.object(accounts, "tx", connection),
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
            room_url = "/api/rooms/" + gid
            readers_url = room_url + "/sharing"

            def hidden(req):
                assert gid not in req.get("/api/desk").text
                assert not req.get("/api/metrics").json()
                for suffix in (
                    "",
                    "/files/missing",
                    "/bundle",
                    "/access",
                    "/checks/a",
                    "/anchor/a/b/0",
                    "/sharing",
                ):
                    assert req.get(room_url + suffix).status_code == 403
                assert req.post(room_url + "/feed", json={}).status_code == 403

            for req in (b, admin, supervisor):
                hidden(req)
            assert [
                x["id"] for x in a.get("/api/desk", headers=private).json()["rooms"]
            ] == [pid]
            assert a.get("/api/metrics", headers=private).json()["total"] == 1
            assert not supervisor.get("/api/metrics?person=" + owner).json()
            assert (
                a.post(readers_url, json=dict(action="find", name=owner)).status_code
                == 422
            )
            assert (
                a.post(
                    readers_url, json=dict(action="share", id=manager, name=peer)
                ).status_code
                == 422
            )
            outsider = person(2)
            assert (
                a.post(readers_url, json=dict(action="find", name=outsider)).status_code
                == 422
            )
            for req, recipient in [(b, peer), (admin, manager), (supervisor, root)]:
                target = a.post(
                    readers_url, json=dict(action="find", name=recipient)
                ).json()
                assert target["id"] == recipient
                hidden(req)
                share = dict(action="share", name=recipient, id=recipient)
                for _ in range(2):
                    assert len(a.post(readers_url, json=share).json()) == 1
                assert req.get(room_url).is_success
                assert "connection" not in req.get(room_url).json()
                assert req.get(room_url + "/access").is_success
                assert req.get(readers_url).status_code == 403
                assert req.get("/api/desk").json()["rooms"][0]["id"] == gid
                assert req.get("/api/metrics").json()["total"] == 1
                assert req.post(readers_url, json=share).status_code == 403
                assert (
                    req.post(room_url, json=dict(op="delete", cmd=uid())).status_code
                    == 403
                )
                assert (
                    req.post(
                        room_url, json=dict(op="say", cmd=uid(), text="hi")
                    ).status_code
                    == 403
                )
                assert not a.post(
                    readers_url, json=dict(action="revoke", id=recipient)
                ).json()
                hidden(req)
            for recipient in (peer, manager):
                assert a.post(
                    readers_url, json=dict(action="share", id=recipient, name=recipient)
                ).is_success
            a.post(readers_url, json=dict(action="revoke", id=peer)).raise_for_status()
            hidden(b)
            assert admin.get(room_url).is_success
            a.post(
                readers_url, json=dict(action="revoke", id=manager)
            ).raise_for_status()
            hidden(admin)
            legacy = uid()
            run(
                c,
                "insert into rooms(id,owner,title,goal,snap,files,status,updated) select %s,%s,title,goal,snap,files,status,updated from rooms where id=%s",
                legacy,
                root,
                gid,
            )
            run(c, "insert into room_domains values(%s,null)", legacy)
            legacy_url = "/api/rooms/" + legacy
            assert b.get(legacy_url).status_code == 403
            assert supervisor.post(
                legacy_url + "/sharing", json=dict(action="share", id=peer, name=peer)
            ).is_success
            assert b.get(legacy_url, headers=private).json()["personal"]
            assert legacy in b.get("/api/desk", headers=private).text
            assert legacy not in b.get("/api/desk").text
            supervisor.post(
                legacy_url + "/sharing", json=dict(action="revoke", id=peer)
            ).raise_for_status()
            assert b.get(legacy_url).status_code == 403
            private_url = "/api/rooms/" + pid + "/sharing"
            assert a.post(
                private_url,
                headers=private,
                json=dict(action="share", name=peer, id=peer),
            ).is_success
            assert (
                pid in b.get("/api/desk", headers=private).text
                and pid not in b.get("/api/desk").text
            )
            assert b.get("/api/rooms/" + pid, headers=private).is_success
            assert not a.post(
                private_url, headers=private, json=dict(action="revoke", id=peer)
            ).json()
            assert b.get("/api/rooms/" + pid).status_code == 403
            print(
                "PASS private by default, all roles read only by invitation, revocation, direct links, files, feeds, reports, analytics"
            )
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
            assert a.post(
                "/api/settings", headers=private, json=dict(display="renamed")
            ).is_success
            profile = a.get("/api/desk", headers=private).json()["me"]
            assert profile["display"] == "renamed" and profile["prefs"]["model"] == own
            print("PASS private / group rooms, models, defaults, metrics, file guards")
            assert (
                a.post("/api/grants", json=dict(id=t, audience="all")).status_code
                == 422
            )
            assert guest.get("/api/plaza").status_code == 401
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
            assert b.get(url + "/download").status_code == 404
            assert (
                supervisor.post(url + "/state", json={"action": "public"}).status_code
                == 403
            )
            assert a.post(url + "/state", json={"action": "public"}).status_code == 403
            assert admin.post(url + "/state", json={"action": "public"}).is_success
            assert any(x["id"] == rid for x in b.get("/api/plaza").json())
            body = b.get(url + "/download")
            assert sha(body.content) == preview["digest"]
            assert all(
                key not in body.text
                for key in [own, t, s, h, e, owner, manager, shared, "cred", "_pin"]
            )
            assert guest.post(url + "/install").status_code == 401
            new = b.post(url + "/install").json()["id"]
            assert new == b.post(url + "/install").json()["id"] and new != t
            assert room_request(b, new, model(peer), private).is_success
            assert b.post(url + "/flag", json={"reason": "需核实"}).is_success
            assert supervisor.post(
                url + "/state", json={"action": "dismiss"}
            ).is_success
            assert a.post(url + "/state", json={"action": "withdraw"}).is_success
            assert (
                b.get(url + "/download").status_code == 404
                and b.post(url + "/install").status_code == 404
            )
            print(
                "PASS release preview, independent review, frozen dependency graph, install, reuse, withdrawal"
            )
            assert b.post(url + "/flag", json={"reason": "不应公开"}).status_code == 404
            assert admin.post(url + "/state", json={"action": "ban"}).status_code == 403
            assert supervisor.post(url + "/state", json={"action": "ban"}).is_success
            assert b.get(url + "/download").status_code == 404
            assert not room_request(b, new, model(peer), private).is_success
            print("PASS moderation ban prevents reuse")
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
            with patch.dict(os.environ, FAC_OIDC_ISSUER=""):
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
            second = post(admin, "groups", dict(name="test group"))["id"]
            headers = {"X-Workspace": second}
            new_user = person(2)
            run(c, "insert into new_members values(%s)", new_user)
            external = browser(new_user)
            assert external.get("/api/desk").json()["me"]["personal"]
            assert not external.get("/api/desk").json()["items"]
            for client in (a, b, external):
                invitation = post(admin, "groups/" + second + "/invite", {})
                post(client, "groups/join", invitation)
                assert (
                    client.post("/api/groups/join", json=invitation).status_code == 403
                )
            assert not a.get("/api/desk", headers=headers).json()["rooms"]
            assert not any(
                i["id"] == shared
                for i in a.get("/api/desk", headers=headers).json()["items"]
            )
            assert room_request(a, t, shared, headers).status_code == 403
            assert a.get("/api/rooms/" + gid, headers=headers).status_code == 403
            assert not external.get("/api/desk", headers=headers).json()["items"]
            assert (
                b.post(
                    "/api/groups/" + second + "/member",
                    json=dict(id=owner, action="promote"),
                ).status_code
                == 403
            )
            post(
                admin, "groups/" + second + "/member", dict(id=owner, action="promote")
            )
            assert a.get("/api/desk", headers=headers).json()["me"]["level"] == 1
            assert a.get("/api/desk").json()["me"]["level"] == 2
            for i in (own, t):
                assert a.post(
                    "/api/grants",
                    headers=headers,
                    json=dict(id=i, audience="domain", target=second),
                ).is_success
            # Direct grants must be scoped per group even for the same pair.
            direct = dict(id=t, audience="user", target=peer)
            first = post(a, "grants", direct)["id"]
            other = a.post("/api/grants", headers=headers, json=direct).json()["id"]
            assert first != other
            assert not one(c, "select revoked from resource_grants where id=%s", first)[
                "revoked"
            ]
            assert any(
                i["id"] == other
                for i in a.get("/api/desk", headers=headers).json()["grants"]
            )
            assert not any(
                i["id"] == other for i in a.get("/api/desk").json()["grants"]
            )
            inventory = external.get("/api/desk", headers=headers).json()["items"]
            group_model = next(i["id"] for i in inventory if i["kind"] == "model")
            group_team = next(i["id"] for i in inventory if i["kind"] == "team")
            fresh = room_request(external, group_team, group_model, headers).json()[
                "id"
            ]
            assert a.get("/api/rooms/" + fresh, headers=headers).status_code == 403
            assert b.get("/api/rooms/" + fresh, headers=headers).status_code == 403
            assert external.post(
                "/api/rooms/" + fresh + "/sharing",
                headers=headers,
                json=dict(action="share", name=owner, id=owner),
            ).is_success
            assert a.get("/api/rooms/" + fresh, headers=headers).is_success
            post(
                admin,
                "groups/" + second + "/member",
                dict(id=new_user, action="remove"),
            )
            assert external.get("/api/rooms/" + fresh).status_code == 403
            assert external.get("/api/desk", headers=headers).status_code == 403
            assert a.get("/api/rooms/" + fresh, headers=headers).status_code == 403
            print(
                "PASS multi-group role switch, one-time invite, external member, cross-group billing, removal"
            )
            import pyotp

            pwd = uid()
            verify = "security/password/verify"
            change = "security/password/change"
            assert not external.get("/api/security").json()["local"]
            assert (
                external.post("/api/" + verify, json=dict(password=pwd)).status_code
                == 403
            )
            run(c, "update members set pw=%s where id=%s", ph.hash(pwd), peer)
            assert (
                b.post("/api/settings", json=dict(old=pwd, password=uid())).status_code
                == 422
            )
            assert (
                b.post("/api/" + verify, json=dict(password=uid())).status_code == 403
            )
            old_check = post(b, verify, dict(password=pwd))
            seed = post(b, "security/factor/begin", dict(password=pwd))["seed"]
            code = pyotp.TOTP(seed).now()
            codes = post(b, "security/factor/confirm", dict(password=pwd, code=code))[
                "codes"
            ]
            assert len(codes) == 8
            z = browser()
            assert post(z, "login", dict(name=peer, password=pwd))["factor"]
            assert (
                z.post(
                    "/api/login", json=dict(name=peer, password=pwd, code=code)
                ).status_code
                == 403
            )
            assert post(z, "login", dict(name=peer, password=pwd, code=codes[0]))["ok"]
            assert (
                z.post(
                    "/api/login", json=dict(name=peer, password=pwd, code=codes[0])
                ).status_code
                == 403
            )
            print("PASS TOTP enrollment, replay rejection, single-use recovery code")
            new_pwd = uid()
            update = dict(password=new_pwd, confirm=new_pwd)
            assert b.post("/api/" + verify, json=dict(password=pwd)).status_code == 403
            assert b.post("/api/" + change, json=update).status_code == 403
            assert (
                b.post("/api/" + change, json=dict(update, **old_check)).status_code
                == 403
            )
            expired = post(b, verify, dict(password=pwd, code=codes[1]))
            run(c, "update password_checks set expiry=0 where person=%s", peer)
            assert (
                b.post("/api/" + change, json=dict(update, **expired)).status_code
                == 403
            )
            proof = post(b, verify, dict(password=pwd, code=codes[2]))
            data = dict(update, **proof)
            assert z.post("/api/" + change, json=data).status_code == 403
            for new, confirm in [("a", "a"), (new_pwd, uid()), (pwd, pwd)]:
                invalid = dict(proof, password=new, confirm=confirm)
                assert b.post("/api/" + change, json=invalid).status_code == 422
            assert post(b, change, data)["ok"]
            assert b.post("/api/" + change, json=data).status_code == 403
            assert b.get("/api/session").json() and not z.get("/api/session").json()
            assert (
                z.post("/api/login", json=dict(name=peer, password=pwd)).status_code
                == 401
            )
            assert post(z, "login", dict(name=peer, password=new_pwd, code=codes[3]))[
                "ok"
            ]
            print(
                "PASS verified password change, expiry, MFA, session binding and revocation"
            )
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
