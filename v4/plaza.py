"""Text-only, immutable releases. Never serialize a private catalog record to guests."""

import base64, notices, spaces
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
    "release_flags(release_id char(24),reporter char(24),reason longtext,ts bigint,closed bool default 0,primary key(release_id,reporter))",
    "publication_scope(rid char(24) primary key,gid char(24),mode varchar(12),reason longtext,decided bigint,index(gid))",
    "publication_actions(id char(24) primary key,rid char(24),actor char(24),action varchar(20),ts bigint,index(rid))",
    "releases(id char(24) primary key, author char(24), source_id char(24), title varchar(120), kind varchar(12), version int, state varchar(16), digest char(64), body mediumtext, reviewer char(24), ts bigint, unique(source_id,version), index(state,ts), index(author))",
    "release_installs(person char(24), release_id char(24), asset_id char(24), ts bigint, primary key(person,release_id))",
]

SENSITIVE = re.compile(
    r"https?://|(?:/Users/|/home/|/run/secrets/|[a-z]:\\)|(?:sk-|ghp_|github_pat_)\S{8,}|"
    r"\b(?:bearer\s+|(?:api[_ -]?key|token|password|secret)\s*[:=])|-----BEGIN .*KEY|"
    # Only the character adjoining @ is needed for this boolean test. Trying
    # every suffix of a long unbroken prompt would take quadratic time.
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|[\w.+-]@[\w.-]+\.\w+|\b[0-9a-f]{24,}\b",
    re.I,
)


# Project just the reviewed card fields, never the author account or full package.
# In v1 the root is the last node. Older packages have no explicit card metadata.
CARD_FIELDS = """
    id,kind,title,version,'public' as scope,
    coalesce(json_unquote(json_extract(body,'$.publisher')), '匿名发布者') as publisher,
    coalesce(json_unquote(json_extract(body,'$.description')),
        case kind
            when 'team' then concat('1 位主持人与 ',
                json_length(body,'$.resources[last].spec.experts'), ' 位专家协作审查。')
            when 'expert' then concat('结合 ',
                json_length(body,'$.resources[last].spec.skills'), ' 项 Skill 执行审查。')
            when 'skill' then left(json_unquote(
                json_extract(body,'$.resources[last].spec.prompt')), 120)
        end
    ) as description
"""


def card_metadata(fields):
    result = {}
    for key, label, limit in (
        ("publisher", "署名", 60),
        ("description", "简介", 200),
    ):
        value = fields.get(key, "")
        require(
            isinstance(value, str) and len(value) <= limit, f"{label}最多 {limit} 字"
        )
        value = " ".join(value.split())
        if value:
            require(
                value.isprintable() and not SENSITIVE.search(value),
                f"{label}可能含地址或敏感信息，请修改后再分享",
            )
            result[key] = value
    return result


def package(c, owner, root, fields=None):
    metadata = card_metadata(fields or {})
    seen, nodes = {}, []

    def walk(i, expected=None):
        if i in seen:
            return seen[i]
        a = asset(c, owner, i, expected)
        require(
            not one(c, "select 1 from release_assets where asset_id=%s", i),
            "已安装的依赖请通过原作者版本分享",
        )
        d, kind = a["data"], a["kind"]
        require(kind in ("skill", "expert", "team"), "模型不能公开")
        if kind == "skill":
            require(
                not d.get("script")
                and not d.get("native")
                and not d.get("package", {}).get("extras")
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
        dict(
            format="factuality/1",
            license="CC0-1.0",
            root=root_index,
            resources=nodes,
            **metadata,
        )
    )
    return body


def migrate(c):
    # Retain old release bodies byte for byte. No consent to direct publication is implied.
    for a in rows(
        c,
        """select r.id,r.state,r.author from releases r left join publication_scope p on p.rid=r.id
                         where p.rid is null for update""",
    ):
        groups = rows(
            c, "select gid from group_members where person=%s and active", a["author"]
        )
        gid = groups[0]["gid"] if len(groups) == 1 else None
        run(
            c,
            "insert into publication_scope(rid,gid,mode) values(%s,%s,'legacy')",
            a["id"],
            gid,
        )
        if a["state"] == "pending":
            notices.send(c, a["author"], "legacy", a["id"])


def publication_role(c, u, x, lock=False):
    gid = x.get("gid", u.get("space"))
    require(
        isinstance(gid, str) and re.fullmatch("[0-9a-f]{24}", gid), "请选择提交课题组"
    )
    role = check(
        one(
            c,
            """select g.role_id from group_members g join domains d on d.id=g.gid
        join members m on m.id=g.person where g.person=%s and g.gid=%s and g.active and m.active and d.active"""
            + (" for update" if lock else ""),
            u["id"],
            gid,
        ),
        "请先加入该课题组",
    )
    return gid, role["role_id"] == 1


def listed(c, rid, gid, owner, direct):
    run(
        c,
        """update releases old join releases cur on cur.source_id=old.source_id
        set old.state='superseded' where cur.id=%s and old.id<>cur.id and old.state='public'""",
        rid,
    )
    notices.send(c, owner, "direct" if direct else "public", rid, gid)
    if direct:
        notices.share(c, owner, "listed", rid, gid)


def submit(c, u, i, digest, fields):
    owner = u["id"]
    gid, direct = publication_role(c, u, fields, True)
    check(fields.get("direct", False) is direct, "发布权限已变化，请重新预览", 409)
    check(one(c, "select id from assets where id=%s and owner=%s for update", i, owner))
    body = package(c, owner, i, fields)
    check(sha(body) == digest, "内容已更改，请重新预览", 409)
    a = json.loads(body)["resources"][-1]
    prev = one(
        c,
        "select id,state,version from releases where source_id=%s order by version desc limit 1 for update",
        i,
    )
    if prev and prev["state"] == "pending":
        legacy = one(c, "select mode from publication_scope where rid=%s", prev["id"])
        require(
            legacy
            and legacy["mode"] == "legacy"
            and fields.get("replace") == prev["id"],
            "该资源正在审核，请先在发布管理查看",
        )
        run(c, "update releases set state='withdraw' where id=%s", prev["id"])
        run(c, "delete from inbox where event='legacy' and ref_id=%s", prev["id"])
    elif fields.get("replace"):
        check(False, "申请状态已变更", 409)
    if prev and prev["state"] == "public":
        require(
            not one(
                c,
                "select id from releases where id=%s and digest=%s",
                prev["id"],
                digest,
            ),
            "该内容已公开",
        )
    version = prev["version"] + 1 if prev else 1
    rid = uid()
    run(
        c,
        "insert into releases values(%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL,%s)",
        rid,
        owner,
        i,
        a["name"],
        a["kind"],
        version,
        "public" if direct else "pending",
        digest,
        body,
        now(),
    )
    run(
        c,
        "insert into publication_scope(rid,gid,mode,decided) values(%s,%s,%s,%s)",
        rid,
        gid,
        "direct" if direct else "review",
        now() if direct else None,
    )
    if direct:
        listed(c, rid, gid, owner, True)
    else:
        require(
            notices.dispatch(c, rid, gid, owner), "暂无可审核的管理员，请联系组织负责人"
        )
    trace("release.direct" if direct else "release.submitted", release=rid, owner=owner)
    return dict(id=rid, direct=direct)


def moderate(c, u, rid, action, reason):
    person = u["id"]
    a = check(
        one(
            c,
            """select r.*,p.gid,p.mode from releases r join publication_scope p on r.id=p.rid
                      where r.id=%s for update""",
            rid,
        )
    )
    owner = a["author"]
    gid = a["gid"]
    if action in ("ban", "dismiss"):
        check(
            u["lvl"] == 0 and owner != person and a["state"] in ("public", "withdraw")
        )
        run(c, "update release_flags set closed=1 where release_id=%s", rid)
        run(c, "delete from inbox where event='flag' and ref_id=%s", rid)
        if action == "dismiss":
            return
    elif action == "withdraw":
        check(person == owner and a["state"] in ("pending", "public"))
        run(c, "delete from inbox where event='legacy' and ref_id=%s", rid)
    else:
        check(
            action in ("public", "reject") and a["mode"] == "review" and person != owner
        )
        check(person in notices.audience(c, gid, owner))
        check(a["state"] == "pending", "该申请已处理，请刷新", 409)
        require(
            isinstance(reason, str)
            and len(reason) <= 131072
            and (action != "reject" or reason.strip()),
            "请填写退回原因，最多 131072 字",
        )
        run(
            c,
            "update publication_scope set reason=%s,decided=%s where rid=%s",
            reason.strip(),
            now(),
            rid,
        )
        run(c, "update releases set reviewer=%s where id=%s", person, rid)
    run(c, "delete from inbox where ref_id=%s and event='review'", rid)
    run(c, "update releases set state=%s where id=%s", action, rid)
    run(
        c,
        "insert into publication_actions values(%s,%s,%s,%s,%s)",
        uid(),
        rid,
        person,
        action,
        now(),
    )
    if action == "public":
        listed(c, rid, gid, owner, False)
    else:
        notices.send(c, owner, action, rid, gid)
    trace("release." + action, release=rid, owner=person)


def management(c, u, rid=None):
    person = u["id"]
    q = f"""select {CARD_FIELDS}, state,author=%s as mine,ts,
        if(author=%s,source_id,null) source,p.gid,p.mode,p.reason,p.decided,
        (select name from domains where id=p.gid) group_name,
        exists(select 1 from release_flags f where f.release_id=r.id and not closed) flags,
        (reviewer <=> %s) handled from releases r join publication_scope p on r.id=p.rid
        where (author=%s or
        (exists(select 1 from inbox n where n.person=%s and n.ref_id=r.id and n.event='review') and state='pending') or
        (reviewer=%s and exists(select 1 from group_members g where g.gid=p.gid and g.person=%s and g.active and g.role_id=1)) or
        (%s=0 and (reviewer=%s or exists(select 1 from release_flags f where f.release_id=r.id and not closed))))"""
    result = rows(
        c,
        q + (" and r.id=%s" if rid else "") + " order by ts desc",
        person,
        person,
        person,
        person,
        person,
        person,
        person,
        u["lvl"],
        person,
        *([rid] if rid else []),
    )
    for a in result:
        if u["lvl"] != 0 or a["mine"]:
            a["flags"] = 0
    return result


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
    def listing(u=auth):
        with tx() as c:
            return rows(
                c,
                f"select {CARD_FIELDS},ts from releases where state='public' order by ts desc, id desc",
            )

    @r.get("/manage")
    def manage(u=auth):
        with tx() as c:
            return management(c, u)

    @r.get("/messages")
    def messages(summary: bool = False, u=auth):
        with tx() as c:
            return notices.counts(c, u) if summary else notices.listing(c, u)

    @r.post("/messages/read")
    def read(x: dict, u=auth):
        with tx() as c:
            if x.get("all") is True:
                run(
                    c,
                    "update inbox set seen=%s where person=%s and seen is null",
                    now(),
                    u["id"],
                )
            else:
                require(isinstance(x.get("id"), str))
                run(
                    c,
                    "update inbox set seen=%s where person=%s and id=%s",
                    now(),
                    u["id"],
                    x["id"],
                )
            return notices.listing(c, u)

    @r.post("/{rid}/flag")
    def report(rid: str, x: dict, u=auth):
        reason = str(x.get("reason", "")).strip()
        require(0 < len(reason) <= 131072)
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
            for m in rows(
                c,
                "select id from members where lvl=0 and active and id<>(select author from releases where id=%s)",
                rid,
            ):
                notices.send(c, m["id"], "flag", rid)
        return {"ok": True}

    @r.get("/preview/{i}")
    @r.post("/preview/{i}")
    def preview(i: str, x: dict | None = None, u=auth):
        with tx() as c:
            body = package(c, u["id"], i, x)
            result = dict(body=json.loads(body), digest=sha(body))
            if x and x.get("gid"):
                result["gid"], result["direct"] = publication_role(c, u, x)
            return result

    @r.post("/submit/{i}")
    def publish(i: str, x: dict, u=auth):
        require(x.get("license") == "CC0-1.0", "请确认分发许可")
        with tx() as c:
            return submit(c, u, i, x.get("digest"), x)

    @r.get("/review/{rid}")
    def review(rid: str, u=auth):
        with tx() as c:
            a = check(one(c, "select author,body,state from releases where id=%s", rid))
            check(management(c, u, rid))
            doc = json.loads(a["body"])
            if a["author"] != u["id"] and u["lvl"] == 0:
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
            moderate(c, u, rid, x.get("action"), x.get("reason", ""))
        return {"ok": True}

    @r.get("/{rid}/download")
    def download(rid: str, u=auth):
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
