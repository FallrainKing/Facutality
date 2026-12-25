import re, hmac
from collections import defaultdict, deque
from threading import Lock
from fastapi import FastAPI, Request, Response, Depends
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from app.skill_packages import Package, parse_uploads, export_zip, DEFAULTS
from app.gateway import endpoint, GatewayError
from .core import *
from . import views

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


@app.middleware("http")
async def secure(r: Request, next):
    if r.method not in ("GET", "HEAD"):
        if r.headers.get("x-facutality") != "1":
            return Response(status_code=403)
        if not (0 <= int(r.headers.get("content-length", -1)) <= 53 * 1024**2):
            return Response(status_code=413)
    res = await next(r)
    res.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:; object-src 'none'; frame-ancestors 'self'; base-uri 'none'",
        }
    )
    return res


@app.exception_handler(IntegrityError)
async def dup(r, exc):
    return JSONResponse({"detail": "名称重复或记录已变更，请刷新后重试"}, 409)


def check(test, msg="参数不正确"):
    return valid(test, msg, 400)


def me(r: Request):
    with tx() as c:
        return valid(
            one(
                c,
                "select u.id,u.name,u.display_name,u.real_name,u.contact,u.domain,u.level,d.name space from logins l join users u on u.id=l.user_id left join domains d on d.id=u.domain where digest=%s and purpose='login' and expires>%s and not disabled",
                hashstr(r.cookies.get("fac3", "")),
                now(),
            ),
            "请重新登录",
            401,
        )


U = Depends(me)


def reviewer(u):
    valid(u["level"] < 2)


def admin(u):
    valid(u["level"] == 1)


def scope(u, s="s"):
    if not u["level"]:
        return "1", ()
    if u["level"] == 1:
        return s + ".domain=%s", (u["domain"],)
    return s + ".domain=%s AND " + s + ".owner=%s", (u["domain"], u["id"])


def thread(c, u, i, lock=False):
    q, p = scope(u)
    return valid(
        one(
            c,
            "SELECT s.* FROM submissions s WHERE s.id=%s AND "
            + q
            + (" FOR UPDATE" if lock else ""),
            i,
            *p,
        ),
        "没有访问权限",
        404,
    )


def credentials(b):
    name = str(b.get("name", "")).strip()
    pw = b.get("password", "")
    check(
        re.fullmatch(r"[\w.@+-]{2,64}", name) and 10 <= len(pw) <= 160,
        "用户名 2–64 位，密码 10–160 位",
    )
    return name, password(pw)


def verify(pw, v):
    return hmac.compare_digest(password(pw, v.split(":")[0]), v)


attempts = defaultdict(deque)
mutex = Lock()


@app.post("/api/auth/{op}")
def auth(op: str, b: dict, res: Response, r: Request):
    with tx() as c:
        if op == "logout":
            run(
                c,
                "delete from logins where digest=%s",
                hashstr(r.cookies.get("fac3", "")),
            )
            res.delete_cookie("fac3")
            return
        check(op in ("login", "register"))
        with mutex:
            ip = r.client.host if r.client else "local"
            t = now()
            for k, limit in (
                ("login:" + str(b.get("name", ""))[:64], 12),
                ("origin:" + ip, 150),
            ):
                a = attempts[k]
                while a and a[0] < t - 60000:
                    a.popleft()
                valid(len(a) < limit, "尝试次数过多，请稍后再试", 429)
                a.append(t)
            if len(attempts) > 5000:
                for key in list(attempts):
                    if attempts[key][-1] < t - 60000:
                        del attempts[key]
        if op == "register":
            d = valid(
                one(
                    c,
                    "select d.id from domains d join users a on a.domain=d.id and a.level=1 where d.invite=%s and not a.disabled and (d.invite_until is null or d.invite_until>%s) FOR UPDATE",
                    b.get("invite", ""),
                    now(),
                ),
                "邀请已失效",
            )
            set_names(c, user(c, d["id"], *credentials(b), 2), b)
        a = one(
            c,
            "select * from users where name=%s and not disabled",
            str(b.get("name", "")).strip(),
        )
        valid(
            a and verify(b.get("password", ""), a["pw"]),
            "用户名或密码错误，或账号已停用",
        )
        token = secrets.token_urlsafe(32)
        run(
            c,
            "insert into logins values(%s,%s,%s,'login')",
            hashstr(token),
            a["id"],
            now() + 43200000,
        )
        run(c, "update users set last_login=%s where id=%s", now(), a["id"])
        res.set_cookie(
            "fac3",
            token,
            max_age=43200,
            httponly=True,
            samesite="lax",
            secure=os.getenv("COOKIE_TLS", "1") == "1",
        )
        action(c, a, op, a["id"])


@app.post("/api/password")
def change(b: dict, u=U):
    with tx() as c:
        a = one(c, "select pw from users where id=%s for update", u["id"])
        valid(verify(b.get("old", ""), a["pw"]), "原密码错误")
        check(10 <= len(b["password"]) <= 160, "密码至少 10 位")
        run(c, "update users set pw=%s where id=%s", password(b["password"]), u["id"])
        run(c, "delete from logins where user_id=%s", u["id"])
        action(c, u, "password", u["id"])


def set_names(c, t, b):
    for field in ("real_name", "display_name", "contact"):
        if field in b:
            value = b[field] or ""
            check(
                isinstance(value, str)
                and len(value) <= 128
                and all(ch.isprintable() for ch in value),
                "资料长度或字符无效",
            )
            run(c, f"update users set {field}=%s where id=%s", value.strip() or None, t)


@app.post("/api/account")
def account(b: dict, u=U):
    with tx() as c:
        set_names(c, u["id"], b)
        action(c, u, "account", u["id"])


@app.get("/api/tree")
def tree(u=U):
    reviewer(u)
    with tx() as c:
        q, p = scope(u, "u")
        return rows(
            c,
            "select u.id,u.name,u.display_name,u.real_name,u.contact,u.deleted_at,u.level,u.domain,u.disabled,u.last_login,u.created,d.name space, (select count(*) from submissions where owner=u.id and domain=u.domain) total from users u left join domains d on u.domain=d.id where "
            + q
            + " order by d.created,u.level,u.created",
            *p,
        )


@app.post("/api/tree/{op}")
def manage(op: str, b: dict, u=U):
    reviewer(u)
    with tx() as c:
        if op == "domain":
            valid(u["level"] == 0)
            name = b.get("space", "").strip()
            check(1 <= len(name) <= 96, "请输入域名")
            t = user(c, domain(c, name), *credentials(b), 1)
        elif op in ("invite", "rotate", "member"):
            admin(u)
            t = u["domain"]
            if op == "member":
                t = user(c, t, *credentials(b), 2)
            else:
                if op == "rotate" or not one(
                    c,
                    "select id from domains where id=%s and invite_until>%s",
                    t,
                    now(),
                ):
                    run(
                        c,
                        "update domains set invite=%s,invite_until=%s where id=%s",
                        secrets.token_hex(20),
                        now() + 7 * 86400000,
                        t,
                    )
                action(c, u, op, t)
                return one(c, "select invite from domains where id=%s", t)
        else:
            check(op in ("reset", "toggle", "edit", "delete", "restore", "move"))
            t = b.get("id")
            v = valid(one(c, "select * from users where id=%s for update", t))
            valid(
                v["level"] > u["level"]
                and (not u["level"] or v["domain"] == u["domain"])
            )
            check(bool(v["deleted_at"]) == (op == "restore"), "账号状态已改变")
            if op == "edit":
                name = str(b.get("name", v["name"])).strip()
                check(re.fullmatch(r"[\w.@+-]{2,64}", name), "用户名无效")
                run(c, "update users set name=%s where id=%s", name, t)
                set_names(c, t, b)
            elif op == "move":
                valid(not u["level"] and v["level"] == 2)
                dest = b.get("destination")
                valid(
                    one(
                        c,
                        "select id from users where domain=%s and level=1 and not disabled",
                        dest,
                    )
                )
                run(c, "delete from preferences where target=%s", t)
                run(c, "update users set domain=%s where id=%s", dest, t)
            elif op == "delete":
                run(
                    c, "update users set disabled=1,deleted_at=%s where id=%s", now(), t
                )
            elif op == "restore":
                run(c, "update users set disabled=1,deleted_at=null where id=%s", t)
            elif op == "toggle":
                run(c, "update users set disabled=not disabled where id=%s", t)
            else:
                check(10 <= len(b.get("password", "")) <= 160, "密码至少 10 位")
                run(c, "update users set pw=%s where id=%s", password(b["password"]), t)
            if v["level"] == 1 and op in ("delete", "toggle"):
                run(
                    c,
                    "update domains set invite=%s,invite_until=0 where id=%s",
                    secrets.token_hex(20),
                    v["domain"],
                )
            run(c, "delete from logins where user_id=%s", t)
        if op in ("member", "domain"):
            set_names(c, t, b)
        action(c, u, op, t)
        return {"id": t}


@app.get("/api/home")
def home(u=U):
    q, p = scope(u)
    with tx() as c:
        return views.home_data(c, u, q, p)


@app.get("/api/stats")
def stats(u=U):
    reviewer(u)
    q, p = scope(u, "j")
    with tx() as c:
        return rows(
            c,
            """select d.name space,d.id domain, (select count(*) from users where domain=d.id and level=2) members,
          (select count(*) from jobs where domain=d.id) jobs,
          (select count(*) from jobs where domain=d.id and state='failed') failed,
          count(e.seq) calls, coalesce(sum(json_extract(e.payload,'$.input_tokens')+json_extract(e.payload,'$.output_tokens')),0) tokens
          from domains d left join jobs j on j.domain=d.id left join events e on e.job=j.id and json_extract(e.payload,'$.cli_completed')=true
          where """
            + q.replace("j.domain", "d.id")
            + " group by d.id",
            *p,
        )


@app.get("/api/thread/{i}")
def detail(i: str, u=U):
    with tx() as c:
        s = thread(c, u, i)
        posts = rows(
            c,
            "select p.id,p.kind,p.version,p.body,p.created,coalesce(a.display_name,a.name) author,a.level from posts p join users a on a.id=p.author where submission=%s order by p.created",
            i,
        )
        files = rows(
            c,
            "select a.id,a.post,a.name,a.bytes from attachments a join posts p on p.id=a.post where p.submission=%s order by a.alias",
            i,
        )
        for post in posts:
            post["body"] = json.loads(post["body"])
            post["files"] = [f for f in files if f["post"] == post["id"]]
        s["posts"] = posts
        if u["level"] == 2:
            s["jobs"] = rows(
                c,
                "select v.num,j.state,j.error from jobs j join versions v on v.id=j.version_id where v.submission=%s and j.parent_job is null order by v.num desc,j.created desc limit 1",
                i,
            )
        else:
            s["jobs"] = views.jobs(c, i)
            s["notes"] = rows(
                c,
                "select n.id,n.body,n.created,coalesce(a.display_name,a.name) author from internal_notes n join users a on a.id=n.actor where n.submission=%s order by n.created",
                i,
            )
            if u["level"] == 1:
                s["prefs"] = rows(
                    c,
                    "select * from preferences where domain=%s and target in (%s,%s)",
                    s["domain"],
                    i,
                    s["owner"],
                )
        return s


def authorized(c, u, j):
    reviewer(u)
    v = valid(
        one(
            c,
            "select v.submission from jobs j join versions v on v.id=j.version_id where j.id=%s",
            j,
        )
    )
    return thread(c, u, v["submission"])


@app.get("/api/run/{j}")
def inspect(j: str, u=U, after: int = 0):
    with tx() as c:
        authorized(c, u, j)
        raw = one(c, "select result from jobs where id=%s", j)["result"]
        try:
            result = json.loads(raw or "{}")
        except ValueError:
            result = {"formal": raw}
        if not isinstance(result, dict):
            result = {"formal": str(result)}
        return dict(
            report=result.get("formal")
            or result.get("markdown")
            or (dump(result) if result else ""),
            **views.history(c, j, after),
        )


@app.get("/api/bundle/{j}")
def artifacts(j: str, u=U):
    with tx() as c:
        authorized(c, u, j)
        return Response(
            valid(one(c, "select data from artifacts where job=%s", j))["data"],
            media_type="application/zip",
            headers={"Content-Disposition": "attachment; filename=report.zip"},
        )


@app.get("/api/files/{fid}")
def file(fid: str, inline: bool = False, u=U):
    with tx() as c:
        f = valid(
            one(
                c,
                "select a.*,p.submission from attachments a join posts p on p.id=a.post where a.id=%s",
                fid,
            )
        )
        thread(c, u, f["submission"])
        pdf = f["name"].lower().endswith(".pdf")
        return FileResponse(
            path / f["domain"] / f["id"],
            media_type="application/pdf" if pdf else "application/octet-stream",
            filename=f["name"],
            content_disposition_type="inline" if inline and pdf else "attachment",
        )


def clean(node, depth=0):
    check(isinstance(node, dict) and depth < 20)
    k = node.get("type")
    check(
        k
        in (
            "doc",
            "paragraph",
            "text",
            "heading",
            "blockquote",
            "bulletList",
            "orderedList",
            "listItem",
            "hardBreak",
            "codeBlock",
            "horizontalRule",
        )
    )
    out = {"type": k}
    if k == "heading":
        out["attrs"] = {
            "level": min(3, max(1, int(node.get("attrs", {}).get("level", 2))))
        }
    if k == "text":
        check(isinstance(node.get("text"), str) and node["text"])
        out["text"] = node["text"]
        out["marks"] = [
            {"type": m["type"]}
            for m in node.get("marks", [])
            if m.get("type") in ("bold", "italic", "strike", "code", "underline")
        ]
    elif node.get("content"):
        out["content"] = [clean(n, depth + 1) for n in node["content"]]
    return out


@app.post("/api/submit")
async def submit(r: Request, u=U):
    async with r.form(max_files=12, max_fields=10) as form:
        title = form.get("title", "").strip()
        i = form.get("id")
        kind = form.get("kind")
        token = form.get("token", "")
        check(re.fullmatch("[0-9a-f-]{32,36}", token))
        check(kind in ("upload", "questioned", "approved", "rejected", "reply"))
        try:
            body = clean(json.loads(form["body"]))
        except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
            raise HTTPException(400, "无效回复")
        check(body["type"] == "doc" and len(dump(body)) <= 200000, "回复太长或格式无效")
        files = form.getlist("files")
        if kind == "upload":
            valid(u["level"] == 2)
            check(files, "请上传原件")
            check(i or 1 <= len(title) <= 220, "请填写标题")
        elif kind == "reply":
            check(files or '"text": ' in dump(body), "请输入回复")
        else:
            reviewer(u)
        written = []
        try:
            with tx() as c:
                run(c, "select id from users where id=%s for update", u["id"])
                exists = one(
                    c,
                    "select target from dedupe where actor=%s and token=%s",
                    u["id"],
                    token,
                )
                if exists:
                    return {"id": exists["target"]}
                t = now()
                if i:
                    s = thread(c, u, i, True)
                    check(
                        s["state"] not in ("approved", "rejected", "archived"),
                        "此投稿已结束",
                    )
                    check(
                        str(s["latest"]) == form.get("version"),
                        "版本已更新，请重新载入",
                    )
                    v = s["latest"] + int(kind == "upload")
                    d = s["domain"]
                    if kind != "reply":
                        check(
                            not one(
                                c,
                                "select j.id from jobs j join versions v on v.id=j.version_id where v.submission=%s and j.parent_job is null and j.state in ('queued','running')",
                                i,
                            ),
                            "请先等待审查结束或由管理员取消任务",
                        )
                else:
                    check(kind == "upload")
                    i = uid()
                    d = u["domain"]
                    v = 1
                    run(
                        c,
                        "insert into submissions values(%s,%s,%s,%s,'pending',1,%s,%s)",
                        i,
                        d,
                        u["id"],
                        title,
                        t,
                        t,
                    )
                state = (
                    "pending"
                    if kind == "upload"
                    else (
                        ("replied" if u["level"] == 2 else s["state"])
                        if kind == "reply"
                        else kind
                    )
                )
                run(
                    c,
                    "update submissions set updated=%s,state=%s,latest=%s where id=%s",
                    t,
                    state,
                    v,
                    i,
                )
                post = uid()
                run(
                    c,
                    "insert into posts values(%s,%s,%s,%s,%s,%s,%s,%s)",
                    post,
                    d,
                    i,
                    u["id"],
                    v,
                    kind,
                    dump(body),
                    t,
                )
                (path / d).mkdir(exist_ok=True)
                for idx, f in enumerate(files, 1):
                    name = Path(f.filename.replace("\\", "/")).name
                    ext = Path(name).suffix.lower()
                    check(
                        ext
                        in (
                            ".pdf",
                            ".pptx",
                            ".xlsx",
                            ".xls",
                            ".docx",
                            ".csv",
                            ".tsv",
                            ".txt",
                            ".md",
                            ".png",
                            ".jpg",
                            ".jpeg",
                            ".json",
                            ".zip",
                        )
                        and 0 < len(name) <= 255
                        and f.size,
                        "不支持的文件类型、空文件或文件名过长",
                    )
                    fid = uid()
                    target = path / d / fid
                    written.append(target)
                    raw = await f.read()
                    target.write_bytes(raw)
                    run(
                        c,
                        "insert into attachments values(%s,%s,%s,%s,%s,%s,%s)",
                        fid,
                        d,
                        post,
                        name,
                        str(idx).zfill(2) + ext,
                        hashlib.sha256(raw).hexdigest(),
                        len(raw),
                    )
                if kind == "upload":
                    ver = uid()
                    run(
                        c,
                        "insert into versions values(%s,%s,%s,%s,%s)",
                        ver,
                        d,
                        i,
                        v,
                        t,
                    )
                    enqueue(c, d, ver)
                run(c, "insert into dedupe values(%s,%s,%s)", u["id"], token, i)
                action(c, u, kind, i)
                return {"id": i}
        except BaseException:
            for f in written:
                f.unlink(missing_ok=True)
            raise


@app.post("/api/control/{j}/{op}")
def control(j: str, op: str, u=U):
    admin(u)
    with tx() as c:
        s = authorized(c, u, j)
        s = thread(c, u, s["id"], True)
        check(s["state"] not in ("approved", "rejected", "archived"), "已结案")
        a = valid(
            one(
                c,
                "select j.* from jobs j join versions v on v.id=j.version_id where v.submission=%s and v.num=%s and j.parent_job is null order by j.created desc limit 1 for update",
                s["id"],
                s["latest"],
            )
        )
        check(a["id"] == j, "请刷新任务")
        if op == "retry":
            check(a["state"] == "failed", "仅失败任务可重试")
            enqueue(c, s["domain"], a["version_id"])
        else:
            check(a["state"] in ("queued", "running"))
            if op == "cancel":
                run(
                    c,
                    "update jobs set state='failed',error='管理员已取消审查',paused=0,ticket=NULL,updated=%s where id=%s",
                    now(),
                    j,
                )
            else:
                check(op in ("pause", "resume") and a["state"] == "running")
                run(c, "update jobs set paused=%s where id=%s", op == "pause", j)
        event(c, j, "管理员操作 · " + op)
        action(c, u, op, j)


def getprofile(c, u, i):
    admin(u)
    return valid(
        one(
            c,
            "select * from profiles where domain=%s and id=%s and not removed",
            u["domain"],
            i,
        )
    )


def save(c, u, name, kind, cfg, files, old=None):
    check(isinstance(name, str) and 1 <= len(name.strip()) <= 96, "请填写配置名称")
    i = uid()
    d = u["domain"]
    run(
        c,
        "insert into profiles values(%s,%s,%s,%s,%s,%s,0,%s)",
        i,
        d,
        kind,
        name.strip(),
        dump(cfg),
        not files,
        now(),
    )
    for key, (raw, mode) in files.items():
        check(len(key) <= 600)
        run(c, "insert into bundles values(%s,%s,%s,%s)", i, key, raw, mode)
    if old:
        if kind == "skill":
            run(
                c,
                "insert into bundles select %s,path,data,mode from bundles where profile=%s",
                i,
                old["id"],
            )
            run(c, "update profiles set enabled=%s where id=%s", old["enabled"], i)
        run(c, "update profiles set removed=1 where id=%s", old["id"])
        run(
            c,
            f"update preferences set {kind}=%s where domain=%s and {kind}=%s",
            i,
            d,
            old["id"],
        )
        run(
            c,
            f"update domains set {kind}=%s where id=%s and {kind}=%s",
            i,
            d,
            old["id"],
        )
    action(c, u, "save_" + kind, i)
    return i


@app.get("/api/library")
def library(u=U):
    admin(u)
    with tx() as c:
        a = one(c, "select model,skill from domains where id=%s", u["domain"])
        data = rows(
            c,
            "select p.*,(select count(*) from bundles where profile=p.id) files from profiles p where p.domain=%s and not removed order by created desc",
            u["domain"],
        )
        for item in data:
            item["last_call"] = (
                one(
                    c,
                    """select e.created,e.payload->>'$.returned' returned,e.payload->>'$.http' http,e.payload->>'$.error' error from jobs j join events e on j.id=e.job where j.domain=%s and j.profile=%s and (json_extract(e.payload,'$.cli_completed')=true or e.payload->>'$.error' is not null) order by e.seq desc limit 1""",
                    u["domain"],
                    item["id"],
                )
                if item["kind"] == "model"
                else None
            )
            item["config"] = json.loads(item["config"])
            item["has_key"] = bool(item["config"].pop("key", None))
            item["active"] = a[item["kind"]] == item["id"]
        return data


@app.post("/api/library")
def store(b: dict, u=U):
    admin(u)
    kind = b.get("kind")
    check(kind in ("model", "skill"))
    with tx() as c:
        one(c, "select id from domains where id=%s for update", u["domain"])
        old = getprofile(c, u, b["id"]) if b.get("id") else None
        check(not old or old["kind"] == kind)
        prev = json.loads(old["config"]) if old else {}
        x = b.get("config", {})
        if kind == "skill":
            check(0 < len(x.get("prompt", "").strip()) <= 150000, "请填写 Skill 内容")
            cfg = {
                **DEFAULTS,
                **prev,
                "prompt": x["prompt"],
                "format": str(x.get("format", ""))[:2000],
            }
        else:
            cfg = dict(
                limit=16384,
                context=131072,
                timeout=300,
                stream=True,
                auth="bearer",
                token_field="max_tokens",
                strict_model=False,
                aliases=[],
                require_usage=False,
                no_thinking=False,
                include_usage=True,
                protocol="responses",
                url="",
                model="",
                temperature=None,
            )
            cfg.update({k: x[k] for k in cfg if k in x})
            check(
                isinstance(cfg["aliases"], list)
                and len(cfg["aliases"]) <= 40
                and all(
                    isinstance(k, str) and 0 < len(k) <= 150 for k in cfg["aliases"]
                )
            )
            check(
                cfg["auth"] in ("bearer", "api_key")
                and cfg["protocol"] in ("chat", "messages", "responses")
            )
            check(
                all(type(cfg[k]) is int for k in ("limit", "context", "timeout"))
                and 128 <= cfg["limit"] < cfg["context"] <= 10000000
                and 10 <= cfg["timeout"] <= 1800,
                "请检查上下文、输出上限和超时",
            )
            check(
                isinstance(cfg["model"], str) and 0 < len(cfg["model"].strip()) <= 256,
                "请填写模型 ID",
            )
            try:
                endpoint(cfg["protocol"], cfg["url"])
            except GatewayError as exc:
                check(False, str(exc))
            key = x.get("key", "")
            check(
                len(key) < 8192 and all(32 < ord(i) < 127 for i in key), "密钥格式无效"
            )
            same = all(cfg[k] == prev.get(k) for k in ("protocol", "url", "auth"))
            cfg["key"] = secret(key) if key else (prev.get("key", "") if same else "")
            check(
                cfg["key"] or cfg["url"].startswith("http://127.0.0.1:"),
                "新增或更换接口需要填写密钥",
            )
        return save(c, u, b["name"], kind, cfg, {}, old)


@app.post("/api/import")
async def packages(r: Request, u=U):
    admin(u)
    async with r.form(max_files=20) as f:
        try:
            items = parse_uploads(f.getlist("files"))
        except ValueError as e:
            check(False, str(e))
        check(items, "未找到 SKILL.md")
        with tx() as c:
            return [save(c, u, p.name, "skill", p.spec, p.files) for p in items]


@app.get("/api/skill/{i}")
def download(i: str, u=U):
    with tx() as c:
        a = getprofile(c, u, i)
        check(a["kind"] == "skill")
        files = {
            f["path"]: (f["data"], f["mode"])
            for f in rows(c, "select * from bundles where profile=%s", i)
        }
        return Response(
            export_zip([Package("export", a["name"], json.loads(a["config"]), files)]),
            media_type="application/zip",
            headers={"Content-Disposition": "attachment; filename=skill.zip"},
        )


@app.post("/api/library/{i}/{op}")
def choose(i: str, op: str, u=U):
    admin(u)
    with tx() as c:
        one(c, "select id from domains where id=%s for update", u["domain"])
        a = getprofile(c, u, i)
        kind = a["kind"]
        check(kind in ("skill", "model") and op in ("select", "remove"))
        if op == "remove":
            run(c, "update profiles set removed=1 where id=%s", i)
            run(
                c,
                f"delete from preferences where domain=%s and {kind}=%s",
                u["domain"],
                i,
            )
            run(
                c,
                f"update domains set {kind}=null where id=%s and {kind}=%s",
                u["domain"],
                i,
            )
        else:
            run(c, "update profiles set enabled=1 where id=%s", i)
            run(c, f"update domains set {kind}=%s where id=%s", i, u["domain"])
        action(c, u, op, i)


@app.post("/api/work/{i}/{op}")
def workspace(i: str, op: str, b: dict, u=U):
    with tx() as c:
        s = thread(c, u, i, True)
        if op == "read":
            stamp = min(int(b["stamp"]), now())
            run(
                c,
                "insert into read_marks values(%s,%s,%s) on duplicate key update at_ms=greatest(at_ms,%s)",
                u["id"],
                i,
                stamp,
                stamp,
            )
            return
        reviewer(u)
        if op == "note":
            text = str(b.get("body", "")).strip()
            check(0 < len(text) <= 5000)
            run(
                c,
                "insert into internal_notes values(%s,%s,%s,%s,%s)",
                uid(),
                i,
                u["id"],
                text,
                now(),
            )
        elif op in ("owner", "next"):
            admin(u)
            target = s["owner"] if op == "owner" else i
            if op == "owner":
                valid(
                    one(
                        c,
                        "select id from users where id=%s and domain=%s",
                        target,
                        s["domain"],
                    )
                )
            run(
                c,
                "delete from preferences where domain=%s and target=%s",
                s["domain"],
                target,
            )
            if b.get("model"):
                check(config(c, s["domain"], b), "组合未启用")
                run(
                    c,
                    "insert into preferences values(%s,%s,%s,%s,%s)",
                    s["domain"],
                    target,
                    b["model"],
                    b["skill"],
                    op == "next",
                )
        else:
            j = str(b.get("job", ""))
            job = valid(
                one(
                    c,
                    """select j.*,v.num from jobs j join versions v on v.id=j.version_id where v.submission=%s and j.id=%s and j.parent_job is null""",
                    i,
                    j,
                )
            )
            if op == "annotate":
                f = valid(
                    one(
                        c,
                        """select a.id from attachments a join posts p on p.id=a.post where p.submission=%s and p.version=%s and p.kind='upload' and a.id=%s""",
                        i,
                        job["num"],
                        b["file"],
                    )
                )
                x, y, w, h = b["rect"]
                check(
                    all(type(v) in (float, int) and 0 <= v <= 1 for v in (x, y, w, h))
                    and w * h > 0
                    and x + w <= 1
                    and y + h <= 1
                    and 0 < int(b["page"]) < 100000
                )
                check(0 < len(b["body"].strip()) < 2000)
                run(
                    c,
                    "insert into annotations values(%s,%s,%s,%s,%s,%s,%s,%s)",
                    uid(),
                    j,
                    u["id"],
                    f["id"],
                    b["page"],
                    dump(b["rect"]),
                    b["body"],
                    now(),
                )
            elif op == "unmark":
                run(
                    c,
                    "delete from annotations where id=%s and job=%s and actor=%s",
                    b["id"],
                    j,
                    u["id"],
                )
            elif op in ("ask", "rerun"):
                admin(u)
                token = b.get("token", "")
                check(re.fullmatch("[0-9a-f-]{32,36}", token))
                if one(
                    c,
                    "select target from dedupe where actor=%s and token=%s",
                    u["id"],
                    token,
                ):
                    return
                check(
                    not one(
                        c,
                        "select id from jobs where version_id=%s and state in ('running','queued')",
                        job["version_id"],
                    ),
                    "该版本仍有任务运行",
                )
                selection = (
                    b
                    if b.get("model")
                    else {"model": job["profile"], "skill": job["skill"]}
                )
                follow = None
                if op == "ask":
                    question = str(b.get("question", "")).strip()
                    check(
                        job["state"] == "done"
                        and 0 < len(question) <= 4000
                        and "formal" in json.loads(job["result"] or "{}"),
                        "此报告不支持追问或问题过长",
                    )
                    follow = (j, question, u["id"])
                else:
                    check(
                        s["latest"] == job["num"]
                        and s["state"] not in ("approved", "rejected", "archived")
                    )
                child = enqueue(c, s["domain"], job["version_id"], selection, follow)
                run(c, "insert into dedupe values(%s,%s,%s)", u["id"], token, child)
            else:
                check(False)
        action(c, u, op, i)


@app.get("/api/metrics")
def metrics(start: int = 0, end: int = 9999999999999, u=U):
    reviewer(u)
    q, p = scope(u)
    with tx() as c:
        jobs = rows(
            c,
            """select j.domain,s.owner,j.profile,j.config->>'$.model_name' model,j.id,j.state,j.parent_job,
        count(e.seq) calls,sum(e.seq is not null and (json_extract(e.payload,'$.input_tokens') is null or json_extract(e.payload,'$.output_tokens') is null)) missing,
        sum(e.payload->>'$.input_tokens') tin,sum(e.payload->>'$.output_tokens') tout,sum(e.payload->>'$.cache_read_input_tokens') cached,r.coverage
        from jobs j join versions v on j.version_id=v.id join submissions s on s.id=v.submission
        left join review_results r on r.job=j.id left join events e on e.job=j.id and json_extract(e.payload,'$.cli_completed')=true
        where """
            + q
            + " and j.created>=%s and j.created<%s group by j.id,s.owner,r.coverage",
            *p,
            start,
            end,
        )
        versions = rows(
            c,
            "select s.domain,s.owner,v.num from versions v join submissions s on v.submission=s.id where "
            + q
            + " and v.created>=%s and v.created<%s",
            *p,
            start,
            end,
        )
        return dict(jobs=jobs, versions=versions, at=now())


dist = Path("v3/frontend/dist")
app.mount("/pdfjs", StaticFiles(directory="web/vendor/pdfjs"))
app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False))


@app.get("/health")
def health():
    with tx() as c:
        valid(
            one(c, "select id from heartbeats where updated>%s", now() - 30000),
            "worker offline",
            503,
        )
        return {"version": "3.1"}


@app.get("/{url:path}")
def spa(url: str):
    valid(not url.startswith("api/"), "不存在", 404)
    return FileResponse(dist / "index.html")
