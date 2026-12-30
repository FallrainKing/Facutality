"""MFA and session controls for legacy password users."""

import pyotp, hmac
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Request
from db import *

SCHEMA = [
    "totp_factors(person char(24) primary key,seed text,confirmed bool,counter bigint,ts bigint)",
    "backup_codes(person char(24),digest char(64),primary key(person,digest))",
    "auth_failures(bucket char(64),ts bigint,index(bucket,ts))",
    "login_devices(token char(64) primary key,device char(24) unique,started bigint,agent varchar(100))",
    "password_checks(login_hash char(64) primary key,person char(24),proof char(64),expiry bigint,index(person),index(expiry))",
]


def throttle(key, limit=10):
    with tx() as c:
        run(c, "delete from auth_failures where ts<%s", now() - 300000)
        check(
            one(c, "select count(*) n from auth_failures where bucket=%s", sha(key))[
                "n"
            ]
            < limit,
            "操作过于频繁，请稍后再试",
            429,
        )
        run(c, "insert into auth_failures values(%s,%s)", sha(key), now())


def local_hash(c, person):
    row = check(
        one(c, "select pw from members where id=%s and active=1 for update", person)
    )
    check(row["pw"].startswith("$argon2"), "请在邮箱登录服务中管理密码")
    return row["pw"]


def password(c, u, x):
    p = local_hash(c, u["id"])
    try:
        ph.verify(p, x.get("password") or "")
    except Exception:
        check(False, "当前密码错误，请重试")


def current_login(c, person, req):
    token = sha(req.cookies["fac4"])
    check(
        one(
            c,
            "select 1 from logins where owner=%s and token=%s and expiry>%s for update",
            person,
            token,
            now(),
        ),
        "请重新登录",
        401,
    )
    return token


def enabled(c, o):
    return bool(one(c, "select 1 from totp_factors where person=%s and confirmed=1", o))


def factor(c, o, code, setup=False):
    a = one(c, "select * from totp_factors where person=%s for update", o)
    code = str(code or "").strip()
    if not setup and not (a and a["confirmed"]):
        return
    require(
        a and (not setup or (not a["confirmed"] and now() - a["ts"] < 600000)),
        "请重新开始绑定",
    )
    if (
        not setup
        and len(code) > 6
        and run(
            c, "delete from backup_codes where person=%s and digest=%s", o, sha(code)
        ).rowcount
    ):
        trace("factor.recovery", owner=o)
        return
    otp = pyotp.TOTP(cipher.decrypt(a["seed"].encode()).decode())
    tick = now() // 30000
    matched = next(
        (
            t
            for t in [tick, tick - 1, tick + 1]
            if t > a["counter"]
            and hmac.compare_digest(otp.at(t * 30).encode(), code.encode())
        ),
        None,
    )
    check(matched, "动态码无效或已使用，请等待下一个动态码", 403)
    run(c, "update totp_factors set counter=%s,confirmed=1 where person=%s", matched, o)


def router(auth):
    r = APIRouter(prefix="/api/security")

    @r.get("")
    def status(req: Request, u=auth):
        with tx() as c:
            o = u["id"]
            # Assign non-secret handles lazily to sessions created before 4.3.
            for l in rows(
                c,
                "select l.token,l.expiry from logins l left join login_devices d on l.token=d.token where l.owner=%s and l.expiry>%s and d.token is null",
                o,
                now(),
            ):
                run(
                    c,
                    "insert ignore into login_devices values(%s,%s,%s,'')",
                    l["token"],
                    uid(),
                    l["expiry"] - 86400000,
                )
            devices = rows(
                c,
                "select device,started,agent,l.token=%s as current_login from logins l join login_devices d on d.token=l.token where l.owner=%s and l.expiry>%s order by started desc",
                sha(req.cookies["fac4"]),
                o,
                now(),
            )
            return dict(
                email=(
                    one(c, "select hint from verified_mail where person=%s", o) or {}
                ).get("hint"),
                mfa=enabled(c, o),
                devices=devices,
                local=one(c, "select pw from members where id=%s", o)["pw"].startswith(
                    "$argon2"
                ),
            )

    @r.delete("/device/{device}")
    def revoke(device: str, req: Request, u=auth):
        with tx() as c:
            run(
                c,
                "delete l from logins l join login_devices d on d.token=l.token where l.owner=%s and d.device=%s and l.token<>%s",
                u["id"],
                device,
                sha(req.cookies["fac4"]),
            )
        return {"ok": True}

    @r.post("/password/verify")
    def verify_password(x: dict, req: Request, u=auth):
        o = u["id"]
        throttle("password" + o)
        with tx() as c:
            password(c, u, x)
            login = current_login(c, o, req)
            factor(c, o, x.get("code"))
            proof = secrets.token_urlsafe(32)
            run(c, "delete from password_checks where expiry<=%s", now())
            run(
                c,
                "replace into password_checks values(%s,%s,%s,%s)",
                login,
                o,
                sha(proof),
                now() + 300000,
            )
            return dict(token=proof)

    @r.post("/password/change")
    def change_password(x: dict, req: Request, u=auth):
        o = u["id"]
        token, new = x.get("token"), x.get("password")
        with tx() as c:
            old = local_hash(c, o)
            login = current_login(c, o, req)
            check(
                isinstance(token, str)
                and one(
                    c,
                    "select 1 from password_checks where login_hash=%s and person=%s and proof=%s and expiry>%s for update",
                    login,
                    o,
                    sha(token),
                    now(),
                ),
                "验证已失效，请重新验证身份",
                403,
            )
            require(isinstance(new, str) and len(new) >= 12, "新密码不少于 12 位")
            require(new == x.get("confirm"), "两次输入的新密码不一致")
            try:
                ph.verify(old, new)
            except VerifyMismatchError:
                pass
            else:
                require(False, "新密码不能与当前密码相同")
            run(c, "update members set pw=%s where id=%s", ph.hash(new), o)
            run(c, "delete from mail_proofs where person=%s", o)
            run(c, "delete from password_checks where person=%s", o)
            run(c, "delete from logins where owner=%s and token<>%s", o, login)
            trace("password.changed", owner=o)
            return {"ok": True}

    @r.post("/factor/{op}")
    def update(op: str, x: dict, req: Request, u=auth):
        o = u["id"]
        throttle("factor" + o)
        with tx() as c:
            password(c, u, x)
            if op == "begin":
                seed = pyotp.random_base32()
                run(
                    c,
                    "insert into totp_factors values(%s,%s,0,0,%s) on duplicate key update seed=if(confirmed,seed,values(seed)),ts=if(confirmed,ts,values(ts))",
                    o,
                    cipher.encrypt(seed.encode()).decode(),
                    now(),
                )
                check(not enabled(c, o))
                return dict(seed=seed)
            require(op in ("confirm", "disable") and (op == "confirm" or enabled(c, o)))
            factor(c, o, x.get("code"), op == "confirm")
            run(c, "delete from mail_proofs where person=%s", o)
            run(c, "delete from password_checks where person=%s", o)
            run(c, "delete from backup_codes where person=%s", o)
            run(
                c,
                "delete from logins where owner=%s and token<>%s",
                o,
                sha(req.cookies["fac4"]),
            )
            codes = []
            if op == "disable":
                run(c, "delete from totp_factors where person=%s", o)
            else:
                for _ in range(8):
                    codes.append(secrets.token_hex(8))
                    run(c, "insert into backup_codes values(%s,%s)", o, sha(codes[-1]))
            trace("factor." + op, owner=o)
            return dict(codes=codes)

    return r
