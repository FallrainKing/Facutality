"""Run on a disposable MySQL database. No worker, requests or persistent fixtures."""

from contextlib import nullcontext
from unittest.mock import patch

import api
import governance
from db import (
    HTTPException,
    asset,
    cipher,
    create,
    dump,
    engine,
    init,
    json,
    now,
    one,
    run,
    uid,
)


def denied(fn, *args):
    try:
        fn(*args)
    except HTTPException as exc:
        assert exc.status_code in (403, 409, 422), exc
        return exc.detail
    raise AssertionError("operation should have failed")


def test_models():
    init()
    with engine.connect() as c, patch.object(api, "tx", lambda: nullcontext(c)):
        group = uid()
        owner = dict(id=group, lvl=1, level=1, display="owner", space=group)
        member = dict(id=uid(), lvl=2, level=2, display="member", space=group)
        for u in (owner, member):
            run(
                c,
                "insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,%s,'!',%s,%s,'{}',%s)",
                u["id"],
                u["id"],
                u["display"],
                u["lvl"],
                group,
                now(),
            )
        governance.membership(c)
        original = dict(url="https://fixture.invalid", protocol="chat", model="demo")
        draft = dict(kind="model", name="Demo", data=original, key="   ")
        denied(api.save, draft, owner)
        source = api.save(dict(draft, key=" fake-key "), owner)["id"]
        edit = dict(draft, id=source, rev=1, name="New name")
        api.save(edit, owner)
        stored = asset(c, group, source)
        assert stored["rev"] == 2 and stored["name"] == "New name"
        assert cipher.decrypt(stored["cred"].encode()) == b"fake-key"
        denied(api.save, edit, owner)
        edit.update(rev=2, data=dict(original, url="https://other.invalid"))
        denied(api.save, edit, owner)
        api.save(dict(edit, key="replacement"), owner)
        assert (
            cipher.decrypt(asset(c, group, source)["cred"].encode()) == b"replacement"
        )
        edit.update(rev=3)
        grant = api.publish(dict(id=source, audience="domain", target=group), owner)[
            "id"
        ]
        for handle in (source, grant):
            denied(api.save, dict(edit, id=handle), member)
            denied(api.delete, handle, member)
        print("PASS owner, stale edit, credential preservation and replacement")

        def save(kind, **data):
            return api.save(dict(kind=kind, name=uid(), data=data), member)["id"]

        skill = save("skill", prompt="test")
        host, expert = [save("expert", role="test", skills=[skill]) for _ in range(2)]
        team = save("team", host=host, experts=[expert])
        local = api.save(dict(draft, key="another"), member)["id"]

        def edit_during_upload(*_):
            api.save(dict(draft, id=local, name="Changed during upload"), member)
            return []

        with patch.object(governance, "attach", edit_during_upload):
            denied(api.start_room, team, "demo", uid(), [], local, "[]", member)
        room = api.start_room(team, "demo", uid(), [], local, "[]", member)["id"]
        api.command(room, dict(cmd=uid(), op="pause"), member)
        api.command(
            room, dict(cmd=uid(), op="say", connection=grant, text="insert"), member
        )
        for ref, user in [(source, owner), (local, member)]:
            assert "正在使用" in denied(api.delete, ref, user)
        assert "正在使用" in denied(api.save, edit, owner)
        run(c, "update jobs set state='done' where room=%s", room)
        run(c, "update rooms set status='complete',version=1 where id=%s", room)
        run(c, "insert into outputs values(%s,1,'report',%s)", room, now())
        api.command(
            room,
            dict(cmd=uid(), op="say", connection=grant, keep=True, text="follow"),
            member,
        )
        assert "正在使用" in denied(api.delete, source, owner)
        assert "正在使用" in denied(api.save, edit, owner)
        run(c, "update jobs set state='done' where room=%s", room)
        run(c, "update rooms set status='complete' where id=%s", room)
        print("PASS paused review, shared interjection and follow-up protection")

        # A legacy recipient owns only the local handle, never the source.
        old = uid()
        run(
            c,
            "insert into shares values(%s,%s,%s,%s,'accepted',100,%s,%s)",
            old,
            group,
            member["id"],
            source,
            now() + 60000,
            now(),
        )
        copy = create(c, member["id"], "model", "copy", dict(grant=old))
        denied(api.save, dict(edit, id=copy), member)
        legacy_room = uid()
        run(
            c,
            "insert into rooms(id,owner,snap,status) values(%s,%s,%s,'running')",
            legacy_room,
            member["id"],
            dump(dict(host=dict(model=local), experts=[dict(model=copy)])),
        )
        assert "正在使用" in denied(api.delete, source, owner)
        assert "正在使用" in denied(api.delete, copy, member)
        run(c, "update rooms set status='complete' where id=%s", legacy_room)
        api.delete(copy, member)
        assert asset(c, group, source)["rev"] == 3
        prefs = dict(
            model=source,
            cache="session",
            team=team,
            personal=dict(model=source),
            group_defaults={group: dict(model=source, cache="keep")},
            legacy={host: source, expert: local},
        )
        run(c, "update members set prefs=%s where id=%s", dump(prefs), group)
        api.settings(dict(display="member", model=grant, team=team), member)
        api.delete(source, owner)
        denied(api.save, edit, owner)
        assert not one(c, "select id from model_connections where id=%s", source)
        assert one(c, "select revoked from model_grants where id=%s", grant)["revoked"]
        assert (
            one(c, "select cred from assets where id=%s and removed", source)["cred"]
            == ""
        )
        assert not one(c, "select room from room_model_selection where room=%s", room)
        for u in (owner, member):
            value = one(c, "select prefs from members where id=%s", u["id"])["prefs"]
            assert source not in value and grant not in value
            saved = json.loads(value)
            assert saved["team"] == team and saved["cache"] == "session"
            if u is owner:
                assert saved["legacy"] == {expert: local}
                assert saved["group_defaults"][group] == dict(cache="keep")
        assert api.detail(room, member)["connection"] == local
        api.delete(local, member)
        history = api.detail(room, member)
        assert not history["connection"] and history["reports"][0]["body"] == "report"
        print("PASS default cleanup, grant revocation, preserved historical report")


if __name__ == "__main__":
    test_models()
