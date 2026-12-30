import os, json, time, secrets, hashlib, threading
from pathlib import Path
from sqlalchemy import create_engine, URL
from fastapi import HTTPException
from cryptography.fernet import Fernet
from argon2 import PasswordHasher
from contextlib import contextmanager


def secret(name):
    return Path("/run/secrets/" + name).read_bytes().strip()


cipher = Fernet(secret("seal") + b"=")
engine = create_engine(
    URL.create(
        "mysql+pymysql",
        username="fac",
        password=secret("db").decode(),
        host="mysql",
        database="fac4",
        query={"charset": "utf8mb4"},
    ),
    pool_pre_ping=True,
    hide_parameters=True,
    isolation_level="READ COMMITTED",
)
tx = engine.begin
now = lambda: int(time.time() * 1000)
uid = lambda: secrets.token_hex(12)
ph = PasswordHasher()


def dump(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def sha(x):
    return hashlib.sha256(x if isinstance(x, bytes) else x.encode()).hexdigest()


def run(c, q, *a):
    return c.exec_driver_sql(q, tuple(a))


def rows(c, q, *a):
    return list(map(dict, run(c, q, *a).mappings()))


def one(c, q, *a):
    return next(iter(rows(c, q, *a)), None)


def check(x, msg="无权访问", code=403):
    if not x:
        raise HTTPException(code, msg)
    return x


def require(x, msg="请检查输入"):
    return check(x, msg, 422)


def trace(k, **kw):
    print(
        dump(dict(ts=now(), action=k, **kw)),
        flush=True,
        file=__import__("sys").__stdout__,
    )


def user(c, t):
    return check(
        one(
            c,
            "select u.id,u.name,u.display,u.lvl,u.parent,u.prefs from logins l join members u on u.id=l.owner where l.token=%s and l.expiry>%s and u.active=1",
            sha(t or ""),
            now(),
        ),
        "请重新登录",
        401,
    )


def scope(c, u):
    if u.get("personal"):
        return [u["id"]]
    if u.get("space"):
        if u["level"] == 2:
            return [u["id"]]
        return [u["id"]] + [
            x["person"]
            for x in rows(
                c,
                "select person from group_members where gid=%s and active=1 and person<>%s",
                u["space"],
                u["id"],
            )
        ]

    if u["lvl"] == 0:
        return [
            x["id"]
            for x in rows(
                c,
                "select id from members where id not in (select person from new_members) or id in (select person from group_members where active=1)",
            )
        ]
    return [u["id"]] + (
        [x["id"] for x in rows(c, "select id from members where parent=%s", u["id"])]
        if u["lvl"] == 1
        else []
    )


# A reserved value outside the hexadecimal ID alphabet. NULL remains legacy
# organization scope. No existing room or account needs to be rewritten.
PERSONAL = "personal"


def is_personal(c, r):
    return bool(
        one(
            c,
            "select room from room_domains where room=%s and domain_id=%s",
            r,
            PERSONAL,
        )
    )


# A role can qualify someone for a workspace, never for a conversation.
# Both list queries and single-resource requests use this predicate.
def room_access(u, edit=False):
    own = "r.owner=%s"
    args = [u["id"]]
    if not edit:
        own = """(r.owner=%s or exists (
            select 1 from room_readers rr
            where rr.room=r.id and rr.person=%s))"""
        args.append(u["id"])
    return (
        " from rooms r join room_domains d on d.room=r.id "
        "join members author on author.id=r.owner "
        "where not r.removed and "
        + own
        + """
        and (d.domain_id is null or d.domain_id='personal' or exists (
            select 1 from domains g where g.id=d.domain_id and g.active
              and (author.lvl=0 or exists (
                select 1 from group_members a where a.gid=g.id and a.person=r.owner and a.active))
              and (%s=0 or exists (
                select 1 from group_members m where m.gid=g.id and m.person=%s and m.active))
        ))""",
        args + [u.get("lvl", 2), u["id"]],
    )


def visible_rooms(c, u, person="", domain="", ids_only=False):
    fields = (
        "r.id"
        if ids_only
        else """
        r.id,r.owner,r.title,r.status,r.version,r.updated,r.files,
        author.display owner_display, (d.domain_id is not null and d.domain_id<>'personal') grouped,
        (r.owner=%s and exists(select 1 from room_readers rr where rr.room=r.id)) sharing"""
    )
    sql, args = room_access(u)
    if not ids_only:
        args.insert(0, u["id"])
    if u.get("personal"):
        # Legacy organization-wide rooms have no group. Explicit recipients
        # without an organization overview find these in their personal space.
        sql += " and (d.domain_id=%s or (d.domain_id is null and r.owner<>%s))"
        args += [PERSONAL, u["id"]]
    elif u.get("space"):
        sql += " and d.domain_id=%s"
        args.append(u["space"])
    else:
        sql += " and not (d.domain_id <=> %s)"
        args.append(PERSONAL)
    for col, val in [("r.owner", person), ("d.domain_id", domain)]:
        if val:
            sql += " and " + col + "=%s"
            args.append(val)
    return rows(c, "select " + fields + sql + " order by r.updated desc", *args)


def room(c, u, r, edit=False, *, access_only=False):
    fields = (
        "r.status,d.domain_id"
        if access_only
        else "r.*,d.domain_id,author.display owner_display"
    )
    sql, args = room_access(u, edit)
    a = check(
        one(
            c,
            "select " + fields + sql + " and r.id=%s" + (" for update" if edit else ""),
            *args,
            r,
        ),
        "会话不存在或你没有查看权限",
    )
    domain = a.pop("domain_id")
    if u.get("space") and domain not in (None, PERSONAL) and u["space"] != domain:
        check(False, "请先切换到该会话所属空间")
    c.fac_space = domain
    return a


def emit(c, r, kind, actor, text="", **extra):
    # Order per-room commits before MySQL allocates the next stream cursor.
    one(c, "select id from rooms where id=%s for update", r)
    run(
        c,
        "insert into timeline(room,kind,actor,body,meta,ts) values(%s,%s,%s,%s,%s,%s)",
        r,
        kind,
        actor,
        text,
        dump(extra),
        now(),
    )
    run(c, "update rooms set updated=%s where id=%s", now(), r)
    trace(
        kind,
        room=r,
        **{
            k: v
            for k, v in extra.items()
            if k
            in (
                "phase",
                "call",
                "step",
                "version",
                "cmd",
                "tokens",
                "skills",
                "agent",
                "count",
                "pages",
                "status",
                "run",
                "revision",
                "hash",
                "model",
                "request",
                "elapsed",
                "protocol",
                "grant",
            )
        },
    )


def asset(c, owner, i, kind=None):
    a = check(
        one(c, "select * from assets where owner=%s and id=%s and removed=0", owner, i),
        "所需配置不存在或已移除",
        409,
    )
    require(not kind or kind == a["kind"], "配置类型错误")
    a["data"] = json.loads(a["data"])
    return a


def create(c, owner, kind, name, data, key="", ident=None):
    i = ident or uid()
    run(
        c,
        "insert into assets(id,owner,kind,name,data,cred,updated) values(%s,%s,%s,%s,%s,%s,%s)",
        i,
        owner,
        kind,
        name,
        dump(data),
        cipher.encrypt(key.encode()).decode() if key else "",
        now(),
    )
    trace("asset.create", owner=owner, kind=kind, id=i)
    import governance

    governance.index_asset(c, i)
    return i


def init():
    with tx() as c:
        for q in [
            "members(id char(24) primary key,name varchar(64) unique,display varchar(80),pw varchar(255),lvl int,parent char(24),active int default 1,prefs text,ts bigint)",
            "logins(token char(64) primary key,owner char(24),expiry bigint)",
            "invites(token char(64) primary key,issuer char(24),lvl int,expiry bigint)",
            "assets(id char(24) primary key,owner char(24),kind varchar(12),name varchar(120),data longtext,cred text,rev int default 1,removed int default 0,updated bigint,index(owner))",
            "shares(id char(24) primary key,owner char(24),target char(24),asset char(24),state varchar(20),cap bigint,expiry bigint,ts bigint)",
            "rooms(id char(24) primary key,owner char(24),title varchar(180),goal longtext,snap longtext,files text,status varchar(24),version int default 0,removed int default 0,updated bigint,index(owner))",
            "timeline(seq bigint auto_increment primary key,room char(24),kind varchar(24),actor varchar(120),body mediumtext,meta mediumtext,ts bigint,index(room,seq))",
            "jobs(id char(36) primary key,room char(24),kind varchar(15),body longtext,state varchar(16),ts bigint, index(room,state))",
            "calls(id char(24) primary key,room char(24),owner char(24),job char(36),step varchar(100),actor varchar(120),model varchar(256),actual varchar(256),state varchar(16),tokens bigint,ts bigint,elapsed bigint,output mediumtext,receipt varchar(256),details longtext,grantid char(24),unique(job,step))",
            "review_gates(room char(24) primary key,stage varchar(24),partial bool default 0)",
            "discussion(room char(24),ticket bigint,speaker char(24),recipient char(24),intent varchar(16),body longtext,digest char(64),state varchar(16),published bigint,answer bigint,primary key(room,ticket),unique(room,digest))",
            "deliveries(room char(24), agent char(24), rev int, summary mediumtext, body longtext, updated bigint, primary key(room,agent))",
            "delivery_files(room char(24),agent char(24),id varchar(96),content mediumblob,primary key(room,agent,id))",
            "outputs(room char(24),version int,body mediumtext,ts bigint,primary key(room,version))",
        ]:
            run(c, "create table if not exists " + q)

    import governance

    governance.migrate()
    with tx() as c:
        # A single grant, request or receipt can name many Skills. Existing
        # installations may still use TEXT (64 KiB) and 24-character job refs.
        # Check each column independently so interrupted upgrades can resume.
        for table, column in (
            ("rooms", "goal"),
            ("release_flags", "reason"),
            ("publication_scope", "reason"),
            ("jobs", "body"),
            ("calls", "details"),
            ("published_items", "links"),
        ):
            if one(
                c,
                """select 1 from information_schema.columns
                   where table_schema=database() and table_name=%s and column_name=%s
                   and data_type in ('varchar','tinytext','text','mediumtext')""",
                table,
                column,
            ):
                run(c, f"alter table {table} modify column {column} longtext")
        if one(
            c,
            """select 1 from information_schema.columns where table_schema=database()
               and table_name='inbox' and column_name='ref_id'
               and data_type='char' and character_maximum_length < 36""",
        ):
            run(c, "alter table inbox modify column ref_id char(36) not null")
        run(c, """create table if not exists native_runs(
            id char(24) primary key,room char(24),job char(36),agent varchar(96),
            skill char(24),meta longtext,result longtext,ts bigint,
            unique(job,agent,skill), index(room,ts))""")


def bootstrap():
    import sys

    init()
    body = json.load(sys.stdin)
    with tx() as c:
        require(not one(c, "select id from members limit 1"), "已初始化")
        owner = uid()
        run(
            c,
            "insert into members(id,name,display,lvl,pw,prefs,ts) values(%s,%s,%s,0,%s,%s,%s)",
            owner,
            body["name"],
            "平台负责人",
            body["pw_hash"],
            "{}",
            now(),
        )
        if body.get("profile"):
            d = json.loads(cipher.decrypt(body["profile"].encode()))
            key = d.pop("key")
            create(
                c, owner, "model", body.get("profile_name") or "Imported model", d, key
            )


if __name__ == "__main__":
    bootstrap()
