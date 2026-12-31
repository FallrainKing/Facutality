"""Managed invitations. The original digest tables remain the admission gate."""
import re
import secrets

from fastapi import APIRouter
from db import check, cipher, now, one, require, rows, run, sha, tx, uid

SCHEMA = [
    "member_links(code_id char(24) primary key)",
    """invitation_receipts(code_id char(24),person char(24),ts bigint,
        via varchar(12),primary key(code_id,person))""",
    """invitation_codes(
        id char(24) primary key,digest char(64) unique,issuer char(24),
        scope_id varchar(24),label varchar(60),created bigint,expiry bigint,
        single_use bool,used_count int default 0,revoked bigint,wrapped varbinary(256),
        index(issuer,scope_id,created))""",
    """invitation_joins(
        code_id char(24),person char(24),primary key(code_id,person))""",
]
FOREVER = 253402300799000


def adopt_pending(c):
    """Preserve pre-upgrade codes and any mail proof in flight. Only hashes exist."""
    ts = now()
    for g, scope in [(False, "''"), (True, "a.gid")]:
        table, col = source(g)
        for old in rows(c, f"""select a.{col} digest,a.issuer,{scope} scope_id,a.expiry
               from {table} a left join invitation_codes i on i.digest=a.{col}
               where i.id is null and a.expiry>%s""", ts):
            run(c, """insert ignore into invitation_codes
                (id,digest,issuer,scope_id,label,created,expiry,single_use)
                values(%s,%s,%s,%s,'旧版邀请码',%s,%s,1)""",
                uid(), old["digest"], old["issuer"], old["scope_id"],
                old["expiry"]-86400000, old["expiry"])


def authorize(c, u, g):
    import spaces

    if g:
        spaces.manage(c, u, g)
    else:
        check(u["lvl"] == 0 or (
            u["lvl"] == 1 and spaces.role(c, u["id"], u["id"]) == 1
        ))


def create(c, u, g, options):
    authorize(c, u, g)
    admin = not g and u["lvl"] == 0
    # Older clients still describe invitations as single-use. Require an explicit
    # selection in the new form before issuing a reusable credential.
    days = options.get("days", 1 if admin or not options else 30)
    single = options.get("single", True)
    label = options.get("label", "")
    require(type(days) is int and days in (0, 1, 7, 30), "请选择有效期")
    require(type(single) is bool and isinstance(label, str) and len(label) <= 60)
    require(not admin or (single and days == 1), "管理员注册邀请仅限一人，24 小时有效")
    token, i, ts = secrets.token_urlsafe(24), uid(), now()
    expiry = ts + days * 86400000 if days else FOREVER
    h = sha(token)
    if g:
        run(c, "insert into group_invites values(%s,%s,%s,%s)", h, g, u["id"], expiry)
    else:
        run(c, "insert into invites values(%s,%s,%s,%s)", h, u["id"], u["lvl"] + 1, expiry)
    run(c, """insert into invitation_codes
        (id,digest,issuer,scope_id,label,created,expiry,single_use,wrapped)
        values(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        i, h, u["id"], g, label.strip(), ts, expiry, single, cipher.encrypt(token.encode()))
    if g:
        run(c, "insert into member_links values(%s)", i)
    return {"token": token, "id": i}


def source(g):
    return ("group_invites", "digest") if g else ("invites", "token")


def token_hash(value):
    token = str(value or "").strip().split("#")[-1].removeprefix("/invite/")
    require(re.fullmatch(r"[A-Za-z0-9_-]{32}", token), "请输入完整的邀请码或邀请链接")
    return sha(token)


def group_gate(c, h, signup=False):
    """Keep a single gate for registration and existing accounts. Lock the group first."""
    import spaces
    a = one(c, "select * from group_invites where digest=%s", h)
    if not a and signup:
        return None
    check(a, "邀请无效、已停用或已用完")
    g = a["gid"]
    check(one(c, "select id from domains where id=%s and active=1 for update", g),
          "课题组不可用")
    check(one(c, "select 1 from group_invites where digest=%s and expiry>%s for update",
              h, now()), "邀请已失效")
    issuer = one(c, "select id,lvl from members where id=%s and active=1", a["issuer"])
    check(issuer and (issuer["lvl"] == 0 or spaces.role(c, issuer["id"], g) == 1),
          "邀请人已无管理权限")
    if signup:
        require(one(c, """select 1 from invitation_codes i join member_links l on l.code_id=i.id
            where i.digest=%s and i.scope_id=%s and i.revoked is null""", h, g),
            "此旧邀请仅供已有账号使用，请登录或向管理员获取新链接")
    return dict(token=h, issuer=a["issuer"], gid=g, lvl=2, managed=True)


def preview(c, h):
    import spaces
    item = one(c, """select i.*,m.display,m.lvl,m.active,l.code_id unified
        from invitation_codes i join members m on m.id=i.issuer
        left join member_links l on l.code_id=i.id where i.digest=%s""", h)
    require(item, "无法识别此邀请，请检查链接或邀请码")
    require(not item["revoked"] and item["active"], "邀请已停用，请联系邀请人")
    require(not (item["single_use"] and item["used_count"]), "邀请已用完，请向邀请人获取新链接")
    require(item["expiry"] > now(), "邀请已过期，请向邀请人获取新链接")
    g = item["scope_id"]
    table, col = source(g)
    gate = one(c, f"select * from {table} where {col}=%s and expiry>%s", h, now())
    require(gate and gate["issuer"] == item["issuer"], "邀请已失效，请联系邀请人")
    kind = ("member" if item["unified"] else "join") if g else (
        "admin" if gate["lvl"] == 1 else "register")
    dest = g or (item["issuer"] if kind == "register" else "")
    require((g and gate["gid"] == g or not g and gate["lvl"] == item["lvl"] + 1)
            and (item["lvl"] == 0 or spaces.role(c, item["issuer"], dest) == 1),
            "邀请人已无管理权限")
    group = one(c, "select name from domains where id=%s and active=1", dest) if dest else None
    require(not dest or group, "课题组不可用")
    return dict(kind=kind, group=group and group["name"], gid=dest, sender=item["display"],
                expiry=None if item["expiry"] == FOREVER else item["expiry"])


def consume(c, h, person, g="", via="join"):
    # Caller holds the gate row FOR UPDATE throughout registration / joining.
    code = one(c, "select * from invitation_codes where digest=%s for update", h)
    if code:
        check(code["scope_id"] == g and not code["revoked"] and code["expiry"] > now(),
              "邀请码已失效")
        if g:
            check(run(c, "insert ignore into invitation_joins values(%s,%s)",
                      code["id"], person).rowcount, "已使用过此邀请，请向管理员申请新链接")
        run(c, "insert into invitation_receipts values(%s,%s,%s,%s)",
            code["id"], person, now(), via)
        run(c, """update invitation_codes set used_count=used_count+1,
            wrapped=if(single_use,null,wrapped) where id=%s""", code["id"])
        if not code["single_use"]:
            return
    # Legacy invitations always retain their single-use semantics.
    table, col = source(g)
    run(c, f"delete from {table} where {col}=%s", h)


def listing(c, u, g):
    authorize(c, u, g)
    table, col = source(g)
    return rows(c, f"""select i.id,i.label,i.created,nullif(i.expiry,%s) expiry,
        i.single_use,i.used_count,m.display sender,(l.code_id is not null) unified,(i.wrapped is not null) as copyable,
        case when i.revoked is not null then 'revoked'
             when i.single_use and i.used_count>0 then 'used'
             when i.expiry<=%s then 'expired'
             when a.{col} is null then 'revoked' else 'active' end as state
        from invitation_codes i join members m on m.id=i.issuer
        left join member_links l on l.code_id=i.id left join {table} a on i.digest=a.{col}
        where (i.issuer=%s or %s) and i.scope_id=%s order by i.created desc""",
        FOREVER, now(), u["id"], bool(g), g)


def manage(c, u, g, i, revoke=False):
    authorize(c, u, g)
    table, col = source(g)
    item = check(one(c, """select digest,wrapped from invitation_codes
        where id=%s and (issuer=%s or %s) and scope_id=%s and revoked is null""",
        i, u["id"], bool(g), g))
    h = item["digest"]
    if revoke:
        run(c, f"delete from {table} where {col}=%s", h)
        run(c, "update invitation_codes set revoked=%s,wrapped=null where id=%s", now(), i)
        return {"ok": True}
    check(item["wrapped"] and one(c,
          f"select 1 from {table} where {col}=%s and expiry>%s", h, now()),
          "邀请码已失效", 409)
    return {"token": cipher.decrypt(item["wrapped"]).decode()}


def router(auth):
    r = APIRouter(prefix="/api")

    @r.post("/invitations/preview")
    def inspect(x: dict):
        import accounts
        accounts.throttle("invite-preview", 300)
        with tx() as c:
            return preview(c, token_hash(x.get("token")))

    @r.get("/invite/{i}/history")
    @r.get("/groups/{g}/invite/{i}/history")
    def history(i: str, g: str = "", u=auth):
        with tx() as c:
            authorize(c, u, g)
            check(one(c, """select id from invitation_codes where id=%s and scope_id=%s
                and (issuer=%s or %s)""", i, g, u["id"], bool(g)))
            return rows(c, """select m.display,m.name,r.ts,r.via from invitation_receipts r
                join members m on m.id=r.person where r.code_id=%s order by r.ts desc""", i)

    @r.get("/invite")
    @r.get("/groups/{g}/invite")
    def index(g: str = "", u=auth):
        with tx() as c:
            return listing(c, u, g)

    @r.post("/invite/{i}/copy")
    @r.post("/groups/{g}/invite/{i}/copy")
    def copy(i: str, g: str = "", u=auth):
        with tx() as c:
            return manage(c, u, g, i)

    @r.delete("/invite/{i}")
    @r.delete("/groups/{g}/invite/{i}")
    def revoke(i: str, g: str = "", u=auth):
        with tx() as c:
            return manage(c, u, g, i, revoke=True)

    return r
