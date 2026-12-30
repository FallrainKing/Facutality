"""Run only against disposable MySQL. All test data is rolled back."""

from contextlib import nullcontext
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
import governance
import plaza
from db import create, dump, engine, init, now, run, sha, uid


def test_cards():
    init()
    with (
        engine.connect() as c,
        patch.object(api, "tx", lambda: nullcontext(c)),
        patch.object(plaza, "tx", lambda: nullcontext(c)),
    ):

        def member(level, parent=None):
            person, token = uid(), uid()
            run(
                c,
                "insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,'内部姓名','!',%s,%s,'{}',%s)",
                person,
                person + "@example.invalid",
                level,
                parent,
                now(),
            )
            run(
                c,
                "insert into logins values(%s,%s,%s)",
                sha(token),
                person,
                now() + 60000,
            )
            client = TestClient(api.app)
            client.cookies.set("fac4", token)
            return person, client

        root, supervisor = member(0)
        group, reviewer = member(1, root)
        owner, author = member(2, group)
        peer_id, peer = member(2, group)
        guest = TestClient(api.app)
        governance.membership(c)
        run(c, "update domains set name='计量课题组' where id=%s", group)

        skill = create(c, owner, "skill", "单位换算", {"prompt": "复核量纲和单位"})
        host, expert = [
            create(c, owner, "expert", name, {"role": name, "skills": [skill]})
            for name in ("主持", "数据复核员")
        ]
        team = create(
            c,
            owner,
            "team",
            "复核组",
            {"host": host, "experts": [expert], "rounds": 2, "parallel": 1},
        )
        group_grant = {"id": team, "audience": "domain", "target": group}
        grant = author.post("/api/grants", json=group_grant)
        assert grant.is_success, grant.text
        shared = [x for x in peer.get("/api/desk").json()["items"] if x.get("shared")]
        assert len(shared) == 4
        assert all(
            x["publisher"] == "计量课题组"
            and x["scope"] == "group"
            and x["description"]
            for x in shared
        )
        assert all(k not in dump(shared) for k in (owner, "内部姓名", "复核量纲和单位"))
        assert not peer.get("/api/desk", headers={"X-Workspace": "personal"}).json()[
            "items"
        ]
        assert (
            author.post(
                "/api/grants", json={"id": skill, "audience": "all"}
            ).status_code
            == 422
        )
        print("PASS group cards use only shared names and hide Skill prompts")

        team_card = {"publisher": "复核小组", "description": "分别核对数据与结论。"}
        assert author.post("/api/grants", json=group_grant | team_card).is_success
        grants = author.get("/api/desk").json()["grants"]
        own_card = next(g for g in grants if g["asset"] == team)
        assert team_card.items() <= own_card.items()
        assert own_card["version"] == 1 and own_card["title"] == "复核组"
        assert not peer.get("/api/desk").json()["grants"]
        shared = peer.get("/api/desk").json()["items"]
        assert len(shared) == 4
        for item in shared:
            if item["kind"] == "team":
                assert team_card.items() <= item.items()
                assert team_card.keys().isdisjoint(item["data"])
            else:
                assert item["publisher"] != team_card["publisher"]
                assert item["description"] != team_card["description"]

        direct = {"id": skill, "audience": "user", "target": peer_id}
        note = "对照原表逐行核对计量单位。"
        grant = author.post("/api/grants", json=direct | {"description": note})
        assert grant.is_success, grant.text
        entries = peer.get("/api/desk").json()["items"]
        assert sum(item["description"] == note for item in entries) == 1
        item = next(x for x in entries if x["description"] == note)
        assert item["scope"] == "direct" and item["source"] == "定向分享"
        assert item["publisher"] == "计量课题组" and item["data"] == {}
        assert note not in reviewer.get("/api/desk").text
        assert guest.get("/api/plaza").status_code == 401
        assert author.delete("/api/grants/" + grant.json()["id"]).is_success
        assert note not in peer.get("/api/desk").text
        print("PASS optional grant metadata is specific to the root and recipient")

        base = "/api/plaza"
        preview = base + "/preview/" + skill
        submit = base + "/submit/" + skill
        legacy = author.get(preview).json()
        assert (
            legacy
            == author.post(preview).json()
            == author.post(preview, json={}).json()
        )
        for bad in [
            {"publisher": "x" * 61},
            {"description": "x" * 201},
            {"publisher": "name@example.invalid"},
            {"description": "https://example.invalid"},
            {"description": {}},
            {"publisher": None},
        ]:
            assert author.post(preview, json=bad).status_code == 422
            assert author.post("/api/grants", json=direct | bad).status_code == 422
        metadata = {
            "publisher": "计量研究组",
            "description": "检查数值和单位是否一致。",
        }
        candidate = author.post(preview, json=metadata).json()
        assert candidate["digest"] != legacy["digest"]
        fields = dict(license="CC0-1.0", digest=candidate["digest"], **metadata)
        for key in metadata:
            assert author.post(submit, json=fields | {key: "已修改"}).status_code == 409
        rid = author.post(submit, json=fields).json()["id"]
        state = f"{base}/{rid}/state"
        review = f"{base}/review/{rid}"
        assert rid not in peer.get(base).text
        assert rid not in peer.get(base + "/manage").text
        assert peer.get(review).status_code == 403
        pending = next(
            x for x in reviewer.get(base + "/manage").json() if x["id"] == rid
        )
        assert metadata.items() <= pending.items()
        assert metadata.items() <= reviewer.get(review).json().items()
        inbox = base + "/messages"
        assert reviewer.get(inbox).json()["tasks"] == 1
        assert reviewer.post(inbox + "/read", json={"all": True}).json()["tasks"] == 1
        assert reviewer.post(state, json={"action": "reject"}).status_code == 422
        assert reviewer.post(
            state, json={"action": "reject", "reason": "补充单位"}
        ).is_success
        assert "补充单位" in author.get(base + "/manage").text
        assert reviewer.get(inbox).json()["tasks"] == 0
        rid = author.post(submit, json=fields).json()["id"]
        state = f"{base}/{rid}/state"
        assert reviewer.post(state, json={"action": "public"}).is_success
        assert reviewer.post(state, json={"action": "public"}).status_code == 409
        card = next(x for x in peer.get(base).json() if x["id"] == rid)
        assert metadata.items() <= card.items() and card["scope"] == "public"
        assert all(
            x not in dump(card)
            for x in (owner, "内部姓名", "@example.invalid", "复核量纲和单位")
        )
        assert guest.get(f"{base}/{rid}/download").status_code == 401
        assert sha(peer.get(f"{base}/{rid}/download").content) == fields["digest"]
        installed = peer.post(f"{base}/{rid}/install").json()["id"]
        assert peer.get(f"{base}/preview/{installed}").status_code == 422

        def copies(client):
            return [
                x["id"]
                for x in client.get("/api/desk").json()["items"]
                if x.get("release_id") == rid
            ]

        assert copies(peer) == [installed] and not copies(reviewer)
        assert "release_id" not in card
        assert peer.post(f"{base}/{rid}/install").json()["id"] == installed
        assert peer.delete(f"/api/assets/{installed}").is_success
        assert not copies(peer)
        new_id = peer.post(f"{base}/{rid}/install").json()["id"]
        assert new_id != installed and copies(peer) == [new_id]
        assert author.post(state, json={"action": "withdraw"}).is_success
        assert rid not in peer.get(base).text
        for asset in (skill, expert, team):
            digest = author.get(f"{base}/preview/{asset}").json()["digest"]
            rid = author.post(
                f"{base}/submit/{asset}", json={"license": "CC0-1.0", "digest": digest}
            ).json()["id"]
            assert reviewer.post(
                f"{base}/{rid}/state", json={"action": "public"}
            ).is_success
            card = next(x for x in peer.get(base).json() if x["id"] == rid)
            assert card["publisher"] == "匿名发布者" and card["description"]
        print(
            "PASS digest, reviewed metadata, legacy anonymity, withdrawal and re-publication guard"
        )

        own = create(c, group, "skill", "发布示例", {"prompt": "检查摘要"})
        pr = reviewer.post(base + "/preview/" + own, json={"gid": group}).json()
        assert pr["direct"]
        submission = {
            "license": "CC0-1.0",
            "digest": pr["digest"],
            "gid": group,
            "direct": True,
        }
        other, outsider = member(1, root)
        governance.membership(c)
        assert (
            reviewer.post(
                base + "/submit/" + own, json=submission | {"gid": other}
            ).status_code
            == 403
        )
        assert (
            reviewer.post(
                base + "/submit/" + own, json=submission | {"direct": False}
            ).status_code
            == 409
        )
        pub = reviewer.post(base + "/submit/" + own, json=submission).json()
        assert pub["direct"] and pub["id"] in peer.get(base).text
        assert (
            "发布成功" in reviewer.get(inbox).text
            and "本组新上架" in peer.get(inbox).text
        )
        assert (
            pub["id"] not in outsider.get(inbox).text
            and pub["id"] not in supervisor.get(inbox).text
        )
        assert not supervisor.get(inbox).json()["tasks"]
        assert (
            reviewer.post(base + "/submit/" + own, json=submission).status_code == 422
        )
        run(c, "insert into group_members values(%s,%s,2,1)", other, group)
        pending = reviewer.post(
            base + "/submit/" + own,
            json=submission
            | {
                "gid": other,
                "direct": False,
                "description": "补充",
                "digest": reviewer.post(
                    base + "/preview/" + own, json={"description": "补充", "gid": other}
                ).json()["digest"],
            },
        ).json()
        assert not pending["direct"]
        assert outsider.get(inbox).json()["tasks"] == 1
        assert (
            reviewer.post(
                base + "/" + pending["id"] + "/state", json={"action": "public"}
            ).status_code
            == 403
        )
        assert pub["id"] in peer.get(base).text
        assert outsider.post(
            base + "/" + pending["id"] + "/state", json={"action": "public"}
        ).is_success
        assert pub["id"] not in peer.get(base).text
        print("PASS direct publication, inbox, group role isolation and replacement")


if __name__ == "__main__":
    test_cards()
