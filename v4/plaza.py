"""Text-only, immutable releases. Never serialize a private catalog record to guests."""

import base64
import re

from fastapi import APIRouter, Response
from db import (
    asset,
    check,
    create,
    dump,
    json,
    now,
    one,
    require,
    rows,
    run,
    sha,
    trace,
    tx,
    uid,
)
from resources import clean
from contracts import manifest

SCHEMA = [
    "release_assets(asset_id char(24) primary key,release_id char(24),index(release_id))",
    "release_flags(release_id char(24),reporter char(24),reason varchar(500),ts bigint,closed bool default 0,primary key(release_id,reporter))",
    "publication_reviewers(person char(24) primary key)",
    "releases(id char(24) primary key, author char(24), source_id char(24), title varchar(120), kind varchar(12), version int, state varchar(16), digest char(64), body mediumtext, reviewer char(24), ts bigint, unique(source_id,version), index(state,ts), index(author))",
    "release_installs(person char(24), release_id char(24), asset_id char(24), ts bigint, primary key(person,release_id))",
]

SENSITIVE = re.compile(
    r"https?://|(?:/Users/|/home/|/run/secrets/|[a-z]:\\)|(?:sk-|ghp_|github_pat_)\S{8,}|"
    r"\b(?:bearer\s+|(?:api[_ -]?key|token|password|secret)\s*[:=])|-----BEGIN .*KEY|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|[\w.+-]+@[\w.-]+\.\w+|\b[0-9a-f]{24,}\b",
    re.I,
)


def package(c, owner, root):
    seen, nodes = {}, []

    def walk(i, expected=None):
        if i in seen:
            return seen[i]
        require(
            not one(c, "select 1 from release_assets where asset_id=%s", i),
            "已安装的依赖请通过原作者版本分享",
        )
        a = asset(c, owner, i, expected)
        d, kind = a["data"], a["kind"]
        require(kind in ("skill", "expert", "team"), "模型不能公开")
        if kind == "skill":
            require(
                not d.get("script")
                and set(d.get("archive", {})) <= {"factuality.json", "facutality.json"}
                and set(d.get("refs", {})) <= {"factuality.json", "facutality.json"},
                a["name"] + " 含脚本或附加文件，暂不支持公开",
            )
            spec = dict(prompt=d["prompt"])
            m = manifest(d)
            if m:
                require(m.mode == "model")
                spec["manifest"] = m.model_dump()
        elif kind == "expert":
            spec = dict(role=d["role"], skills=[walk(x, "skill") for x in d["skills"]])
        else:
            spec = dict(
                host=walk(d["host"], "expert"),
                experts=[walk(x, "expert") for x in d["experts"]],
                rounds=d["rounds"],
                parallel=d["parallel"],
            )
        require(
            not SENSITIVE.search(dump([a["name"], spec])),
            a["name"] + " 可能含地址或敏感信息，请修改后再发布",
        )
        seen[i] = len(nodes)
        nodes.append(dict(kind=kind, name=a["name"], revision=a["rev"], spec=spec))
        return seen[i]

    root_index = walk(root)
    body = dump(
        dict(format="factuality/1", license="CC0-1.0", root=root_index, resources=nodes)
    )
    require(len(body.encode()) <= 1000000, "公开包请控制在 1 MB 以内")
    return body


def reviewer(c, person):
    return bool(
        one(c, "select person from publication_reviewers where person=%s", person)
    )


def submit(c, owner, i, digest):
    check(one(c, "select id from assets where id=%s and owner=%s for update", i, owner))
    body = package(c, owner, i)
    check(sha(body) == digest, "内容已更改，请重新预览", 409)
    a = json.loads(body)["resources"][-1]
    prev = one(
        c, "select * from releases where source_id=%s order by version desc limit 1", i
    )
    require(not prev or prev["state"] != "pending", "该资源正在审核")
    version = prev["version"] + 1 if prev else 1
    rid = uid()
    run(
        c,
        "insert into releases values(%s,%s,%s,%s,%s,%s,'pending',%s,%s,NULL,%s)",
        rid,
        owner,
        i,
        a["name"],
        a["kind"],
        version,
        digest,
        body,
        now(),
    )
    trace("release.submitted", release=rid, owner=owner)
    return rid


def moderate(c, person, rid, action):
    a = check(one(c, "select * from releases where id=%s for update", rid))
    if action in ("ban", "dismiss"):
        check(
            reviewer(c, person)
            and a["author"] != person
            and a["state"] in ("public", "withdraw")
        )
        run(c, "update release_flags set closed=1 where release_id=%s", rid)
        if action == "dismiss":
            return
    elif action == "withdraw":
        check(a["author"] == person and a["state"] in ("pending", "public"))
    else:
        check(reviewer(c, person) and person != a["author"])
        check(a["state"] == "pending" and action in ("public", "reject"))
    run(
        c,
        "update releases set state=%s,reviewer=coalesce(reviewer,%s) where id=%s",
        action,
        person if action != "withdraw" else None,
        rid,
    )
    trace("release." + action, release=rid, owner=person)


def public(c, rid, lock=False):
    return check(
        one(
            c,
            "select body,digest from releases where id=%s and state='public'"
            + (" for update" if lock else ""),
            rid,
        ),
        "该版本未公开或已撤回",
        404,
    )


def install(c, person, rid):
    release = public(c, rid, True)
    check(sha(release["body"]) == release["digest"])
    existing = one(
        c,
        "select i.asset_id from release_installs i join assets a on a.id=i.asset_id where i.person=%s and i.release_id=%s and not a.removed",
        person,
        rid,
    )
    if existing:
        return existing["asset_id"]
    ids = []
    for node in json.loads(release["body"])["resources"]:
        kind, d = node["kind"], node["spec"]
        require(kind in ("skill", "expert", "team"))
        if kind == "expert":
            d["skills"] = [ids[k] for k in d["skills"]]
        if kind == "team":
            d["host"] = ids[d["host"]]
            d["experts"] = [ids[k] for k in d["experts"]]
        data = clean(c, person, kind, dict(data=d))
        if kind == "skill" and d.get("manifest"):
            raw = dump(d["manifest"])
            data.update(
                refs={"factuality.json": raw},
                archive={"factuality.json": base64.b64encode(raw.encode()).decode()},
            )
            require(manifest(data).mode == "model")
        ids.append(create(c, person, kind, node["name"], data))
        run(c, "insert into release_assets values(%s,%s)", ids[-1], rid)
    run(
        c,
        "replace into release_installs values(%s,%s,%s,%s)",
        person,
        rid,
        ids[-1],
        now(),
    )
    trace("release.install", release=rid, owner=person)
    return ids[-1]


def router(auth):
    r = APIRouter(prefix="/api/plaza")

    @r.get("")
    def listing():
        with tx() as c:
            return rows(
                c,
                "select id,kind,title,version,ts from releases where state='public' order by ts desc limit 200",
            )

    @r.get("/reviewers")
    def reviewers(u=auth):
        check(u["lvl"] == 0)
        with tx() as c:
            return rows(
                c,
                "select m.id,m.name,m.display,p.person is not null as enabled from members m left join publication_reviewers p on p.person=m.id where m.active and m.lvl=1 order by m.display",
            )

    @r.post("/reviewers/{person}")
    def set_reviewer(person: str, x: dict, u=auth):
        check(u["lvl"] == 0 and person != u["id"])
        require(type(x.get("enabled")) is bool)
        with tx() as c:
            check(
                one(
                    c,
                    "select id from members where id=%s and active and lvl=1 for update",
                    person,
                )
            )
            run(
                c,
                "insert ignore into publication_reviewers values(%s)"
                if x["enabled"]
                else "delete from publication_reviewers where person=%s",
                person,
            )
            trace(
                "release.reviewer", owner=u["id"], person=person, enabled=x["enabled"]
            )
        return {"ok": True}

    @r.get("/manage")
    def manage(u=auth):
        with tx() as c:
            return rows(
                c,
                "select id,kind,title,version,state,author=%s as mine,(select count(*) from release_flags f where f.release_id=r.id and not closed) flags from releases r where author=%s or (state in ('pending','public','withdraw') and %s) order by ts desc",
                u["id"],
                u["id"],
                reviewer(c, u["id"]),
            )

    @r.post("/{rid}/flag")
    def report(rid: str, x: dict, u=auth):
        reason = str(x.get("reason", "")).strip()
        require(0 < len(reason) <= 500)
        with tx() as c:
            public(c, rid)
            run(
                c,
                "replace into release_flags(release_id,reporter,reason,ts) values(%s,%s,%s,%s)",
                rid,
                u["id"],
                reason,
                now(),
            )
        return {"ok": True}

    @r.get("/preview/{i}")
    def preview(i: str, u=auth):
        with tx() as c:
            body = package(c, u["id"], i)
            return dict(body=json.loads(body), digest=sha(body))

    @r.post("/submit/{i}")
    def publish(i: str, x: dict, u=auth):
        require(x.get("license") == "CC0-1.0", "请确认分发许可")
        with tx() as c:
            return {"id": submit(c, u["id"], i, x.get("digest"))}

    @r.get("/review/{rid}")
    def review(rid: str, u=auth):
        with tx() as c:
            a = check(one(c, "select author,body,state from releases where id=%s", rid))
            check(
                a["author"] == u["id"]
                or (
                    a["state"] in ("pending", "public", "withdraw")
                    and reviewer(c, u["id"])
                )
            )
            doc = json.loads(a["body"])
            if a["author"] != u["id"]:
                doc["reports"] = [
                    v["reason"]
                    for v in rows(
                        c,
                        "select reason from release_flags where release_id=%s and not closed order by ts desc limit 20",
                        rid,
                    )
                ]
            return doc

    @r.post("/{rid}/state")
    def decide(rid: str, x: dict, u=auth):
        with tx() as c:
            moderate(c, u["id"], rid, x.get("action"))
        return {"ok": True}

    @r.get("/{rid}/download")
    def download(rid: str):
        with tx() as c:
            a = public(c, rid)
            return Response(
                a["body"],
                media_type="application/json",
                headers={
                    "Content-Disposition": "attachment; filename=factuality-resource.json"
                },
            )

    @r.post("/{rid}/install")
    def add(rid: str, u=auth):
        with tx() as c:
            return {"id": install(c, u["id"], rid)}

    return r
