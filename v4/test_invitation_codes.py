"""Exercise the HTTP routes with ephemeral data and an in-memory mail outbox."""
import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from fastapi.testclient import TestClient
import accounts, api, db, governance, invitation_codes, mailauth, spaces
from db import now, one, run, sha, uid


@unittest.skipUnless(os.getenv("FAC_TEST_ROLLBACK") == "1", "needs MySQL schema")
class InvitationTest(unittest.TestCase):
    def setUp(self):
        c = self.c = db.engine.connect()
        self.addCleanup(c.close)
        # Discard the physical connection (including temporary tables) after rollback.
        self.addCleanup(c.invalidate)
        self.addCleanup(c.begin().rollback)
        for q in invitation_codes.SCHEMA:
            run(c, "create temporary table " + q)
        for name in ("invites", "group_invites", "members", "membership", "domains",
                     "verified_mail", "mail_proofs", "group_members", "assets", "logins",
                     "group_audit", "model_grants", "model_connections", "grant_groups", "inbox"):
            ddl = one(c, f"show create table {name}")["Create Table"]
            run(c, ddl.replace("CREATE TABLE", "CREATE TEMPORARY TABLE", 1))

        @contextmanager
        def local():
            with c.begin_nested():
                yield c

        for module in (api, accounts, mailauth, spaces, invitation_codes):
            self.enterContext(patch.object(module, "tx", local))
        self.mail = {}
        self.enterContext(patch.object(mailauth, "deliver",
            lambda address, purpose, slot, code: self.mail.update({address: code})))
        self.enterContext(patch.object(accounts, "throttle", lambda *a: None))
        self.client = TestClient(api.app, base_url="https://test.invalid")
        self.root = self.user(0, uid())
        self.owner = self.user(1, self.root)
        self.other = self.user(1, self.root)
        self.member = self.user(2, self.owner)
        self.guest = self.user(2, self.other)
        governance.membership(c)
        self.url = "groups/" + self.owner + "/invite"

    def user(self, level, parent):
        i = uid()
        run(self.c, """insert into members(id,name,display,pw,lvl,parent,prefs,ts)
            values(%s,%s,'fixture','!',%s,%s,'{}',%s)""", i, i, level, parent, now())
        run(self.c, "insert into logins values(%s,%s,%s)", sha(i), i, now()+600000)
        return i

    def request(self, actor, path, data=None, status=200, method=None):
        self.client.cookies.clear()
        if actor:
            self.client.cookies.set("fac4", actor)
        r = self.client.request(method or ("POST" if data is not None else "GET"),
                                "/api/" + path, json=data)
        self.assertEqual(r.status_code, status, (path, r.status_code))
        return r.json()

    def test_members(self):
        call = self.request
        code = call(self.owner, "invite", dict(label="test", days=0, single=False))
        copy = "invite/" + code["id"] + "/copy"
        self.assertEqual(call(self.owner, copy, {})["token"], code["token"])
        call(self.other, copy, {}, 403)
        call(self.member, "invite", {}, 403)
        call(self.member, "invite", status=403)
        first = call(self.owner, "invite")[0]
        self.assertIsNone(first["expiry"])
        self.assertNotIn(code["token"], str(first))
        people = []
        for _ in range(3):
            name, pw = uid(), uid()
            data = dict(email=name+"@example.com", name=name, display="Test",
                        password=pw, confirm=pw, token=code["token"])
            call(None, "register/code", data)
            people.append(dict(data, pin=self.mail[data["email"]]))
        call(None, "register", dict(people[0], pin=""), 422)
        for account in people[:2]:
            call(None, "register", account)
            self.assertEqual(one(self.c, "select parent,lvl from members where name=%s",
                             account["name"]), dict(parent=self.owner, lvl=2))
        self.assertEqual(call(self.owner, "invite")[0]["used_count"], 2)
        call(self.other, "invite/"+code["id"], status=403, method="DELETE")
        call(self.owner, "invite/"+code["id"], method="DELETE")
        call(None, "register", people[2], 422)
        call(None, "register/code", people[2], 422)
        self.assertEqual(call(self.owner, "invite")[0]["state"], "revoked")
        call(self.root, "invite", {"days": 0, "single":False}, 422)
        call(self.root, "invite", {})
        self.assertTrue(call(self.root, "invite")[0]["single_use"])

    def test_groups(self):
        call = self.request
        self.request(self.guest, self.url, {}, 403)
        code = call(self.owner, self.url, dict(single=False, days=30))
        call(self.other, "groups/join", code)
        call(self.guest, "groups/join", code)
        self.assertEqual(call(self.owner, self.url)[0]["used_count"], 2)
        call(self.owner, "groups/"+self.owner+"/member", dict(id=self.guest,action="remove"))
        call(self.guest, "groups/join", code, 403)
        call(self.owner, self.url+"/"+code["id"], method="DELETE")
        self.assertEqual(spaces.role(self.c, self.other, self.owner), 2)
        fresh = call(self.owner, self.url, dict(single=True, days=1))
        call(self.guest, "groups/join", fresh)
        call(self.root, "groups/join", fresh, 403)
        self.assertEqual(call(self.owner, self.url)[0]["state"], "used")

    def test_unified_membership(self):
        call = self.request
        gid = call(self.owner,"groups",{"name":"Secondary"})["id"]
        path = "groups/"+gid+"/invite"
        invite = call(self.owner,path,dict(single=False,days=30))
        token = "https://test.invalid/#/invite/"+invite["token"]
        data = dict(token=token,email=uid()+"@example.com")
        self.assertEqual(call(None,"invitations/preview",data)["gid"],gid)
        call(None,"register/code",data)
        name,pw = uid(),uid()
        call(None,"register",dict(data,name=name,display="Test",password=pw,
             confirm=pw,pin=self.mail[data["email"]]))
        who = one(self.c,"select id,lvl from members where name=%s",name)
        self.assertEqual(who["lvl"],2)
        self.assertEqual(spaces.role(self.c,who["id"],gid),2)
        self.assertIsNone(spaces.role(self.c,who["id"],self.owner))
        self.assertEqual(governance.group(self.c,who["id"]),gid)
        call(self.guest,"groups/join",data)
        call(self.guest,"groups/join",data,403)
        prefix = path+"/"+invite["id"]
        for actor in [self.other,self.guest]:
            call(actor,path,status=403)
            call(actor,path,{},403)
            call(actor,prefix+"/history",status=403)
            call(actor,prefix+"/copy",{},403)
            call(actor,prefix,status=403,method="DELETE")
            call(actor,"groups/accounts",status=403)
        call(self.guest,"groups/"+gid+"/member",dict(id=self.guest,action="promote"),403)
        used = call(self.owner,prefix+"/history")
        self.assertEqual(sorted(x["via"] for x in used),["join","register"])
        self.assertEqual(call(self.root,path)[0]["used_count"],2)
        call(self.owner,prefix,method="DELETE")
        call(self.member,"groups/join",data,403)
        call(None,"register/code",dict(data,email=uid()+"@example.com"),422)
        self.assertEqual(spaces.role(self.c,self.guest,gid),2)

    def test_single_use_across_flows(self):
        call = self.request
        code = call(self.owner,self.url,dict(single=True,days=1))
        data = dict(token=code["token"], email=uid()+"@example.com")
        call(None,"register/code",data)
        call(self.guest,"groups/join",code)
        pw=uid()
        call(None,"register",dict(data,name=uid(),display="Test",password=pw,
             confirm=pw,pin=self.mail[data["email"]]),422)
        self.assertEqual(call(self.owner,self.url)[0]["state"],"used")
        admin = call(self.root,"invite",{})
        self.assertEqual(call(None,"invitations/preview",admin)["kind"],"admin")
        call(self.member,"groups/join",admin,403)

    def test_old_group_code_has_no_signup_rights(self):
        import secrets
        token = secrets.token_urlsafe(24)
        run(self.c, "insert into group_invites values(%s,%s,%s,%s)",sha(token),self.owner,self.owner,now()+60000)
        invitation_codes.adopt_pending(self.c)
        data = dict(token=token,email=uid()+"@example.com")
        self.assertEqual(self.request(None,"invitations/preview",data)["kind"],"join")
        self.request(None,"register/code",data,422)
        self.assertFalse(self.mail)
        self.request(self.guest,"groups/join",data)
        self.request(self.other,"groups/join",data,403)

    def test_revocation_between_email_and_signup(self):
        call = self.request
        code = call(self.owner,self.url,dict(single=False,days=0))
        data = dict(token=code["token"],email=uid()+"@example.com")
        call(None,"register/code",data)
        call(self.owner,self.url+"/"+code["id"],method="DELETE")
        pw=uid()
        name=uid()
        call(None,"register",dict(data,pin=self.mail[data["email"]],name=name,
            display="Test",password=pw,confirm=pw),422)
        self.assertIsNone(one(self.c,"select id from members where name=%s",name))

    def test_legacy(self):
        import secrets
        token = secrets.token_urlsafe(24)
        run(self.c, "insert into invites values(%s,%s,2,%s)", sha(token), self.owner, now()+60000)
        address = uid()+"@example.com"
        msg = mailauth.issue(self.c, "signup", sha(token), self.owner, address)
        invitation_codes.adopt_pending(self.c)
        invitation_codes.adopt_pending(self.c)
        listing = self.request(self.owner, "invite")
        self.assertEqual(len(listing), 1)
        self.assertFalse(listing[0]["copyable"])
        pw = uid()
        self.request(None, "register", dict(token=token, pin=msg[-1], email=address,
                     name=uid(), display="Test", password=pw, confirm=pw))
        self.assertFalse(one(self.c, "select 1 from invites where token=%s", sha(token)))

    def test_expiry_and_admin(self):
        call = self.request
        code = call(self.owner, "invite", dict(days=7, single=False))
        with patch.object(invitation_codes, "now", return_value=now()+8*86400000), \
             patch.object(mailauth, "now", return_value=now()+8*86400000):
            self.assertEqual(call(self.owner, "invite")[0]["state"], "expired")
            call(self.owner, "invite/"+code["id"]+"/copy", {}, 409)
            call(None, "register/code", dict(token=code["token"], email="test@example.com"), 422)
        legacy_client = call(self.owner, "invite", {})
        item = next(x for x in call(self.owner, "invite") if x["id"] == legacy_client["id"])
        self.assertTrue(item["single_use"])
        self.assertLessEqual(item["expiry"] - now(), 86400000)

    def test_sharing(self):
        call = self.request
        model = db.uid()
        run(self.c, """insert into assets(id,owner,kind,name,data,cred,updated)
             values(%s,%s,'model','Test',%s,'',%s)""", model, self.owner,
             db.dump(dict(protocol="chat", model="test", url="https://fixture.invalid")), now())
        governance.index_asset(self.c, model)
        share = dict(id=model, audience="domain",target=self.owner)
        call(self.owner, "grants", dict(share, target=self.other), 403)
        call(self.owner, "grants", dict(share, audience="user",target=self.guest), 403)
        for audience,target in [("domain",self.owner),("user",self.member)]:
            grant = call(self.owner, "grants", dict(share, audience=audience,target=target))["id"]
            def connections(person):
                items = []
                governance.catalog(self.c, spaces.select(self.c, dict(id=person,lvl=2), "organization"), items)
                return [x for x in items if x["id"] == grant]
            visible = connections(self.member)
            self.assertEqual(len(visible), 1)
            self.assertNotIn("url", visible[0]["data"])
            self.assertNotIn("cred", visible[0])
            self.assertFalse(connections(self.guest))
            call(self.member, "grants/"+grant, method="DELETE", status=403)
            call(self.owner, "grants/"+grant, method="DELETE")
            self.assertFalse(connections(self.member))
