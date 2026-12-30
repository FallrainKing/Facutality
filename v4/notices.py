"""Per-recipient events. Targets are resolved against live permissions at read time."""

from db import one, rows, run, uid, now, check, PERSONAL, room_access
import spaces

SCHEMA = [
    """inbox(id char(24) primary key,person char(24) not null,event varchar(24) not null,
    ref_id char(36) not null,gid char(24),ts bigint,seen bigint,
    unique(person,event,ref_id),index(person,ts),index(person,seen),index(event,ref_id))"""
]


def send(c, person, event, ref, gid=None):
    run(
        c,
        "insert into inbox values(%s,%s,%s,%s,%s,%s,NULL) on duplicate key update ts=ts",
        uid(),
        person,
        event,
        ref,
        gid,
        now(),
    )


def recipients(c, gid, exclude):
    return [
        x["person"]
        for x in rows(
            c,
            """select g.person from group_members g join members m on m.id=g.person
            where g.gid=%s and g.active and m.active and g.person<>%s""",
            gid,
            exclude,
        )
    ]


def share(c, issuer, event, ref, gid, target=None):
    for person in [target] if target else recipients(c, gid, issuer):
        send(c, person, event, ref, gid)


def revoke(c, ref, person=None):
    run(
        c,
        """update inbox set event='revoked',ref_id=id,seen=null,ts=%s where ref_id=%s and
        event in ('resource','model','room')"""
        + (" and person=%s" if person else ""),
        now(),
        ref,
        *([person] if person else []),
    )


def room_event(c, room, event, job):
    a = one(
        c,
        "select r.owner,d.domain_id from rooms r join room_domains d on d.room=r.id where r.id=%s and not r.removed",
        room,
    )
    if a:
        send(c, a["owner"], event, job, a["domain_id"])


def audience(c, gid, author):
    if not gid or not spaces.role(c, author, gid):
        return []
    ids = [
        x["person"]
        for x in rows(
            c,
            """select g.person from group_members g join members m on m.id=g.person
          where g.gid=%s and g.active and m.active and g.role_id=1 and g.person<>%s""",
            gid,
            author,
        )
    ]
    return ids or [
        x["id"]
        for x in rows(
            c, "select id from members where active and lvl=0 and id<>%s", author
        )
    ]


def dispatch(c, rid, gid, author):
    targets = audience(c, gid, author)
    for who in targets:
        send(c, who, "review", rid, gid)
    if targets:
        run(
            c,
            "delete from inbox where event='review' and ref_id=%s and person not in %s",
            rid,
            targets,
        )
    else:
        run(c, "delete from inbox where event='review' and ref_id=%s", rid)
    return targets


def reroute(c, gid=None):
    for r in rows(
        c,
        """select r.id,r.author,p.gid from releases r join publication_scope p on p.rid=r.id
      where r.state='pending' and p.mode='review'"""
        + (" and p.gid=%s" if gid else "")
        + " for update",
        *([gid] if gid else []),
    ):
        dispatch(c, r["id"], r["gid"], r["author"])


def counts(c, u):
    return one(
        c,
        """select count(case when seen is null then 1 end) unread,
    count(case when event='review' then 1 end) tasks from inbox where person=%s""",
        u["id"],
    )


def resolve(c, u, x):
    import governance

    me = u["id"]
    gid = x["gid"]
    event = x["event"]
    ref = x["ref_id"]
    base = dict(
        id=x["id"],
        ts=x["ts"],
        read=bool(x["seen"]),
        kind="notice",
        title="此消息已失效",
        target=None,
    )
    if gid and gid != PERSONAL:
        if u["lvl"] != 0 and not spaces.role(c, me, gid):
            return base
        g = one(c, "select name from domains where active and id=%s", gid)
        if not g:
            return base
        base.update(group=g["name"], gid=gid)
    if event == "revoked":
        return dict(base, title="分享已撤销")
    if event in ("model", "resource"):
        model = event == "model"
        table = "model_grants" if model else "resource_grants"
        grant = one(c, f"select * from {table} where id=%s", ref)
        c.fac_space = gid or governance.group(c, me)
        if not governance.allowed(c, me, grant, model):
            return base
        if model:
            a = one(
                c,
                "select name,id from assets where id=%s and not removed",
                grant["connection_id"],
            )
            if a:
                a["id"] = ref
        else:
            a = one(
                c,
                """select v.name,p.handle id from published_items p join asset_versions v on p.version_id=v.id
                where p.grant_id=%s and v.asset_id=%s""",
                ref,
                grant["asset_id"],
            )
        if not a:
            return base
        return dict(
            base,
            kind="share",
            title=("收到模型授权" if model else "收到资源分享") + " · " + a["name"],
            target="library",
            ref=a["id"],
        )
    if event in ("room", "complete", "failed"):
        roomid = (
            ref
            if event == "room"
            else (one(c, "select room from jobs where id=%s", ref) or {}).get("room")
        )
        sql, args = room_access(u)
        a = one(c, "select r.title,r.id" + sql + " and r.id=%s", *args, roomid)
        if not a:
            return base
        return dict(
            base,
            kind="share" if event == "room" else "notice",
            title={
                "room": "收到只读会话",
                "complete": "综合报告已生成",
                "failed": "审查执行异常",
            }[event]
            + " · "
            + a["title"],
            target="report" if event == "complete" else "room",
            ref=a["id"],
            gid=gid or PERSONAL,
        )
    r = one(c, "select title,state,author from releases where id=%s", ref)
    if not r:
        return base
    if event == "review":
        if r["state"] != "pending" or me not in audience(c, gid, r["author"]):
            return base
        return dict(
            base, kind="task", title="待审核 · " + r["title"], target="manage", ref=ref
        )
    if event == "listed":
        if r["state"] != "public":
            return base
        return dict(base, title="本组新上架 · " + r["title"], target="browse", ref=ref)
    if event == "flag":
        if u["lvl"] or r["author"] == me:
            return base
    elif r["author"] != me:
        return base
    label = {
        "flag": "收到举报",
        "direct": "发布成功",
        "public": "审核通过",
        "reject": "已退回，请查看意见",
        "ban": "已下架",
        "legacy": "请确认原发布申请",
        "withdraw": "已撤回",
    }.get(event, "发布状态更新")
    return dict(base, title=label + " · " + r["title"], target="manage", ref=ref)


def listing(c, u):
    records = rows(
        c,
        "select id,ref_id,event,gid,ts,seen from inbox where person=%s order by ts desc,id desc",
        u["id"],
    )
    return dict(**counts(c, u), items=[resolve(c, u, x) for x in records])
