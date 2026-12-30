"""Run against disposable MySQL only. Mail transport is replaced per test run."""

from contextlib import ExitStack, contextmanager
from unittest.mock import patch
from fastapi.testclient import TestClient
import api, identity, accounts, mailauth, governance, spaces, plaza, pyotp
from db import *


def suite():
    init()
    with engine.connect() as c, ExitStack() as stack:
        transaction = c.begin()
        @contextmanager
        def connection():
            with c.begin_nested():
                yield c
        for module in (api, identity, accounts, mailauth, spaces, plaza):
            stack.enter_context(patch.object(module, "tx", connection))
        letter = {}
        stack.enter_context(
            patch.object(mailauth, "send", lambda a, p, k: letter.update({p: k}))
        )

        def client():
            return TestClient(api.app, base_url="https://app.invalid")

        manager = uid()
        pwd = uid()
        run(
            c,
            "insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,'admin',%s,1,%s,'{}',%s)",
            manager,
            manager,
            ph.hash(pwd),
            uid(),
            now(),
        )
        governance.membership(c)
        admin, member, guest = client(), client(), client()

        def post(q, path, status=200, **d):
            res = q.post("/api/" + path, json=d)
            assert res.status_code == status, (
                path,
                status,
                res.status_code,
                res.text[:80] if not res.is_success else "",
            )
            return res.json()

        post(admin, "login", name=manager, password=pwd)
        token = post(admin, "invite")["token"]
        address = uid() + "@example.com"
        data = dict(token=token, email=address)
        new = uid()
        account = dict(name=uid(), password=new, confirm=new, display="示例成员")
        post(guest, "register/code", 422, email=address)
        post(guest, "register/code", 422, token=token, email="bad")
        assert not letter
        post(guest, "register/code", **data)
        post(guest, "register/code", 429, **data)
        code = letter["signup"]
        post(guest, "register", 422, **account, **data)
        post(
            guest,
            "register",
            422,
            **account,
            **data,
            pin=str((int(code) + 1) % 1000000).zfill(6),
        )
        post(
            guest,
            "register",
            422,
            **account,
            token=token,
            email=uid() + "@example.com",
            pin=code,
        )
        post(guest, "register", 422, **dict(account, confirm="x"), **data, pin=code)
        post(guest, "register", **account, **data, pin=code)
        post(guest, "register", 422, **account, **data, pin=code)
        print(
            "PASS invitation, email, cooldown, wrong mailbox, wrong PIN, password mismatch, single-use signup"
        )
        post(member, "login", name=account["name"], password=new)
        post(guest, "login", name="  " + address.upper() + " ", password=new)
        first = member.get("/api/desk").json()["me"]
        assert (
            first["id"] == guest.get("/api/desk").json()["me"]["id"]
            and first["parent"] == manager
        )
        print("PASS username and normalized verified address select same user and role")
        post(guest, "recovery/code", email="absent@example.com")
        assert "reset" not in letter
        post(guest, "recovery/code", email=address)
        replacement = uid()
        change = dict(email=address, password=replacement, confirm=replacement)
        post(guest, "recovery/reset", 422, **change, pin="bad")
        run(c, "update mail_proofs set expires=0 where person=%s", first["id"])
        post(guest, "recovery/reset", 422, **change, pin=letter["reset"])
        post(guest, "recovery/code", email=address)
        reset = letter["reset"]
        seed = pyotp.random_base32()
        run(
            c,
            "insert into totp_factors values(%s,%s,1,0,%s)",
            first["id"],
            cipher.encrypt(seed.encode()).decode(),
            now(),
        )
        post(guest, "recovery/reset", 409, **change, pin=reset)
        post(guest, "recovery/reset", **change, pin=reset, code=pyotp.TOTP(seed).now())
        post(guest, "recovery/reset", 422, **change, pin=reset)
        assert (
            not guest.get("/api/session").json()
            and not member.get("/api/session").json()
        )
        post(guest, "login", 401, name=address, password=new)
        assert post(guest, "login", name=address, password=replacement)["factor"]
        print(
            "PASS recovery expiry, existing MFA, single use, old password rejected, sessions revoked"
        )
        old = uid() + "@example.com"
        post(admin, "security/mail/code", 409, email=address, password=pwd)
        post(admin, "security/mail/code", email=old, password=pwd)
        post(admin, "security/mail/confirm", email=old, pin=letter["bind"])
        post(guest, "login", name=old, password=pwd)
        assert guest.get("/api/desk").json()["me"]["id"] == manager
        print("PASS verified binding to existing account, duplicate address rejected")
        transaction.rollback()
        assert not one(c, "select id from members where id=%s", manager)
        print("PASS rollback")


if __name__ == "__main__":
    suite()
