"""Workspace policy. An asset ID is private. A published version is a separate handle."""

from db import *
import contracts, spaces, notices, skill_packages

SCHEMA = [
    "domains(id char(24) primary key,admin_id char(24) unique,name varchar(110),active boolean default true)",
    "membership(person char(24) primary key,domain_id char(24),index(domain_id))",
    "room_readers(room char(24),person char(24),ts bigint,primary key(room,person),index(person,room))",
    "room_domains(room char(24) primary key,domain_id char(24),index(domain_id))",
    "asset_versions(id char(24) primary key,asset_id char(24),rev int,kind varchar(12),name varchar(120),spec longtext,unique(asset_id,rev))",
    "team_experts(team_id char(24),expert_id char(24),pos int,primary key(team_id,expert_id),unique(team_id,pos),index(expert_id))",
    "expert_skills(expert_id char(24),skill_id char(24),pos int,primary key(expert_id,skill_id),unique(expert_id,pos),index(skill_id))",
    "model_connections(id char(24) primary key,owner char(24),rev int,vision bool,index(owner))",
    "resource_grants(id char(24) primary key,issuer char(24),asset_id char(24),audience varchar(16),target char(24),ts bigint,revoked bigint,index(target,revoked),index(asset_id))",
    "published_items(grant_id char(24),handle char(24),version_id char(24),links longtext,primary key(grant_id,handle),unique(handle),index(version_id))",
    "grant_cards(handle char(24) primary key,publisher varchar(60),description varchar(200))",
    "model_grants(id char(24) primary key,issuer char(24),connection_id char(24),audience varchar(16),target char(24),ts bigint,revoked bigint,index(target,revoked),index(connection_id))",
    "room_model_selection(room char(24) primary key,connection_id char(24))",
    "job_actors(job char(36),actor char(24),connection_id char(24),rev int,profile longtext,primary key(job,actor))",
    "job_skills(job char(36),actor char(24),skill char(24),rev int,primary key(job,actor,skill))",
    "room_files(id char(24) primary key,room char(24),job char(36),meta text,index(room))",
    "job_files(job char(36),file_id char(24),primary key(job,file_id))",
    "review_deliveries(agent char(24) primary key,job char(36),room char(24),actor char(24),name varchar(120),ts bigint,index(room))",
    "upgrade_log(version varchar(16) primary key,ts bigint)",
]


def membership(c):
    run(
        c,
        "insert ignore into domains(id,admin_id,name) select id,id,concat(display,'的团队') from members where lvl=1",
    )
    run(
        c,
        "insert ignore into membership select id,if(lvl=1,id,parent) from members where lvl>0 and parent is not null",
    )

    spaces.seed(c)


def group(c, o):
    x = one(c, "select domain_id from membership where person=%s", o)
    return x and x["domain_id"]


def index_asset(c, i):
    a = one(c, "select * from assets where id=%s and removed=0", i)
    if not a:
        return
    d = json.loads(a["data"])
    if a["kind"] == "model":
        run(
            c,
            "replace into model_connections values(%s,%s,%s,%s)",
            i,
            a["owner"],
            a["rev"],
            bool(d.get("vision")),
        )
        return
    if a["kind"] == "expert":
        d.pop("model", None)
        run(c, "delete from expert_skills where expert_id=%s", i)
        for pos, k in enumerate(d["skills"]):
            run(c, "insert into expert_skills values(%s,%s,%s)", i, k, pos)
    elif a["kind"] == "team":
        run(c, "delete from team_experts where team_id=%s", i)
        for pos, k in enumerate([d["host"]] + d["experts"]):
            run(c, "insert into team_experts values(%s,%s,%s)", i, k, pos)
    run(
        c,
        "insert into asset_versions values(%s,%s,%s,%s,%s,%s)",
        uid(),
        i,
        a["rev"],
        a["kind"],
        a["name"],
        dump(d),
    )


def migrate():
    import plaza, identity, accounts, mailauth, invitation_codes

    with tx() as c:
        for q in (
            SCHEMA
            + plaza.SCHEMA
            + notices.SCHEMA
            + identity.SCHEMA
            + spaces.SCHEMA
            + accounts.SCHEMA
            + mailauth.SCHEMA
        ):
            run(c, "create table if not exists " + q)
    with tx() as c:
        invitation_codes.adopt_pending(c)
        spaces.seed(c)
        plaza.migrate(c)
        if one(c, "select * from upgrade_log where version='4.2'"):
            return
        membership(c)
        run(
            c,
            "insert ignore into room_domains select r.id,m.domain_id from rooms r left join membership m on r.owner=m.person",
        )
        owners = {}
        for a in rows(c, "select id,owner,kind,data from assets where removed=0"):
            d = json.loads(a["data"])
            if a["kind"] == "expert" and d.get("model"):
                owners.setdefault(a["owner"], {})[a["id"]] = d.pop("model")
                # Legacy JSON stays readable by a rolled-back 4.1 API. 4.2 never resolves the model from this field.
            index_asset(c, a["id"])
        for o, legacy in owners.items():
            pref = json.loads(
                one(c, "select prefs from members where id=%s", o)["prefs"]
            )
            pref["legacy"] = legacy
            if len(set(legacy.values())) == 1:
                pref.setdefault("model", next(iter(legacy.values())))
            run(c, "update members set prefs=%s where id=%s", dump(pref), o)
        for r in rows(c, "select id,files from rooms"):
            for f in json.loads(r["files"]):
                run(
                    c,
                    "insert ignore into room_files values(%s,%s,%s,%s)",
                    f["id"],
                    r["id"],
                    "",
                    dump(f),
                )
        run(c, "insert into upgrade_log values('4.2',%s)", now())
        trace("schema.migrated", version="4.2")


def allowed(c, o, g, model=False):
    if not g or g["revoked"] or g["issuer"] == o:
        return False
    issuer = one(c, "select * from members where id=%s and active=1", g["issuer"])
    if not issuer:
        return False
    bound = one(
        c, "select gid from grant_groups where grant_id=%s", g.get("grant_id", g["id"])
    )
    space = getattr(c, "fac_space", group(c, o))
    if space == PERSONAL:
        return False
    if bound:
        gid = bound["gid"]
        if space != gid or not spaces.role(c, o, gid):
            return False
        authority = spaces.role(c, g["issuer"], gid)
        if issuer["lvl"] != 0 and (not authority or (model and authority != 1)):
            return False
        return g["audience"] == "domain" or (
            g["audience"] == "user" and g["target"] == o
        )
    if not spaces.original(c, o) or space != group(c, o):
        return False
    if space and not spaces.role(c, o, space):
        return False
    if model and (
        issuer["lvl"] >= 2
        or o not in scope(c, issuer)
        or (issuer["lvl"] == 1 and spaces.role(c, issuer["id"], space) != 1)
    ):
        return False
    return (
        g["audience"] == "all"
        or g["audience"] == "domain"
        and space == g["target"]
        or g["audience"] == "user"
        and o == g["target"]
    )


def resolve(c, o, i, kind=None):
    require(isinstance(i, str) and len(i) == 24, "请选择有效资源")
    a = one(
        c,
        "select id,name,kind,rev,data from assets where owner=%s and id=%s and not removed",
        o,
        i,
    )
    if a:
        a["data"] = json.loads(a["data"])
        d = a["data"]
        if a["kind"] == "team":
            refs = [
                x["expert_id"]
                for x in rows(
                    c,
                    "select expert_id from team_experts where team_id=%s order by pos",
                    i,
                )
            ]
            check(refs, "团队未配置", 409)
            d.update(host=refs[0], experts=refs[1:])
        if a["kind"] == "expert":
            d.pop("model", None)
            d["skills"] = [
                x["skill_id"]
                for x in rows(
                    c,
                    "select skill_id from expert_skills where expert_id=%s order by pos",
                    i,
                )
            ]
    else:
        v = check(
            one(
                c,
                "select g.*,p.links,v.kind,v.name,v.rev,v.spec from published_items p join resource_grants g on g.id=p.grant_id join asset_versions v on v.id=p.version_id where p.handle=%s",
                i,
            )
        )
        check(allowed(c, o, v), "共享资源已失效或无权使用")
        a = dict(
            id=i,
            name=v["name"],
            kind=v["kind"],
            rev=v["rev"],
            data=json.loads(v["spec"]) | json.loads(v["links"]),
            shared=True,
            issuer=v["issuer"],
        )
    require(not kind or a["kind"] == kind, "资源类型错误")
    return a


def publish(c, u, x):
    o = u["id"]
    spaces.bind(c, u)
    k = x["id"]
    a = asset(c, o, k)
    is_model = a["kind"] == "model"
    aud = x["audience"]
    target = x.get("target", "")
    require(aud in ("domain", "user"), "全站分享请使用公开发布")
    space = u.get("space")
    check(not u.get("personal"))
    if aud == "domain":
        check(one(c, "select id from domains where id=%s and active=1", target))
        if "space" in u:
            check(space == target and (u["lvl"] == 0 or spaces.role(c, o, target)))
    if aud == "user":
        check(
            target != o
            and one(c, "select id from members where id=%s and active=1", target)
        )
        check(target in scope(c, u) or group(c, o) and group(c, o) == group(c, target))
        if space:
            check(spaces.role(c, target, space))
    if is_model:
        check(
            not a["data"].get("grant") and u.get("level", u["lvl"]) < 2 and aud != "all"
        )
        lock_model(c, o, k)
        if aud == "domain":
            check(u["lvl"] == 0 or target == (space or group(c, o)))
    else:
        from plaza import card_metadata

        metadata = card_metadata(x)
    bound = (
        (target if aud == "domain" else space)
        if "space" in u and aud != "all"
        else None
    )
    if bound and u["lvl"] != 0 and not spaces.role(c, o, bound):
        bound = None
    table = "model_grants" if is_model else "resource_grants"
    col = "connection_id" if is_model else "asset_id"
    # A direct grant to the same person can coexist in multiple groups.
    run(
        c,
        f"update {table} t set revoked=%s where issuer=%s and {col}=%s and audience=%s and target=%s and revoked is null and coalesce((select gid from grant_groups where grant_id=t.id),%s) <=> %s",
        now(),
        o,
        k,
        aud,
        target,
        group(c, o) if aud == "user" and "space" in u else None,
        bound,
    )
    g = uid()
    run(
        c,
        f"insert into {table} values(%s,%s,%s,%s,%s,%s,NULL)",
        g,
        o,
        k,
        aud,
        target,
        now(),
    )
    if bound:
        run(c, "insert into grant_groups values(%s,%s)", g, bound)
    if not is_model:
        handles = {}

        def freeze(key):
            if key in handles:
                return handles[key]
            item = resolve(c, o, key)
            check(
                not item.get("shared"), "含他人共享的依赖，请先更换或由原作者分享", 409
            )
            v = check(
                one(
                    c,
                    "select id from asset_versions where asset_id=%s and rev=%s",
                    key,
                    item["rev"],
                )
            )
            links = {}
            d = item["data"]
            if item["kind"] == "skill" and skill_packages.needs_exec(skill_packages.normalize(d)):
                check(spaces.original(c, o), "当前账号可保管脚本包，尚未获授权执行或分享")
            if item["kind"] == "team":
                links = dict(
                    host=freeze(d["host"]), experts=[freeze(j) for j in d["experts"]]
                )
            if item["kind"] == "expert":
                links = dict(skills=[freeze(j) for j in d["skills"]])
            handles[key] = uid()
            run(
                c,
                "insert into published_items values(%s,%s,%s,%s)",
                g,
                handles[key],
                v["id"],
                dump(links),
            )
            return handles[key]

        root = freeze(k)
        # A handle belongs to one frozen grant. No metadata is copied into the
        # execution spec, its dependencies or other grants of the same asset.
        if metadata:
            run(
                c,
                "insert into grant_cards(handle,publisher,description) values(%s,%s,%s)",
                root,
                metadata.get("publisher"),
                metadata.get("description"),
            )
    notices.share(
        c,
        o,
        "model" if is_model else "resource",
        g,
        bound or (target if aud == "domain" else group(c, o)),
        target if aud == "user" else None,
    )
    trace("grant.publish", kind=a["kind"], scope=aud, grant=g)
    return dict(id=g)


def revoke(c, o, i):
    for table in ("resource_grants", "model_grants"):
        if run(
            c,
            f"update {table} set revoked=%s where issuer=%s and id=%s and revoked is null",
            now(),
            o,
            i,
        ).rowcount:
            notices.revoke(c, i)
            trace("grant.revoke", grant=i)
            return {"ok": True}
    check(False)


def shared_model(c, o, i):
    g = one(c, "select * from model_grants where id=%s", i)
    check(allowed(c, o, g, True), "模型不可用，请重新选择", 403)
    a = asset(c, g["issuer"], g["connection_id"], "model")
    check(not a["data"].get("grant"))
    return a


def lock_model(c, owner, ref, rev=None):
    """Serialize new uses with changes to the underlying, possibly shared, asset."""
    from resources import model

    a = model(c, owner, ref)
    current = one(
        c,
        "select rev from assets where id=%s and owner=%s and not removed for update",
        a["id"],
        a["owner"],
    )
    check(
        current and (rev is None or current["rev"] == rev),
        "模型连接已删除或更改，请刷新后重新选择",
        409,
    )
    if a["id"] != ref:
        # A legacy share has a separately removable local handle. A modern
        # grant has no local asset and must still be valid after the lock wait.
        if not one(c, "select id from model_grants where id=%s for update", ref):
            one(c, "select id from assets where id=%s and owner=%s for update", ref, owner)
        model(c, owner, ref)


def idle_model_refs(c, a):
    """The caller holds the source asset lock until its update or removal commits."""
    refs = {a["id"]}
    refs.update(
        g["id"]
        for g in rows(
            c,
            "select id from model_grants where connection_id=%s and issuer=%s",
            a["id"],
            a["owner"],
        )
    )
    refs.update(
        g["id"]
        for g in rows(
            c,
            """select a.id from shares s join assets a on a.owner=s.target
           and json_unquote(json_extract(a.data,'$.grant'))=s.id
           where s.asset=%s and s.owner=%s and a.kind='model' and not a.removed""",
            a["id"],
            a["owner"],
        )
    )
    message = "有会话正在使用此模型连接，请等待任务结束或先停止任务后再编辑或删除"
    # A follow-up or interjection may have its own one-off connection.
    check(
        not one(
            c,
            """select 1 from job_actors p join jobs j on j.id=p.job join rooms r on r.id=j.room
           where p.connection_id in %s and j.state in ('queued','working')
           and r.status in ('running','paused','answering') and not r.removed limit 1""",
            list(refs),
        ),
        message,
        409,
    )
    # Older rooms may have no job_actors. Read only the model references,
    # never participants' prompts or reports. A completed start job's models
    # need not be locked during a follow-up on a different connection.
    for row in rows(
        c,
        """select json_extract(r.snap,'$.host.model','$.experts[*].model') models,
                  s.connection_id from rooms r left join room_model_selection s on s.room=r.id
           where not r.removed and r.status in ('running','paused','answering')
           and not exists (select 1 from jobs j join job_actors p on p.job=j.id
             where j.room=r.id and j.state in ('queued','working') and j.kind!='insert')""",
    ):
        active = json.loads(row["models"] or "[]") + [row["connection_id"]]
        check(not any(i and i.lower() in refs for i in active), message, 409)
    return refs


def clear_model_defaults(c, refs):
    """Remove obsolete references without touching team, cache or room history."""
    run(c, "delete from room_model_selection where connection_id in %s", list(refs))
    for member in rows(
        c,
        "select id,prefs from members where prefs regexp %s for update",
        "|".join(refs),
    ):
        prefs = json.loads(member["prefs"])
        changed = False
        for scope in [
            prefs,
            prefs.get("personal", {}),
            *prefs.get("group_defaults", {}).values(),
        ]:
            if str(scope.get("model") or "").lower() in refs:
                scope.pop("model")
                changed = True
            legacy = scope.get("legacy", {})
            for expert, ref in list(legacy.items()):
                if str(ref).lower() in refs:
                    del legacy[expert]
                    changed = True
        if changed:
            run(c, "update members set prefs=%s where id=%s", dump(prefs), member["id"])


def shared_description(item, names):
    # Use only the names and links available to this recipient. A shared Skill's
    # prompt, files and execution details are deliberately absent from the desk.
    data = item["data"]
    if item["kind"] == "team":
        host = names[data["host"]]
        experts = "、".join(names[i] for i in data["experts"])
        text = f"主持人为{host}，{experts}参与，最多审查 {data['rounds']} 轮。"
    elif item["kind"] == "expert":
        skills = "、".join(names[i] for i in data["skills"])
        text = f"使用 {skills} 执行审查。"
    else:
        text = "共享的审查指令，可在会话中输入 / 调用。"
    return text if len(text) <= 200 else text[:199] + "…"


def catalog(c, u, items):
    o = u["id"]
    dom = u.get("space", group(c, o))
    domains = (
        rows(c, "select id,name from domains where active=1 order by name")
        if spaces.original(c, o)
        else spaces.choices(c, u)
    )
    group_name = next((d["name"] for d in domains if d["id"] == dom), "本课题组")
    for a in items:
        if a["kind"] == "expert":
            a["data"].pop("model", None)
        if a["kind"] == "model" and a["data"].get("grant"):
            try:
                a["data"]["vision"] = bool(
                    __import__("resources").model(c, o, a["id"])["data"].get("vision")
                )
            except HTTPException:
                a["invalid"] = True
    grants = []
    for table, col in [
        ("resource_grants", "asset_id"),
        ("model_grants", "connection_id"),
    ]:
        for g in rows(
            c,
            f"select * from {table} where revoked is null and (issuer=%s or audience='all' or target in (%s,%s))",
            o,
            o,
            dom or "",
        ):
            if g["issuer"] == o:
                binding = one(
                    c, "select gid from grant_groups where grant_id=%s", g["id"]
                )
                if (
                    u.get("personal")
                    or binding
                    and binding["gid"] != dom
                    or not binding
                    and dom
                    and dom != group(c, o)
                ):
                    continue
                grant = dict(
                    id=g["id"],
                    asset=g[col],
                    audience=g["audience"],
                    target=g["target"],
                )
                if table == "resource_grants":
                    # Manage exactly the shared version, even after a local edit.
                    grant.update(
                        one(
                            c,
                            "select v.kind,v.name as title,v.rev as version,"
                            "m.publisher,m.description from published_items p "
                            "join asset_versions v on v.id=p.version_id "
                            "left join grant_cards m on m.handle=p.handle "
                            "where p.grant_id=%s and v.asset_id=%s",
                            g["id"],
                            g[col],
                        )
                        or {}
                    )
                grants.append(grant)
                continue
            if not allowed(c, o, g, table == "model_grants"):
                continue
            if table == "model_grants":
                a = shared_model(c, o, g["id"])
                d = a["data"]
                items.append(
                    dict(
                        id=g["id"],
                        kind="model",
                        name=a["name"],
                        rev=a["rev"],
                        shared=True,
                        data=dict(
                            grant=g["id"],
                            protocol=d["protocol"],
                            model=d["model"],
                            vision=d.get("vision", False),
                        ),
                    )
                )
            else:
                local = dom and (
                    dom == group(c, g["issuer"]) or spaces.role(c, g["issuer"], dom)
                )
                if g["audience"] == "all":
                    source, scope_name = "全组织", "organization"
                elif g["audience"] == "user":
                    source, scope_name = "定向分享", "direct"
                elif local or (dom and g["target"] == dom):
                    source, scope_name = "本域", "group"
                else:
                    source, scope_name = "跨域", "external"
                cards = rows(
                    c,
                    """select p.handle,v.name,m.publisher,m.description,
                (select r.id from releases r where r.source_id=v.asset_id and r.state='public'
                   and json_extract(r.body,'$.resources[last].revision')=v.rev order by r.version desc limit 1) listed
                 from published_items p """
                    "join asset_versions v on v.id=p.version_id "
                    "left join grant_cards m on m.handle=p.handle where p.grant_id=%s",
                    g["id"],
                )
                names = {p["handle"]: p["name"] for p in cards}
                for card in cards:
                    a = resolve(c, o, card["handle"])
                    a.pop("issuer", None)
                    if a["kind"] == "skill":
                        a["data"] = {}
                    a.update(
                        publicVersion=card["listed"],
                        source=source,
                        scope=scope_name,
                        publisher=card["publisher"]
                        or (group_name if local else "组织成员"),
                        description=card["description"] or shared_description(a, names),
                    )
                    items.append(a)
    return dict(grants=grants, domain=dom, domains=domains)


def skill(c, o, j):
    a = resolve(c, o, j, "skill")
    s = skill_packages.normalize(a["data"])
    if skill_packages.needs_exec(s):
        check(spaces.original(c, o), "当前账号仅可保管此包，执行脚本需授权")
    # Frozen references carry the original content digest, not the whole archive.
    extra = {"package": s["package"]} if s.get("package") else {}
    return dict(
        id=j,
        name=a["name"],
        rev=a["rev"],
        prompt=s["prompt"],
        refs=s.get("refs", {}),
        hash=sha(dump([s["prompt"], extra or s.get("archive", {})])),
        script=s.get("script", ""),
        archive=s.get("archive", {}) if s.get("script") else {},
        **extra,
    )


def profile(c, o, k):
    a = resolve(c, o, k, "expert")
    d = a["data"]
    return dict(
        id=k,
        name=a["name"],
        rev=a["rev"],
        role=d["role"],
        skills=[skill(c, o, j) for j in d["skills"]],
    )


def personal_catalog(items):
    available = set()
    for kind in ("model", "skill", "expert", "team"):
        for a in items:
            if a["kind"] != kind:
                continue
            d = a["data"]
            if kind == "expert":
                d.pop("model", None)
            refs = (
                d.get("skills", [])
                if kind == "expert"
                else ([d["host"]] + d["experts"] if kind == "team" else [])
            )
            if not d.get("grant") and all(i in available for i in refs):
                available.add(a["id"])
    return [a for a in items if a["id"] in available]


def owned_tree(c, o, i, seen=None):
    seen = set() if seen is None else seen
    if i in seen:
        return
    seen.add(i)
    a = asset(c, o, i)
    d = a["data"]
    check(not d.get("grant"), "个人空间仅可使用自己的连接")
    for j in (
        d.get("skills", [])
        + d.get("experts", [])
        + ([d["host"]] if d.get("host") else [])
    ):
        owned_tree(c, o, j, seen)


def private_profile(c, o, p):
    for i in [p.get("team_id"), p.get("source_id", p["id"]), p["model"]] + [
        s["id"] for s in p["skills"]
    ]:
        if i:
            check(
                one(
                    c,
                    "select id from assets where owner=%s and id=%s and not removed",
                    o,
                    i,
                ),
                "个人空间不能使用组内共享资源",
            )
    check(not asset(c, o, p["model"], "model")["data"].get("grant"), "请选择个人模型")


def authorize(c, o, p):
    check(one(c, "select id from members where id=%s and active=1", o), "账号已停用")
    p["skills"] = [skill_packages.normalize(s) for s in p["skills"]]
    if any(map(skill_packages.needs_exec, p["skills"])):
        check(spaces.original(c, o), "当前账号执行脚本需授权")
    for i in [p.get("source_id", p["id"]), p.get("team_id")] + [
        s["id"] for s in p["skills"]
    ]:
        if i:
            check(
                not one(
                    c,
                    "select 1 from release_assets a join releases r on r.id=a.release_id where (a.asset_id=%s or a.asset_id in (select v.asset_id from published_items p join asset_versions v on v.id=p.version_id where p.handle=%s)) and r.state='ban'",
                    i,
                    i,
                ),
                "此资源版本已被安全封禁",
            )
        if i and one(c, "select handle from published_items where handle=%s", i):
            resolve(c, o, i)


def bind(c, o, p, connection, extra=()):
    from resources import model

    require(connection, "请选择模型连接")
    m = model(c, o, connection)
    p.update(model=connection, modelRev=m["rev"], vision=bool(m["data"].get("vision")))
    require(isinstance(extra, list) or not extra, "技能列表无效")
    seen = {s["id"] for s in p["skills"]}
    for i in extra:
        require(isinstance(i, str), "请选择有效的 Skill")
        if i not in seen:
            p["skills"].append(skill(c, o, i))
            seen.add(i)
    contracts.initial({"skills": p["skills"]}, [])
    authorize(c, o, p)
    return p


def log_profile(c, job, p):
    actor = p.get("source_id", p["id"])
    run(
        c,
        "insert into job_actors values(%s,%s,%s,%s,%s)",
        job,
        actor,
        p["model"],
        p["modelRev"],
        dump(p),
    )
    for s in p["skills"]:
        run(
            c,
            "insert into job_skills values(%s,%s,%s,%s)",
            job,
            actor,
            s["id"],
            s["rev"],
        )


def snapshot(c, owner, i, connection="", extra=None):
    a = resolve(c, owner, i, "team")
    d = a["data"]
    prefs = json.loads(one(c, "select prefs from members where id=%s", owner)["prefs"])
    space = getattr(c, "fac_space", None)
    if space and space != group(c, owner):
        prefs = prefs.get("group_defaults", {}).get(space, {})
    people = []
    for k in [d["host"]] + d["experts"]:
        p = profile(c, owner, k)
        p["team_id"] = i
        ref = connection or prefs.get("model") or prefs.get("legacy", {}).get(k)
        people.append(bind(c, owner, p, ref, (extra or []) if k != d["host"] else []))
    require(len(set(p["name"] for p in people)) == len(people), "团队专家名称重复")
    return dict(
        id=i,
        name=a["name"],
        rev=a["rev"],
        host=people[0],
        experts=people[1:],
        rounds=d["rounds"],
        parallel=d["parallel"],
    )


def attach(r, files, cmd):
    from resources import extract

    result = []
    require(len(files) <= 8, "一次最多添加 8 份材料")
    try:
        for f in files:
            name = Path(f.filename or "").name[:180]
            require(name and "\\" not in name and "\x00" not in name, "文件名无效")
            raw = f.file.read(30000001)
            require(0 < len(raw) <= 30000000, "单文件最大 30 MB")
            i = uid()
            ext = Path(name).suffix.lower()
            path = Path("/store", r + "-" + i + ext)
            mime = {
                ".jpg": "jpeg",
                ".jpeg": "jpeg",
                ".png": "png",
                ".webp": "webp",
            }.get(ext)
            if mime:
                import pymupdf

                require(len(raw) <= 8000000, "图片最大 8 MB")
                try:
                    meta = pymupdf.image_profile(raw)
                    require(
                        meta and meta["width"] * meta["height"] <= 20000000,
                        "图片过大或格式错误",
                    )
                    require(
                        (mime == "png" and raw.startswith(b"\x89PNG\r\n\x1a\n"))
                        or (mime == "jpeg" and raw.startswith(b"\xff\xd8\xff"))
                        or (mime == "webp" and raw[8:12] == b"WEBP"),
                        "图片内容与扩展名不符",
                    )
                except Exception:
                    require(False, "图片格式无效")
                text, n = "独立图片附件，见多模态输入。", 1
            else:
                require(
                    ext in [".pdf", ".txt", ".csv", ".md", ".docx", ".pptx", ".xlsx"],
                    "文件格式不支持",
                )
            result.append(
                dict(
                    id=i,
                    name=name,
                    pages=1,
                    hash=sha(raw),
                    image=mime,
                    job=cmd,
                    ts=now(),
                )
            )
            path.write_bytes(raw)
            if not mime:
                try:
                    text, n = extract(path)
                except HTTPException:
                    raise
                except Exception:
                    require(False, "无法读取材料，请核对格式")
            Path("/store", r + "-" + i + ".txtdata").write_text(text)
            result[-1].update(pages=n, characters=len(text))
        return result
    except Exception:
        discard(r, result)
        raise


def discard(r, files):
    for f in files:
        for path in Path("/store").glob(r + "-" + f["id"] + ".*"):
            path.unlink(missing_ok=True)


def bind_files(c, r, job, files):
    for f in files:
        if f.get("job") == job:
            run(
                c,
                "insert into room_files values(%s,%s,%s,%s)",
                f["id"],
                r,
                job,
                dump(f),
            )
        run(c, "insert into job_files values(%s,%s)", job, f["id"])


def prepare(c, a, x, files, kind):
    from resources import model

    r = a["id"]
    o = a["owner"]
    spaces.bind_room(c, o, r)
    cmd = x["cmd"]
    t = json.loads(a["snap"])
    host_id = t["host"]["id"]
    who = x.get("target") or host_id
    p = next((p for p in [t["host"]] + t["experts"] if p["id"] == who), None)
    if not p:
        p = profile(c, o, who)
    saved = one(c, "select connection_id from room_model_selection where room=%s", r)
    ref = (
        x.get("connection")
        or (saved or {}).get("connection_id")
        or p.get("model")
        or t["host"]["model"]
    )
    lock_model(c, o, ref)
    if x.get("keep"):
        run(c, "replace into room_model_selection values(%s,%s)", r, ref)
    bind(c, o, p, ref, x.get("skills", []))
    if is_personal(c, r):
        private_profile(c, o, p)
    allfiles = json.loads(a["files"]) + files
    require(len(allfiles) <= 64, "当前会话最多 64 份材料")
    if files:
        run(c, "update rooms set files=%s where id=%s", dump(allfiles), r)
    audit = bool(
        x.get("skills") or x.get("op") == "check" or files or kind == "supplement"
    )
    if (audit or kind == "insert") and any(f.get("image") for f in allfiles):
        require(p["vision"], "请选择支持图片的模型")
    if audit:
        p["source_id"] = p["id"]
        p["id"] = uid()
        run(
            c,
            "insert into review_deliveries values(%s,%s,%s,%s,%s,%s)",
            p["id"],
            cmd,
            r,
            who,
            p["name"],
            now(),
        )
    log_profile(c, cmd, p)
    if kind == "supplement" and who != host_id:
        log_profile(c, cmd, bind(c, o, t["host"], ref))
    bind_files(c, r, cmd, allfiles)
    return dict(
        cmd=cmd,
        op=x["op"],
        text=x["text"],
        target=who,
        version=int(x.get("version") or a["version"]),
        audit=audit,
        connection=ref,
        actor=p["name"],
        skills=[s["name"] for s in p["skills"]],
        model=model(c, o, ref)["data"]["model"],
        attachments=[f["name"] for f in files],
    )


def analytics(c, u, days, person, domain):
    import datetime

    require(days in (7, 30))
    tz = datetime.timezone(datetime.timedelta(hours=8))
    start = datetime.datetime.now(tz).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - datetime.timedelta(days=days - 1)
    since = int(start.timestamp() * 1000)
    ids = scope(c, u)
    if person:
        check(person in ids)
        ids = [person]
    if domain:
        check(u["lvl"] == 0 or u.get("space", group(c, u["id"])) == domain)
    ids = [r["id"] for r in visible_rooms(c, u, person, domain, True)]
    if not ids:
        return {}
    actors = {}
    trend = [0] * days
    total = 0
    states = {}
    for r in rows(
        c,
        "select r.status,min(t.ts) ts from rooms r join timeline t on r.id=t.room where r.id in %s and t.kind='goal' group by r.id,r.status",
        ids,
    ):
        if r["ts"] < since:
            continue
        trend[min(days - 1, (r["ts"] - since) // 86400000)] += 1
        states[r["status"]] = states.get(r["status"], 0) + 1
        total += 1
    for e in rows(
        c,
        "select t.room,t.actor,t.kind,t.meta,char_length(t.body) n, json_unquote(json_extract(r.snap,'$.host.name')) host from timeline t join rooms r on r.id=t.room where t.room in %s and t.ts>=%s and t.kind in ('review','cross','insertion','reply')",
        ids,
        since,
    ):
        if e["actor"] == e["host"]:
            continue
        m = json.loads(e["meta"])
        key = m.get("actor_id") or m.get("agent") or e["actor"]
        a = actors.setdefault(
            key, dict(name=e["actor"], speeches=0, chars=0, rooms=set())
        )
        a["speeches"] += 1
        a["chars"] += e["n"]
        a["rooms"].add(e["room"])
    for a in actors.values():
        a["rooms"] = list(a["rooms"])
    calls = rows(
        c,
        "select state,elapsed,tokens,actual from calls where room in %s and ts>=%s",
        ids,
        since,
    )
    times = sorted(x["elapsed"] for x in calls if x["state"] == "ok")
    counts = {}
    unknown = 0
    for d in rows(
        c, "select summary from deliveries where room in %s and updated>=%s", ids, since
    ):
        s = json.loads(d["summary"])
        if not s.get("applicable"):
            unknown += 1
        for k in ("assessed", "applicable", "uncertain", "gaps"):
            counts[k] = counts.get(k, 0) + s.get(k, 0)
    return dict(
        trend=trend,
        actors=list(actors.values()),
        total=total,
        states=states,
        checks=counts,
        unmeasured=unknown,
        calls=len(calls),
        success=len(times),
        tokens=sum(x["tokens"] or 0 for x in calls),
        missing=sum(x["tokens"] is None for x in calls),
        median=times[len(times) // 2] if times else None,
        p95=times[int(0.95 * (len(times) - 1))] if times else None,
    )
