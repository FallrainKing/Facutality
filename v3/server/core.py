import json, os, time, secrets, hashlib
from pathlib import Path
from sqlalchemy import create_engine, URL
from fastapi import HTTPException
from app.db import password, secret, hashstr

path = Path("/store")
engine = create_engine(
    URL.create(
        "mysql+pymysql",
        username="fac",
        password=Path("/run/secrets/db").read_text().strip(),
        host=os.getenv("DB_HOST", "mysql"),
        port=int(os.getenv("DB_PORT", "3306")),
        database="fac",
        query={"charset": "utf8mb4"},
    ),
    pool_pre_ping=True,
    pool_recycle=300,
    hide_parameters=True,
    isolation_level="READ COMMITTED",
)
tx = engine.begin


def run(c, sql, *a):
    return c.exec_driver_sql(sql, tuple(a))


def one(c, sql, *a):
    r = run(c, sql, *a).mappings().first()
    return dict(r) if r else None


def rows(c, sql, *a):
    return list(map(dict, run(c, sql, *a).mappings()))


def uid():
    return secrets.token_hex(16)


def now():
    return time.time_ns() // 1000000


def dump(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False)


def valid(x, msg="无权限访问", status=403):
    if not x:
        raise HTTPException(status, msg)
    return x


def action(c, u, kind, target):
    run(
        c,
        "INSERT INTO actions(actor,verb,subject,created) VALUES(%s,%s,%s,%s)",
        u["id"],
        kind,
        target,
        now(),
    )


def event(c, j, stage, **kw):
    run(
        c,
        "INSERT INTO events(job,stage,payload,created) VALUES(%s,%s,%s,%s)",
        j,
        str(stage)[:500],
        dump(kw),
        now(),
    )


def domain(c, name):
    d = uid()
    run(
        c,
        "insert into domains(id,name,invite,created) values(%s,%s,%s,%s)",
        d,
        name,
        secrets.token_hex(20),
        now(),
    )
    return d


def user(c, d, name, pw, level, ident=None):
    i = ident or uid()
    run(
        c,
        "insert into users(id,domain,name,pw,level,created) values(%s,%s,%s,%s,%s,%s)",
        i,
        d,
        name,
        pw,
        level,
        now(),
    )
    return i


def config(c, d, selection=None):
    a = one(c, "select * from domains where id=%s FOR UPDATE", d)
    if selection:
        a.update(model=selection.get("model"), skill=selection.get("skill"))
    m = one(
        c,
        "select * from profiles where id=%s and domain=%s and kind='model' and enabled and not removed",
        a["model"],
        d,
    )
    s = one(
        c,
        "select * from profiles where id=%s and domain=%s and kind='skill' and enabled and not removed",
        a["skill"],
        d,
    )
    if not (m and s):
        return None
    return dict(
        json.loads(m["config"]),
        **{
            k: v
            for k, v in json.loads(s["config"]).items()
            if k in ["prompt", "format"]
        }
    ) | dict(
        model_name=m["name"], model_id=m["id"], skill_name=s["name"], skill_id=s["id"]
    )


def enqueue(c, d, v, selection=None, follow=None):
    owner = one(
        c,
        "select s.id,s.owner from versions v join submissions s on v.submission=s.id where v.id=%s and s.domain=%s",
        v,
        d,
    )
    valid(
        one(
            c,
            "select id from users where domain=%s and level=1 and not disabled for update",
            d,
        ),
        "管理员已停用，暂时无法启动审查",
    )
    pref = None
    if not selection:
        pref = one(
            c,
            "select * from preferences where domain=%s and target in (%s,%s) order by temporary desc limit 1 for update",
            d,
            owner["id"],
            owner["owner"],
        )
    cfg = config(c, d, selection or pref)
    if selection:
        valid(cfg, "所选连接或 Skill 不可用，请联系本域管理员重新选择", 400)
    if pref and cfg and pref["temporary"]:
        run(
            c,
            "delete from preferences where domain=%s and target=%s",
            d,
            pref["target"],
        )
    j = uid()
    run(
        c,
        "insert into jobs(id,domain,version_id,state,config,profile,skill,error,created,updated) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        j,
        d,
        v,
        "queued" if cfg else "failed",
        dump(cfg or {}),
        (cfg or {}).get("model_id"),
        (cfg or {}).get("skill_id"),
        None if cfg else "管理员尚未配置可用的审查服务",
        now(),
        now(),
    )
    if follow:
        run(
            c,
            "update jobs set parent_job=%s,question=%s,asked_by=%s where id=%s",
            *follow,
            j
        )
    event(c, j, "提交已接收" if cfg else "未配置模型或已启用的 Skill")
    return j
