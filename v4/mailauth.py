"""Invite-only enrollment and verified addresses for password accounts."""

import hmac
import json
import re
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid, formataddr, formatdate

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, BackgroundTasks, Request
from sqlalchemy.exc import IntegrityError

import accounts
import governance
import spaces
import invitation_codes
from db import check, now, one, ph, require, run, secret, sha, trace, tx, uid

SCHEMA = [
    "verified_mail(person char(24) primary key,address char(64) unique,hint varchar(255),provider bool,ts bigint)",
    "mail_proofs(slot char(64) primary key,person char(24),address char(64),proof char(64),expires bigint,index(expires),index(person))",
]


def digest(value):
    return hmac.digest(secret("seal"), ("mail:v1:" + value).encode(), "sha256").hex()


def email(value):
    try:
        return validate_email(
            str(value or "").strip(), check_deliverability=False, allow_smtputf8=False
        ).normalized.lower()
    except EmailNotValidError:
        require(False, "请输入有效的邮箱地址")


def hint(value):
    local, domain = value.rsplit("@", 1)
    return local[0] + "***@" + domain


def remember(c, person, address, provider=False):
    try:
        run(
            c,
            "insert into verified_mail values(%s,%s,%s,%s,%s)",
            person,
            digest(address),
            hint(address),
            provider,
            now(),
        )
    except IntegrityError:
        check(False, "该邮箱已绑定账号，请使用原账号登录", 409)


def send(address, purpose, code):
    cfg = json.loads(secret("smtp_config"))
    tls = ssl.create_default_context()
    msg = EmailMessage()
    msg["Message-ID"] = make_msgid(domain=cfg["from"].rsplit("@",1)[1])
    msg["Date"] = formatdate(localtime=False)
    msg["From"] = formataddr(("Factuality",cfg["from"]))
    msg["To"] = address
    label = {"signup": "注册", "reset": "重置密码", "bind": "绑定邮箱"}[purpose]
    msg["Subject"] = "Factuality · " + label + "验证码"
    msg.set_content(
        f"您的{label}验证码为 {code}，10 分钟内有效。请勿向他人透露。\n如非本人操作，请忽略本邮件。"
    )
    host, port = cfg["host"], int(cfg["port"])
    if str(cfg.get("ssl")).lower() == "true":
        connection = smtplib.SMTP_SSL(host, port, timeout=12, context=tls)
    else:
        connection = smtplib.SMTP(host, port, timeout=12)
    with connection as smtp:
        if not isinstance(connection, smtplib.SMTP_SSL):
            smtp.starttls(context=tls)
        if str(cfg.get("auth")).lower() == "true":
            smtp.login(cfg["user"], secret("smtp_password").decode())
        smtp.send_message(msg)
    return str(msg["Message-ID"])


def deliver(address, purpose, slot, code):
    try:
        send(address, purpose, code)
        trace("mail.sent", purpose=purpose)
    except Exception as e:
        trace("mail.failed", purpose=purpose, reason=type(e).__name__)
        with tx() as c:
            run(
                c,
                "delete from mail_proofs where slot=%s and proof=%s",
                slot,
                digest(slot + code),
            )
        if purpose != "reset":
            check(False, "邮件未发出，请稍后重试", 503)


def issue(c, purpose, key, person, address):
    slot = sha(purpose + ":" + key)
    run(c, "delete from mail_proofs where expires<=%s", now())
    row = one(c, "select expires from mail_proofs where slot=%s for update", slot)
    check(
        not row or row["expires"] <= now() + 540000, "请在 60 秒后重新获取验证码", 429
    )
    code = f"{secrets.randbelow(1000000):06d}"
    run(
        c,
        "replace into mail_proofs values(%s,%s,%s,%s,%s)",
        slot,
        person,
        digest(address),
        digest(slot + code),
        now() + 600000,
    )
    return address, purpose, slot, code


def verify(c, purpose, key, person, address, x):
    slot = sha(purpose + ":" + key)
    code = str(x.get("pin", "")).strip()
    require(re.fullmatch(r"[0-9]{6}", code), "请输入 6 位邮箱验证码")
    check(
        run(
            c,
            "delete from mail_proofs where slot=%s and person=%s and address=%s and proof=%s and expires>%s",
            slot,
            person,
            digest(address),
            digest(slot + code),
            now(),
        ).rowcount
        == 1,
        "验证码错误或已过期，请检查邮箱或重新获取",
        422,
    )


def invitation(c, x):
    h = invitation_codes.token_hash(x.get("token"))
    scoped = invitation_codes.group_gate(c, h, signup=True)
    if scoped:
        return scoped
    a = one(
        c,
        "select * from invites where token=%s and expiry>%s for update",
        h,
        now(),
    )
    msg = "邀请码无效、已使用或已过期，请联系邀请人重新获取"
    require(a, msg)
    issuer = one(
        c, "select id,lvl from members where id=%s and active=1 for update", a["issuer"]
    )
    require(
        issuer
        and issuer["lvl"] + 1 == a["lvl"]
        and (issuer["lvl"] == 0 or spaces.role(c, issuer["id"], issuer["id"]) == 1),
        msg,
    )
    a["managed"] = bool(one(c, "select id from invitation_codes where digest=%s and wrapped is not null", a["token"]))
    return a


def signup_key(a, address):
    # Keep in-flight proofs from before the migration valid.
    return a["token"] + ":" + digest(address) if a["managed"] else a["token"]


def new_password(x, address):
    p = x.get("password")
    require(
        isinstance(p, str)
        and 12 <= len(p) <= 128
        and p.strip()
        and p.lower() != address,
        "密码需为 12 至 128 个字符，且不能与邮箱相同",
    )
    require(p == x.get("confirm"), "两次输入的密码不一致")
    return p


def available(c, address):
    check(
        not one(c, "select 1 from verified_mail where address=%s", digest(address)),
        "该邮箱已绑定账号，请使用原账号登录",
        409,
    )


def reset_target(c, address):
    return one(
        c,
        "select m.id,m.pw from members m join verified_mail v on v.person=m.id where v.address=%s and not v.provider and m.active=1 for update",
        digest(address),
    )


def router(auth):
    r = APIRouter(prefix="/api")

    @r.post("/register/code")
    def signup_code(x: dict):
        address = email(x.get("email"))
        accounts.throttle("invite-check", 180)
        with tx() as c:
            a = invitation(c, x)
            available(c, address)
            accounts.throttle("send:" + address, 4)
            message = issue(c, "signup", signup_key(a, address), a["issuer"], address)
        deliver(*message)
        return {"ok": True}

    @r.post("/register")
    def register(x: dict):
        address = email(x.get("email"))
        accounts.throttle("enroll:" + address, 8)
        name = str(x.get("name") or "").strip()
        display = str(x.get("display") or "").strip()
        require(
            re.fullmatch(r"[A-Za-z0-9._-]{3,48}", name) and 0 < len(display) <= 60,
            "请填写姓名，用户名限 3 至 48 位英文、数字、点、下划线或短横线",
        )
        password = new_password(x, address)
        require(password.lower() != name.lower(), "密码不能与用户名相同")
        with tx() as c:
            a = invitation(c, x)
            verify(c, "signup", signup_key(a, address), a["issuer"], address, x)
            available(c, address)
            person = uid()
            try:
                run(
                    c,
                    "insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,%s,%s,%s,%s,'{}',%s)",
                    person,
                    name,
                    display,
                    ph.hash(password),
                    a["lvl"],
                    a["issuer"] if not a.get("gid") or a["gid"] == a["issuer"] else None,
                    now(),
                )
            except IntegrityError:
                check(False, "用户名已使用，请换一个", 409)
            remember(c, person, address)
            g = a.get("gid", "")
            if g:
                # Never infer a secondary group's membership from the issuer's home group.
                run(c, "insert into membership values(%s,%s)", person, g)
                run(c, "insert into group_members values(%s,%s,2,1)", g, person)
                spaces.audit(c, {"id": person}, g, "join")
            else:
                governance.membership(c)
            invitation_codes.consume(c, a["token"], person, g, via="register")
        return {"ok": True, "group": g}

    @r.post("/recovery/code")
    def reset_code(x: dict, bg: BackgroundTasks):
        address = email(x.get("email"))
        accounts.throttle("reset-send:" + address, 4)
        accounts.throttle("reset-send-global", 150)
        key = digest(address)
        with tx() as c:
            account = reset_target(c, address)
            if account and not one(
                c,
                "select 1 from mail_proofs where slot=%s and expires>%s",
                sha("reset:" + key),
                now() + 540000,
            ):
                bg.add_task(deliver, *issue(c, "reset", key, account["id"], address))
        return {"ok": True}

    @r.post("/recovery/reset")
    def reset(x: dict):
        address = email(x.get("email"))
        accounts.throttle("reset:" + address, 8)
        p = new_password(x, address)
        with tx() as c:
            a = reset_target(c, address)
            require(a, "验证码错误或已过期，请检查邮箱或重新获取")
            o = a["id"]
            verify(c, "reset", digest(address), o, address, x)
            if accounts.enabled(c, o):
                check(x.get("code"), "请填写动态码或恢复码", 409)
                accounts.factor(c, o, x["code"])
            try:
                same = ph.verify(a["pw"], p)
            except accounts.VerifyMismatchError:
                same = False
            require(not same, "请使用与当前密码不同的新密码")
            run(c, "update members set pw=%s where id=%s", ph.hash(p), o)
            run(c, "delete from logins where owner=%s", o)
            run(c, "delete from password_checks where person=%s", o)
            run(c, "delete from mail_proofs where person=%s", o)
        return {"ok": True}

    @r.post("/security/mail/{action}")
    def bind(action: str, x: dict, req: Request, u=auth):
        require(action in ("code", "confirm"))
        address = email(x.get("email"))
        o = u["id"]
        accounts.throttle("bind:" + o, 8)
        with tx() as c:
            key = accounts.current_login(c, o, req)
            check(
                not one(c, "select 1 from verified_mail where person=%s", o),
                "已绑定邮箱",
                409,
            )
            available(c, address)
            if action == "code":
                accounts.password(c, u, x)
                accounts.factor(c, o, x.get("code"))
                accounts.throttle("send:" + address, 4)
                message = issue(c, "bind", key, o, address)
            else:
                verify(c, "bind", key, o, address, x)
                remember(c, o, address)
                return {"ok": True}
        deliver(*message)
        return {"ok": True}

    return r
