"""Run inside the service image after migration. All SQL test data rolls back."""

import unittest, tempfile, contextlib
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
from v3.server import api, worker
from v3.server.core import (
    engine,
    domain,
    user,
    uid,
    password,
    run,
    one,
    hashstr,
    dump,
    now,
)


class Review(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        c = self.c = self.stack.enter_context(engine.connect())
        c.begin()
        store = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for m in (api, worker):
            self.stack.enter_context(
                patch.object(m, "tx", lambda: contextlib.nullcontext(c))
            )
            self.stack.enter_context(patch.object(m, "path", store))
        self.d = domain(c, uid())
        other = domain(c, uid())
        self.root, self.ad, self.author, self.other, self.peer = [
            self.client(d, l)
            for d, l in [(None, 0), (self.d, 1), (self.d, 2), (other, 1), (self.d, 2)]
        ]
        self.doc = dump(
            {
                "type": "doc",
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "test"}]}
                ],
            }
        )

    def client(self, d, l):
        key = uid()
        i = user(self.c, d, uid(), password(uid()), l)
        run(
            self.c,
            "insert into logins values(%s,%s,%s,'login')",
            hashstr(key),
            i,
            now() + 60000,
        )
        return self.stack.enter_context(
            TestClient(
                api.app,
                base_url="https://testserver",
                cookies={"fac3": key},
                headers={"x-facutality": "1"},
            )
        )

    def send(self, p, kind="upload", **opts):
        return p.post(
            "/api/submit",
            data={
                "kind": kind,
                "token": uid(),
                "body": self.doc,
                "version": "1",
                **opts,
            },
            files={"files": ("example.txt", b"hello")},
        )

    def test_isolation_decisions(self):
        token = uid()
        s = self.send(self.author, title="Example", token=token).json()["id"]
        self.assertEqual(
            self.send(self.author, title="Example", token=token).json()["id"], s
        )
        path = "/api/thread/" + s
        detail = self.ad.get(path).json()
        self.assertEqual(len(detail["jobs"]), 1)
        self.assertEqual(detail["jobs"][0]["state"], "failed")
        j = detail["jobs"][0]["id"]
        f = detail["posts"][0]["files"][0]["id"]
        self.assertEqual(
            set(self.author.get(path).json()["jobs"][0]), {"state", "num", "error"}
        )
        for p in (self.other, self.peer):
            for route in (path, "/api/files/" + f, "/api/run/" + j, "/api/bundle/" + j):
                self.assertIn(p.get(route).status_code, (403, 404))
            self.assertEqual(self.send(p, "reply", id=s).status_code, 404)
        self.assertEqual(self.root.get(path).status_code, 200)
        self.assertEqual(self.send(self.author, "approved", id=s).status_code, 403)
        self.assertEqual(self.send(self.ad, "questioned", id=s).status_code, 200)
        self.assertEqual(self.send(self.author, "reply", id=s).status_code, 200)
        self.assertEqual(len(self.ad.get(path).json()["jobs"]), 1)
        self.assertEqual(self.send(self.author, id=s).status_code, 200)
        self.assertEqual(self.send(self.ad, "approved", id=s).status_code, 400)
        self.assertEqual(
            self.send(self.ad, "approved", id=s, version=2).status_code, 200
        )
        self.assertEqual(
            self.send(self.author, "reply", id=s, version=2).status_code, 400
        )

    def test_package_and_snapshot(self):
        ids = self.ad.post(
            "/api/import", files={"files": ("SKILL.md", b"Check abstract")}
        ).json()
        sid = ids[0]
        run(
            self.c,
            "insert into bundles values(%s,%s,%s,%s)",
            sid,
            "scripts/check.py",
            b"pass",
            0o755,
        )
        self.assertEqual(self.other.get("/api/skill/" + sid).status_code, 403)
        self.assertEqual(
            self.other.post("/api/library/" + sid + "/select", json={}).status_code, 403
        )
        self.assertEqual(
            self.ad.post("/api/library/" + sid + "/select", json={}).status_code, 200
        )
        s = self.send(self.author, title="Test").json()["id"]
        ver = one(self.c, "select id from versions where submission=%s", s)["id"]
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp)
            worker.prepare(
                {"domain": self.d, "skill": sid, "version_id": ver},
                w,
                {"prompt": "Edited"},
            )
            self.assertEqual((w / "skills/1/SKILL.md").read_text(), "Edited")
            self.assertTrue((w / "skills/1/scripts/check.py").stat().st_mode & 0o111)

    def test_tree_and_revocation(self):
        other = self.other.get("/api/home").json()["me"]
        author = self.author.get("/api/home").json()["me"]
        self.assertEqual(self.ad.post("/api/tree/toggle", json=other).status_code, 403)
        self.assertEqual(self.author.post("/api/tree/domain", json={}).status_code, 403)
        self.assertEqual(
            self.ad.post(
                "/api/tree/reset", json={**author, "password": uid()}
            ).status_code,
            200,
        )
        self.assertEqual(self.author.get("/api/home").status_code, 401)

    def test_private_workspace(self):
        i = self.send(self.author, title="Private").json()["id"]
        path = "/api/work/" + i + "/"
        j = self.ad.get("/api/thread/" + i).json()["jobs"][0]["id"]
        self.assertEqual(
            self.ad.post(path + "note", json={"body": "private-canary"}).status_code,
            200,
        )
        self.assertIn("private-canary", self.root.get("/api/home").text)
        for p in (self.author, self.peer, self.other):
            self.assertNotIn("private-canary", p.get("/api/home").text)
            self.assertNotIn("private-canary", p.get("/api/thread/" + i).text)
            for op in ["note", "owner", "ask", "annotate"]:
                self.assertIn(
                    p.post(path + op, json={"job": j}).status_code, (403, 404)
                )
        for p in (self.ad, self.root):
            for url in ("/api/run/" + j, "/api/metrics", "/api/stats"):
                self.assertEqual(p.get(url).status_code, 200)
        self.assertEqual(self.author.get("/api/metrics").status_code, 403)
        self.assertEqual(
            self.author.post(path + "read", json={"stamp": now()}).status_code, 200
        )

    def test_recycle(self):
        b = self.author.get("/api/home").json()["me"]
        b.update(display_name="Pen", real_name="Private")
        self.assertEqual(self.ad.post("/api/tree/edit", json=b).status_code, 200)
        self.assertIn("Private", self.ad.get("/api/tree").text)
        self.assertNotIn("Private", self.other.get("/api/tree").text)
        for op in ("delete", "restore", "toggle"):
            self.assertEqual(self.ad.post("/api/tree/" + op, json=b).status_code, 200)
        self.assertEqual(self.author.get("/api/home").status_code, 401)

    def test_delivery(self):
        from v3.server.delivery import outputs

        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp)
            out = w / "output"
            out.mkdir()
            skill = w / "skills/1"
            skill.mkdir(parents=True)
            source = {"file": "01.pdf", "sha256": "a" * 64}
            files = [{"id": "x", "alias": "01.pdf", "sha": "a" * 64}]

            def card():
                return outputs(w, "## Concern F-001｜Test", files)[0]

            self.assertEqual(card()["mode"], "basic")
            p = dict(
                schema_version="1.1",
                source=source,
                title="test",
                authors=[],
                affiliations=[],
                abstract=None,
                provenance={
                    k: dict(status="missing", note="test", pages=[1], method="none")
                    for k in ["title", "authors", "affiliations", "abstract"]
                },
            )
            p["provenance"]["title"].update(status="found", method="text")
            (out / "paper.json").write_text(dump(p))
            self.assertEqual(card()["paper"]["title"], "test")
            (skill / "ruleset.json").write_text(
                dump(
                    dict(
                        ruleset_version="1",
                        rules=[dict(id="R", title="example", required=True)],
                    )
                )
            )
            r = dict(
                schema_version="1.1",
                source=source,
                ruleset_version="1",
                summary="check",
                limitations=[],
                rules=[
                    dict(id="R", status="verified", reason="source", evidence_ids=["E"])
                ],
                evidence=[
                    dict(
                        **source, id="E", label="test", page=1, rects=[[0, 0, 0.1, 0.2]]
                    )
                ],
                findings=[
                    dict(
                        id="F-001",
                        title="Test",
                        category="risk",
                        rule_ids=["R"],
                        question="?",
                        evidence_ids=["E"],
                    )
                ],
            )
            (out / "review.json").write_text(dump(r))
            self.assertEqual(card()["coverage"], "declared")
            from v3.server.delivery import publish

            i = self.send(self.author, title="Example").json()["id"]
            row = one(
                self.c,
                "select j.* from jobs j join versions v on j.version_id=v.id where v.submission=%s",
                i,
            )
            run(
                self.c,
                "update attachments a join posts p on a.post=p.id set a.alias='01.pdf',a.sha=%s where p.submission=%s",
                source["sha256"],
                i,
            )
            p["authors"] = [dict(id="a", name="example", affiliation_ids=["u"])]
            p["affiliations"] = [dict(id="u", name="institute")]
            for field in ("authors", "affiliations"):
                p["provenance"][field].update(status="found", method="text")
            (out / "paper.json").write_text(dump(p))
            publish(self.c, row, w, {"formal": "## Concern F-001｜Test"})
            self.assertTrue(
                one(
                    self.c,
                    "select * from paper_author_affiliations a join review_results r on r.metadata_id=a.metadata_id where job=%s",
                    row["id"],
                )
            )
            self.assertEqual(
                self.ad.get("/api/run/" + row["id"]).json()["card"]["paper"]["authors"][
                    0
                ]["name"],
                "example",
            )
            self.assertNotIn("authors", self.author.get("/api/thread/" + i).text)
            self.assertEqual(self.author.get("/api/run/" + row["id"]).status_code, 403)
            (out / "paper.json").write_text("{}")
            self.assertNotIn("paper", card())
            self.assertEqual(card()["evidence"][0]["page"], 1)
            r["rules"] = []
            (out / "review.json").write_text(dump(r))
            self.assertEqual(card()["mode"], "basic")
            self.assertEqual(len(card()["warnings"]), 2)

    def test_empty_response(self):
        from app.session_wire import unpack, GatewayError

        for raw in (
            '{"status":"completed","output":[]}',
            'data: {"type":"response.completed"}',
            'data: {"type":"response.output_text.delta","delta":"x"}',
        ):
            with self.assertRaises(GatewayError):
                unpack(raw, "responses", {}, True)
