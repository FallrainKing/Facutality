"""Policy and migration checks. No persistent fixtures or external requests."""

from contextlib import contextmanager
import api
from db import *
from resources import model, snapshot
import governance as g


def deny(fn, *args):
    try:
        fn(*args)
    except HTTPException as exc:
        assert exc.status_code in (403, 409, 422)
        return
    raise AssertionError("unexpected authorization")


def test_policy():
    init()
    with engine.connect() as c:
        tr = c.begin()
        original = api.tx

        @contextmanager
        def connection():
            yield c

        api.tx = connection
        try:

            def person(level, parent=None):
                i = uid()
                run(
                    c,
                    "insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,%s,'!',%s,%s,'{}',%s)",
                    i,
                    i,
                    i,
                    level,
                    parent and parent["id"],
                    now(),
                )
                return one(c, "select * from members where id=%s", i)

            root = person(0)
            a, b, other = [person(1, root) for _ in range(3)]
            u, peer = person(2, b), person(2, b)
            g.membership(c)

            def save(w, k, d):
                return api.save(dict(kind=k, name=uid(), data=d), w)["id"]

            o = a["id"]
            r = uid()
            run(
                c,
                "insert into rooms(id,owner,title,goal,snap,files,status,updated) values(%s,%s,'sample','test','{}','[]','complete',%s)",
                r,
                u["id"],
                now(),
            )
            run(c, "insert into room_domains values(%s,%s)", r, b["id"])
            for x in [u, b, root]:
                assert room(c, x, r)
            for x in [peer, a, other]:
                deny(room, c, x, r)
            for x in [b, root, peer, a, other]:
                deny(room, c, x, r, True)
            print("PASS owner write, supervisor read, cross domain and peer isolation")
            s = save(a, "skill", {"prompt": "test"})
            h, e = [
                save(a, "expert", {"role": "fixture", "skills": [s]}) for _ in range(2)
            ]
            t = save(a, "team", dict(host=h, experts=[e]))
            deny(api.delete, e, a)
            m = create(
                c,
                b["id"],
                "model",
                "fixture",
                {"model": "fixture", "protocol": "chat", "vision": False},
                uid(),
            )
            gm = g.publish(c, b, dict(id=m, audience="domain", target=b["id"]))["id"]
            deny(g.publish, c, b, dict(id=m, audience="domain", target=a["id"]))
            deny(model, c, a["id"], gm)
            deny(model, c, u["id"], m)
            grant = g.publish(c, a, dict(id=t, audience="domain", target=b["id"]))["id"]
            catalog = api.desk(dict(u))["items"]
            assert len(catalog) == 5
            assert not any(
                "cred" in x or "url" in x["data"] or "key" in x["data"] for x in catalog
            )
            team = next(x for x in catalog if x["kind"] == "team")["id"]
            assert snapshot(c, u["id"], team, gm)["host"]["model"] == gm
            deny(snapshot, c, other["id"], team, gm)
            deny(g.resolve, c, other["id"], team)
            deny(g.resolve, c, u["id"], s)
            deny(api.delete, team, u)
            deny(g.publish, c, u, dict(id=team, audience="all"))
            print(
                "PASS team / expert / skill dependency snapshot, no model credentials, forbidden forward and edit"
            )
            g.revoke(c, b["id"], gm)
            deny(model, c, u["id"], gm)
            assert g.resolve(c, u["id"], team)
            own = create(
                c, u["id"], "model", "self", {"model": "self", "protocol": "chat"}
            )
            prof = snapshot(c, u["id"], team, own)["host"]
            g.revoke(c, o, grant)
            deny(g.authorize, c, u["id"], prof)
            assert model(c, u["id"], own)
            print("PASS independent revocation, queued access recheck, personal model")
        finally:
            api.tx = original
            tr.rollback()
        assert not one(c, "select * from members where id=%s", root["id"])
        print("PASS rollback")


if __name__ == "__main__":
    test_policy()
