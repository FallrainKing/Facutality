"""Organization membership is independent of a room's immutable group."""

from fastapi import APIRouter
from db import *
import invitation_codes

SCHEMA = invitation_codes.SCHEMA + [
    "group_members(gid char(24),person char(24),role_id int,active bool,primary key(gid,person),index(person,active))",
    "group_invites(digest char(64) primary key,gid char(24),issuer char(24),expiry bigint)",
    "grant_groups(grant_id char(24) primary key,gid char(24))",
    "new_members(person char(24) primary key)",
    "group_audit(id char(24) primary key,gid char(24),actor char(24),op varchar(24),subject char(24),ts bigint)",
]


def seed(c):
    run(
        c,
        "insert ignore into group_members select m.domain_id,m.person,if(u.lvl=1,1,2),1 from membership m join members u on u.id=m.person join domains d on d.id=m.domain_id",
    )


def role(c, o, g):
    if not g or g == PERSONAL:
        return None
    v = one(
        c,
        "select role_id from group_members m join domains d on d.id=m.gid join members u on u.id=m.person where m.person=%s and m.gid=%s and m.active=1 and d.active=1 and u.active=1",
        o,
        g,
    )
    return v and v["role_id"]


def original(c, o):
    return not one(c, "select person from new_members where person=%s", o)


def choices(c, u):
    if u["lvl"] == 0:
        return rows(
            c, "select id,name,0 as level from domains where active=1 order by name"
        )
    return rows(
        c,
        "select d.id,d.name,g.role_id as level from group_members g join domains d on g.gid=d.id where g.active=1 and d.active=1 and g.person=%s order by d.name",
        u["id"],
    )


def select(c, u, choice):
    from governance import group

    first = group(c, u["id"])
    u["original"] = original(c, u["id"])
    default = (
        first
        if first and role(c, u["id"], first)
        else (None if u["lvl"] == 0 else PERSONAL)
    )
    selected = default if choice in ("", "organization") else choice
    if selected not in (None, PERSONAL):
        check(
            u["lvl"] == 0
            and one(c, "select id from domains where active=1 and id=%s", selected)
            or role(c, u["id"], selected),
            "课题组权限已变更，请重新选择",
        )
    u.update(
        space=selected,
        personal=selected == PERSONAL,
        level=(0 if u["lvl"] == 0 else role(c, u["id"], selected) or 2),
    )
    return u


def bind(c, u):
    if "space" in u:
        c.fac_space = u["space"]
        if u["space"] not in (PERSONAL, None) and u["lvl"] != 0:
            check(role(c, u["id"], u["space"]))
    elif u.get("personal"):
        c.fac_space = PERSONAL


def bind_room(c, o, r):
    row = check(one(c, "select domain_id from room_domains where room=%s", r))
    g = row["domain_id"]
    c.fac_space = g
    if g not in (None, PERSONAL):
        check(
            role(c, o, g)
            or one(c, "select id from members where id=%s and lvl=0 and active=1", o),
            "已退出课题组",
        )


def defaults(c, u, prefs):
    from governance import group

    if u.get("personal"):
        return prefs.setdefault("personal", {})
    if u.get("space") and u["space"] != group(c, u["id"]):
        return prefs.setdefault("group_defaults", {}).setdefault(u["space"], {})
    return prefs


def manage(c, u, g):
    check(u["lvl"] == 0 or role(c, u["id"], g) == 1)
    return check(
        one(c, "select id,name from domains where id=%s and active=1 for update", g)
    )


def audit(c, u, g, op, target=""):
    run(
        c,
        "insert into group_audit values(%s,%s,%s,%s,%s,%s)",
        uid(),
        g,
        u["id"],
        op,
        target,
        now(),
    )
    trace("group." + op, owner=u["id"], group=g)


def router(auth):
    r = APIRouter(prefix="/api/groups")

    @r.get("")
    def groups(u=auth):
        with tx() as c:
            result = choices(c, u)
            for g in result:
                if g["level"] <= 1:
                    g["members"] = rows(
                        c,
                        "select m.person as id,m.role_id as level,u.display,u.name,u.active,(select max(a.ts) from group_audit a                         where a.gid=m.gid and a.actor=m.person and a.op='join') joined from group_members m join members u on m.person=u.id where m.active=1 and m.gid=%s order by m.role_id,u.display",
                        g["id"],
                    )
            return result

    @r.get("/accounts")
    def accounts(u=auth):
        check(u["lvl"] == 0)
        with tx() as c:
            return rows(c, """select m.id,m.display,m.name,m.lvl,m.active,
                group_concat(d.name order by d.name separator '、') groups_list
                from members m left join group_members gm on m.id=gm.person and gm.active=1
                left join domains d on d.id=gm.gid and d.active=1
                group by m.id order by m.lvl,m.ts""")

    @r.post("")
    def create_group(x: dict, u=auth):
        check(u["lvl"] < 2 and u.get("original"))
        g = uid()
        name = str(x.get("name", "")).strip()
        require(0 < len(name) <= 70)
        with tx() as c:
            run(c, "insert into domains(id,name) values(%s,%s)", g, name)
            run(c, "insert into group_members values(%s,%s,1,1)", g, u["id"])
            audit(c, u, g, "create")
        return {"id": g}

    @r.post("/join")
    def join(x: dict, u=auth):
        with tx() as c:
            h = invitation_codes.token_hash(x.get("token"))
            g = invitation_codes.group_gate(c, h)["gid"]
            check(not role(c, u["id"], g), "已在此课题组")
            invitation_codes.consume(c, h, u["id"], g)
            run(
                c,
                "insert into group_members values(%s,%s,2,1) on duplicate key update role_id=2,active=1",
                g,
                u["id"],
            )
            audit(c, u, g, "join")
            return {"id": g}

    @r.post("/{g}/invite")
    def invite(g: str, x: dict | None = None, u=auth):
        with tx() as c:
            result = invitation_codes.create(c, u, g, x or {})
            audit(c, u, g, "invite")
            return result

    @r.post("/{g}/member")
    def change(g: str, x: dict, u=auth):
        with tx() as c:
            manage(c, u, g)
            person = x.get("id")
            op = x.get("action")
            require(op in ("promote", "demote", "remove"))
            check(role(c, person, g))
            if op != "promote":
                check(
                    one(
                        c,
                        "select 1 from group_members gm join members u on gm.person=u.id where gm.gid=%s and gm.active=1 and gm.role_id=1 and u.active=1 and gm.person<>%s",
                        g,
                        person,
                    ),
                    "请先指定另一位管理员",
                    409,
                )
            run(
                c,
                "update group_members set role_id=%s,active=%s where gid=%s and person=%s",
                1 if op == "promote" else 2,
                op != "remove",
                g,
                person,
            )
            if op == "remove":
                run(
                    c,
                    """delete rr from room_readers rr
                    join room_domains d on d.room=rr.room join rooms t on t.id=rr.room
                    where d.domain_id=%s and (rr.person=%s or t.owner=%s)""",
                    g,
                    person,
                    person,
                )
            if op != "promote":
                run(
                    c, "delete from group_invites where gid=%s and issuer=%s", g, person
                )
                run(c, """update invitation_codes set revoked=%s,wrapped=null
                    where issuer=%s and scope_id=%s and revoked is null and wrapped is not null""",
                    now(), person, g)
                if g == person:
                    run(c, "delete from invites where issuer=%s", person)
                    run(c, """update invitation_codes set revoked=%s,wrapped=null
                        where issuer=%s and scope_id='' and revoked is null and wrapped is not null""",
                        now(), person)
                for table in ["model_grants", "resource_grants"]:
                    run(
                        c,
                        f"update {table} t join grant_groups gg on t.id=gg.grant_id set t.revoked=%s where gg.gid=%s and (t.issuer=%s or (t.audience='user' and t.target=%s))",
                        now(),
                        g,
                        person,
                        person,
                    )
            import notices

            notices.reroute(c, g)
            audit(c, u, g, op, person)
        return {"ok": True}

    return r
