"""Opt-in Keycloak login for existing members. No email or name matching."""

import os, accounts
from db import uid
import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError

from db import (
    check,
    cipher,
    dump,
    json,
    now,
    one,
    ph,
    require,
    run,
    secret,
    sha,
    trace,
    tx,
    user,
)

SCHEMA = [
    "external_identities(issuer varbinary(512), subject varbinary(255), person char(24), ts bigint, primary key(issuer,subject),unique(issuer,person))",
    "login_challenges(state_hash char(64) primary key, browser_hash char(64), payload text, expiry bigint, index(expiry))",
]


def issue(c, person, res, agent=""):
    t = secrets.token_urlsafe(32)
    run(c, "insert into logins values(%s,%s,%s)", sha(t), person, now() + 86400000)
    res.set_cookie("fac4", t, secure=True, httponly=True, samesite="lax", max_age=86400)
    run(
        c,
        "insert into login_devices values(%s,%s,%s,%s)",
        sha(t),
        uid(),
        now(),
        agent[:100],
    )
    trace("login", owner=person)


def configuration():
    issuer = os.getenv("FAC_OIDC_ISSUER", "").rstrip("/")
    if not issuer:
        return None
    origin = os.environ["FAC_APP_ORIGIN"].rstrip("/")
    for url in [issuer, origin]:
        p = urlsplit(url)
        require(
            p.scheme == "https"
            and p.hostname
            and not (p.username or p.password or p.query or p.fragment)
        )
    require(not urlsplit(origin).path)
    return issuer, origin + "/api/identity/callback", os.environ["FAC_OIDC_CLIENT"]


def client(issuer, client_id):
    from authlib.integrations.starlette_client import OAuth

    endpoint = issuer + "/protocol/openid-connect"
    back = (
        "http://keycloak:8080/identity/realms/factuality/protocol/openid-connect"
        if os.getenv("FAC_BUILTIN_IDENTITY") == "1"
        else endpoint
    )
    return OAuth().register(
        name="keycloak",
        client_id=client_id,
        client_secret=secret("oidc").decode(),
        authorize_url=endpoint + "/auth",
        access_token_url=back + "/token",
        jwks_uri=back + "/certs",
        issuer=issuer,
        id_token_signing_alg_values_supported=["RS256"],
        client_kwargs={
            "scope": "openid profile email",
            "code_challenge_method": "S256",
            "timeout": 10,
        },
    )


def consume(c, state, browser):
    a = check(
        one(
            c,
            "select payload from login_challenges where state_hash=%s and browser_hash=%s and expiry>%s for update",
            sha(state),
            sha(browser),
            now(),
        )
    )
    run(c, "delete from login_challenges where state_hash=%s", sha(state))
    return json.loads(cipher.decrypt(a["payload"].encode()))


def identify(c, issuer, subject, link, cookie):
    require(isinstance(subject, str) and 0 < len(subject.encode()) <= 255)
    if link:
        check(link == user(c, cookie)["id"])
        try:
            run(
                c,
                "insert into external_identities values(%s,%s,%s,%s)",
                issuer.encode(),
                subject.encode(),
                link,
                now(),
            )
        except IntegrityError:
            check(False, "此身份已绑定", 409)
        trace("identity.bound", owner=link)
    return check(
        one(
            c,
            "select m.id from external_identities e join members m on m.id=e.person where e.issuer=%s and e.subject=%s and m.active=1",
            issuer.encode(),
            subject.encode(),
        )
    )["id"]


def router(auth):
    r = APIRouter(prefix="/api/identity")

    @r.get("")
    def status(req: Request):
        cfg = configuration()
        if not cfg:
            return {"enabled": False}
        bound = False
        if req.cookies.get("fac4"):
            with tx() as c:
                bound = bool(
                    one(
                        c,
                        "select e.person from external_identities e join logins l on e.person=l.owner where l.token=%s and l.expiry>%s and e.issuer=%s",
                        sha(req.cookies["fac4"]),
                        now(),
                        cfg[0].encode(),
                    )
                )
        return {
            "enabled": True,
            "bound": bound,
            "signup": os.getenv("FAC_SIGNUP") == "1",
            "account": cfg[0] + "/account/",
        }

    async def start(res, link="", register=False):
        issuer, callback, cid = check(configuration())
        result = await client(issuer, cid).create_authorization_url(
            callback, prompt="create" if register else "login"
        )
        browser = secrets.token_urlsafe(32)
        payload = dict(
            link=link,
            issuer=issuer,
            nonce=result["nonce"],
            verifier=result["code_verifier"],
        )
        with tx() as c:
            run(c, "delete from login_challenges where expiry<=%s", now())
            run(
                c,
                "insert into login_challenges values(%s,%s,%s,%s)",
                sha(result["state"]),
                sha(browser),
                cipher.encrypt(dump(payload).encode()).decode(),
                now() + 900000,
            )
        res.set_cookie(
            "__Host-fac-login",
            browser,
            secure=True,
            httponly=True,
            samesite="lax",
            max_age=900,
        )
        return {"url": result["url"]}

    @r.post("/login")
    async def login(res: Response):
        return await start(res)

    @r.post("/register")
    async def register(res: Response):
        check(os.getenv("FAC_SIGNUP") == "1")
        return await start(res, register=True)

    @r.post("/link")
    async def link(x: dict, res: Response, u=auth):
        accounts.throttle("link" + u["id"])
        with tx() as c:
            accounts.password(c, u, x)
            accounts.factor(c, u["id"], x.get("code"))
        return await start(res, u["id"])

    @r.get("/callback")
    async def callback(req: Request, state: str = "", code: str = ""):
        try:
            issuer, uri, cid = check(configuration())
            with tx() as c:
                data = consume(c, state, req.cookies.get("__Host-fac-login", ""))
            check(data["issuer"] == issuer and code)
            oauth = client(issuer, cid)
            token = await oauth.fetch_access_token(
                redirect_uri=uri, code=code, code_verifier=data["verifier"]
            )
            claims = await oauth.parse_id_token(
                token,
                nonce=data["nonce"],
                claims_options={"iss": {"essential": True, "value": issuer}},
                leeway=30,
            )
            check(
                claims and claims["iss"] == issuer and claims["nonce"] == data["nonce"]
            )
            res = RedirectResponse(
                "/#/settings/account" if data["link"] else "/#/dashboard", 303
            )
            with tx() as c:
                cookie = req.cookies.get("fac4", "")
                check(
                    claims.get("email_verified") is True and claims.get("email"),
                    "请先验证邮箱",
                )
                if (
                    not data["link"]
                    and os.getenv("FAC_SIGNUP") == "1"
                    and not one(
                        c,
                        "select person from external_identities where issuer=%s and subject=%s",
                        issuer.encode(),
                        claims["sub"].encode(),
                    )
                ):
                    person = uid()
                    display = str(
                        claims.get("name") or claims.get("given_name") or "新成员"
                    )[:60]
                    run(
                        c,
                        "insert into members(id,name,display,pw,lvl,prefs,ts) values(%s,%s,%s,'!',2,'{}',%s)",
                        person,
                        "member-" + person[:12],
                        display,
                        now(),
                    )
                    run(c, "insert into new_members values(%s)", person)
                    run(
                        c,
                        "insert into external_identities values(%s,%s,%s,%s)",
                        issuer.encode(),
                        claims["sub"].encode(),
                        person,
                        now(),
                    )
                    trace("identity.registered", owner=person)
                person = identify(c, issuer, claims["sub"], data["link"], cookie)
                if not data["link"]:
                    # auth_time is optional. End stale app sessions even when
                    # the provider omits it after a password reset.
                    run(c, "delete from logins where owner=%s", person)
                run(c, "delete from logins where token=%s", sha(cookie))
                issue(c, person, res, req.headers.get("user-agent", ""))
        except Exception as exc:
            trace("identity.rejected", reason=type(exc).__name__)
            res = RedirectResponse("/#/identity-error", 303)
        res.delete_cookie(
            "__Host-fac-login", secure=True, httponly=True, samesite="lax"
        )
        res.headers["Referrer-Policy"] = "no-referrer"
        return res

    return r
