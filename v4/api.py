from resources import *
import review_api, deliveries, plaza, identity, spaces, accounts, idproxy
from fastapi import FastAPI, Request, Response, UploadFile, File, Depends
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import asyncio, collections, logging, sys
from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app):
    init()
    sys.stdout = open(os.devnull, "w")
    from runner import runqueue

    threading.Thread(target=runqueue, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def secure(req, call):
    if req.method != "GET" and req.headers.get("sec-fetch-site") in (
        "cross-site",
        "same-site",
    ):
        return Response(status_code=403)
    if int(req.headers.get("content-length") or "0") > 40000000:
        return Response(status_code=413)
    res = await call(req)
    if req.url.path.startswith("/identity/"):
        return res
    res.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Cache-Control": (
                "private,no-cache,must-revalidate"
                if res.headers.get("x-fac-pdf")
                else "private,no-store"
            ),
            "Content-Security-Policy": "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; frame-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
        }
    )
    return res


@app.exception_handler(ValueError)
def invalid(req, exc):
    return JSONResponse({"detail": "参数格式错误"}, 422)


def me(req: Request):
    with tx() as c:
        u = user(c, req.cookies.get("fac4"))
        if req.url.path.startswith("/api/rooms/") and not req.headers.get(
            "x-workspace"
        ):
            return u
        return spaces.select(c, u, req.headers.get("x-workspace", "organization"))


U = Depends(me)
app.include_router(review_api.router(U))
app.include_router(plaza.router(U))
app.include_router(identity.router(U))
app.include_router(accounts.router(U))
app.include_router(spaces.router(U))
idproxy.configure(app)


@app.get("/api/health")
def health():
    with tx() as c:
        run(c, "select 1")
    return {"version": "4.3"}


failed = collections.defaultdict(list)


@app.get("/api/session")
def session(req: Request):
    try:
        me(req)
        return True
    except HTTPException:
        return False


@app.post("/api/login")
def login(req: Request, x: dict, res: Response):
    name = str(x.get("name", "")).strip()[:64]
    failed[name] = [t for t in failed[name] if t > now() - 300000]
    check(len(failed[name]) < 12, "登录尝试过多，请稍后再试", 429)
    with tx() as c:
        a = one(c, "select * from members where name=%s and active=1", name)
        try:
            if not a or not ph.verify(a["pw"], x["password"]):
                raise ValueError()
        except Exception:
            failed[name].append(now())
            raise HTTPException(401, "账号或密码错误")
        if accounts.enabled(c, a["id"]):
            if not x.get("code"):
                return {"factor": True}
            try:
                accounts.factor(c, a["id"], x["code"])
            except HTTPException:
                failed[name].append(now())
                raise
        identity.issue(c, a["id"], res, req.headers.get("user-agent", ""))
        return {"ok": True}


@app.post("/api/logout-others")
def logout_others(req: Request, u=U):
    with tx() as c:
        run(
            c,
            "delete from logins where owner=%s and token<>%s",
            u["id"],
            sha(req.cookies["fac4"]),
        )
    return {"ok": True}


@app.post("/api/logout")
def logout(req: Request, res: Response):
    with tx() as c:
        run(c, "delete from logins where token=%s", sha(req.cookies.get("fac4", "")))
    res.delete_cookie("fac4")


@app.post("/api/invite")
def invite(u=U):
    check(u["lvl"] < 2)
    t = secrets.token_urlsafe(24)
    with tx() as c:
        check(u["lvl"] == 0 or spaces.role(c, u["id"], u["id"]) == 1)
        run(
            c,
            "insert into invites values(%s,%s,%s,%s)",
            sha(t),
            u["id"],
            u["lvl"] + 1,
            now() + 86400000,
        )
    return {"token": t}


@app.post("/api/register")
def register(x: dict):
    with tx() as c:
        a = check(
            one(
                c,
                "select * from invites where token=%s and expiry>%s for update",
                sha(x["token"]),
                now(),
            ),
            "邀请无效或过期",
        )
        issuer = check(
            one(c, "select id,lvl from members where id=%s and active=1", a["issuer"])
        )
        check(issuer["lvl"] == 0 or spaces.role(c, issuer["id"], issuer["id"]) == 1)
        require(
            re.fullmatch(r"[A-Za-z0-9._-]{3,48}", x["name"])
            and len(x["password"]) >= 12
            and 0 < len(x["display"]) <= 60,
            "账号 3–48 位英文或数字，需填写姓名，密码不少于 12 位",
        )
        require(
            not one(c, "select id from members where name=%s", x["name"]), "账号已使用"
        )
        run(
            c,
            "insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,%s,%s,%s,%s,'{}',%s)",
            uid(),
            x["name"],
            x["display"],
            ph.hash(x["password"]),
            a["lvl"],
            a["issuer"],
            now(),
        )
        governance.membership(c)
        run(c, "delete from invites where token=%s", sha(x["token"]))
    return {"ok": True}


@app.post("/api/settings")
def settings(x: dict, u=U):
    with tx() as c:
        spaces.bind(c, u)
        if x.get("password"):
            accounts.throttle("password" + u["id"])
            accounts.factor(c, u["id"], x.get("code"))
            a = one(c, "select pw from members where id=%s", u["id"])
            try:
                ph.verify(a["pw"], x.get("old", ""))
            except Exception:
                raise HTTPException(403, "原密码错误")
            require(len(x["password"]) >= 12, "密码不少于 12 位")
            run(
                c,
                "update members set pw=%s where id=%s",
                ph.hash(x["password"]),
                u["id"],
            )
            run(c, "delete from logins where owner=%s", u["id"])
        else:
            require(0 < len(x["display"].strip()) < 70)
            prefs = json.loads(
                one(c, "select prefs from members where id=%s", u["id"])["prefs"]
            )
            if x.get("team"):
                governance.resolve(c, u["id"], x["team"], "team")
            if x.get("model"):
                model(c, u["id"], x["model"])
            if u.get("personal"):
                for i in (x.get("team"), x.get("model")):
                    if i:
                        governance.owned_tree(c, u["id"], i)
            defaults = spaces.defaults(c, u, prefs)
            defaults.update(
                team=x.get("team", ""),
                model=x.get("model", ""),
                cache=x.get("cache", "session"),
            )
            run(
                c,
                "update members set prefs=%s,display=%s where id=%s",
                dump(prefs),
                x["display"],
                u["id"],
            )


@app.post("/api/member/{i}")
def toggle(i: str, u=U):
    with tx() as c:
        check(
            i != u["id"] and u["lvl"] == 0 and i in scope(c, u),
            "仅超级管理员可停用整个账号，请使用课题组移出功能",
        )
        check(
            not one(
                c,
                "select 1 from group_members a where a.person=%s and a.role_id=1 and a.active and not exists(select 1 from group_members b join members m on m.id=b.person where b.gid=a.gid and b.active and m.active and b.role_id=1 and b.person<>a.person)",
                i,
            ),
            "请先为课题组指定其他管理员",
            409,
        )
        run(c, "update members set active=1-active where id=%s", i)
        run(c, "delete from logins where owner=%s", i)


@app.get("/api/desk")
def desk(u=U):
    with tx() as c:
        spaces.bind(c, u)
        ids = [u["id"]] if u.get("personal") else scope(c, u)
        members = rows(
            c,
            "select id,name,display,lvl,parent,active from members where id in %s order by lvl,ts",
            ids,
        )
        rooms = visible_rooms(c, u)
        for roomrow in rooms:
            roomrow["filenames"] = [f["name"] for f in json.loads(roomrow.pop("files"))]
        items = rows(
            c,
            'select id,name,kind,rev,updated,data,cred!="" as saved from assets where owner=%s and not removed order by updated desc',
            u["id"],
        )
        for x in items:
            x["data"] = json.loads(x["data"])
            for k in ["script", "archive", "refs", "_pin"]:
                x["data"].pop(k, None)
        stats = []
        if rooms:
            stats = rows(
                c,
                "select owner,count(*) n,sum(state='ok') ok,sum(tokens) tokens,sum(tokens is null) missing from calls where room in %s group by owner",
                [r["id"] for r in rooms],
            )
        shares = (
            []
            if u.get("personal")
            else rows(
                c,
                "select s.*,m.display sender,a.name,a.kind from shares s join members m on m.id=s.owner join assets a on s.asset=a.id where s.owner=%s or s.target=%s order by s.ts desc",
                u["id"],
                u["id"],
            )
        )
        u["prefs"] = (
            json.loads(u["prefs"]) if isinstance(u["prefs"], str) else u["prefs"]
        )
        for m in members:
            m["domain"] = governance.group(c, m["id"])
        if u.get("personal"):
            items = governance.personal_catalog(items)
            u["prefs"] = u["prefs"].get("personal", {})
            members = [m for m in members if m["id"] == u["id"]]
            extra = dict(grants=[], domains=[], domain=None)
            shares = []
        else:
            extra = governance.catalog(c, u, items)
            u["prefs"] = spaces.defaults(c, u, u["prefs"])
            u["prefs"].pop("personal", None)
            u["prefs"].pop("group_defaults", None)
        return dict(
            me=u,
            workspaces=spaces.choices(c, u),
            members=members,
            rooms=rooms,
            items=items,
            stats=stats,
            shares=shares,
            **extra,
        )


@app.post("/api/assets")
def save(x: dict, u=U):
    kind = x["kind"]
    i = x.get("id")
    name = str(x["name"]).strip()
    o = u["id"]
    require(0 < len(name) <= 110, "请填写名称")
    with tx() as c:
        spaces.bind(c, u)
        old = asset(c, o, i, kind) if i else None
        check(not old or not old["data"].get("grant"))
        d = clean(c, o, kind, x, old and old["data"])
        if (
            old
            and old["data"].get("_pin")
            and old["data"]["url"] == d.get("url")
            and old["data"]["protocol"] == d.get("protocol")
        ):
            d["_pin"] = old["data"]["_pin"]
        key = x.get("key", "").strip() if kind == "model" else ""
        if old:
            run(
                c,
                "update assets set data=%s,name=%s,cred=%s,updated=%s,rev=rev+1 where id=%s",
                dump(d),
                name,
                cipher.encrypt(key.encode()).decode() if key else old["cred"],
                now(),
                i,
            )
            governance.index_asset(c, i)
            trace("asset.update", id=i, kind=kind)
        else:
            i = create(c, o, kind, name, d, key)
        return {"id": i}


@app.delete("/api/assets/{i}")
def delete(i: str, u=U):
    with tx() as c:
        a = asset(c, u["id"], i)
        q = "select a.name from assets a join (select team_id parent_id,expert_id child_id from team_experts union all select expert_id,skill_id from expert_skills) z on z.parent_id=a.id where z.child_id=%s and not a.removed limit 1"
        z = one(c, q, i)
        if z:
            require(False, "仍由「" + z["name"] + "」使用")
        require(
            not one(
                c,
                "select 1 from published_items p join asset_versions v on v.id=p.version_id join resource_grants g on g.id=p.grant_id where v.asset_id=%s and g.revoked is null",
                i,
            ),
            "请先撤销相关分享",
        )
        run(c, "update model_grants set revoked=%s where connection_id=%s", now(), i)
        if a["kind"] == "model":
            for t in rows(
                c,
                "select snap,status from rooms where owner=%s and status in ('running','answering','paused')",
                u["id"],
            ):
                require(i not in t["snap"], "会话正在使用该连接")
        run(c, "update shares set state='revoked' where asset=%s", i)
        run(c, "update assets set removed=1,cred='',data='{}' where id=%s", i)
        trace("asset.delete", id=i, kind=a["kind"])
        return {"deleted": i}


@app.post("/api/test/{i}")
def test(i: str, u=U):
    from runner import invoke, Fault

    try:
        invoke(u["id"], i, [{"role": "user", "content": "Only reply OK"}], workspace=u)
    except Fault as e:
        raise HTTPException(422, str(e))
    with tx() as c:
        return one(
            c,
            "select actual,tokens,elapsed from calls where owner=%s and room='' order by ts desc limit 1",
            u["id"],
        )


@app.post("/api/import")
def upload(file: UploadFile, u=U):
    raw = file.file.read(5200000)
    require(len(raw) <= 5000000)
    with tx() as c:
        try:
            items = list(unpack(raw))
            if not spaces.original(c, u["id"]):
                require(
                    not any(v.get("script") for k, v in items),
                    "公开注册账号暂不支持脚本执行",
                )
            return [create(c, u["id"], "skill", k, v) for k, v in items]
        except ValueError as exc:
            raise HTTPException(
                422, "Skill 清单无效" if len(str(exc)) > 120 else str(exc)
            ) from None
        except (zipfile.BadZipFile, UnicodeError, RuntimeError):
            raise HTTPException(422, "无法读取 ZIP 或 SKILL.md")


@app.get("/api/zip/{i}")
def archive(i: str, u=U, format: str = "original"):
    with tx() as c:
        d = asset(c, u["id"], i, "skill")["data"]
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(d.get("entry", "SKILL.md"), d["prompt"])
        require(format in ("original", "4.2", "4.3"))
        files = dict(d.get("archive", {}))
        if format != "original":
            manifest = files.pop("factuality.json", None) or files.get(
                "facutality.json"
            )
            files.pop("facutality.json", None)
            if manifest:
                files["facutality.json" if format == "4.2" else "factuality.json"] = (
                    manifest
                )
        for n, t in files.items():
            z.writestr(n, base64.b64decode(t))
    return Response(
        b.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=skill.zip"},
    )


@app.get("/api/metrics")
def metrics(days: int = 7, person: str = "", domain: str = "", u=U):
    with tx() as c:
        return governance.analytics(c, u, days, person, domain)


@app.post("/api/grants")
def publish(x: dict, u=U):
    with tx() as c:
        return governance.publish(c, u, x)


@app.delete("/api/grants/{i}")
def revoke(i: str, u=U):
    with tx() as c:
        return governance.revoke(c, u["id"], i)


@app.post("/api/domain/{i}")
def rename_domain(i: str, x: dict, u=U):
    name = str(x.get("name", "")).strip()
    require(0 < len(name) <= 100)
    with tx() as c:
        spaces.manage(c, u, i)
        run(c, "update domains set name=%s where id=%s", name, i)
    return {"ok": True}


@app.post("/api/share/{i}")
def receive(i: str, x: dict, u=U):
    with tx() as c:
        a = check(one(c, "select * from shares where id=%s for update", i))
        op = x["op"]
        if op == "revoked":
            check(a["owner"] == u["id"])
        else:
            check(
                a["target"] == u["id"]
                and a["state"] == "offered"
                and a["expiry"] > now()
                and op in ["accepted", "ignored"]
            )
            if op == "accepted":
                deps = {}

                def copy(k):
                    if k in deps:
                        return deps[k]
                    t = asset(c, a["owner"], k)
                    d = t["data"]
                    if t["kind"] == "model":
                        check(not d.get("grant"))
                        g = i
                        if k != a["asset"]:
                            g = uid()
                            run(
                                c,
                                "insert into shares values(%s,%s,%s,%s,'accepted',%s,%s,%s)",
                                g,
                                a["owner"],
                                a["target"],
                                k,
                                a["cap"],
                                a["expiry"],
                                now(),
                            )
                        d = dict(
                            grant=g, protocol=d["protocol"], model=d["model"], group=i
                        )
                    elif t["kind"] == "team":
                        d.update(
                            host=copy(d["host"]),
                            experts=[copy(j) for j in d["experts"]],
                        )
                    elif t["kind"] == "expert":
                        d.update(
                            model=copy(d["model"]),
                            skills=[copy(j) for j in d["skills"]],
                        )
                    deps[k] = create(c, u["id"], t["kind"], t["name"], d)
                    return deps[k]

                copy(a["asset"])
        run(c, "update shares set state=%s where id=%s", op, i)
        if op == "revoked":
            for b in rows(
                c,
                "select data from assets where kind='model' and owner=%s",
                a["target"],
            ):
                info = json.loads(b["data"])
                if info.get("group") == i:
                    run(
                        c,
                        "update shares set state='revoked' where id=%s",
                        info["grant"],
                    )


from fastapi import Form


@app.post("/api/rooms")
def start_room(
    team: str = Form(...),
    goal: str = Form(...),
    cmd: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    connection: str = Form(""),
    skills: str = Form("[]"),
    u=U,
):
    require(
        0 < len(goal.strip()) <= 12000
        and len(files) <= 8
        and re.fullmatch("[a-z0-9-]{20,36}", cmd)
    )
    r = uid()
    fs = []
    with tx() as c:
        spaces.bind(c, u)
        prev = one(c, "select room from jobs where id=%s", cmd)
        if prev:
            return dict(id=room(c, u, prev["room"])["id"])
        if u.get("personal"):
            defaults = (
                json.loads(u["prefs"]) if isinstance(u["prefs"], str) else u["prefs"]
            )
            connection = connection or defaults.get("personal", {}).get("model")
            require(connection, "请先选择个人模型")
        t = snapshot(c, u["id"], team, connection, json.loads(skills))
        if u.get("personal"):
            for p in [t["host"]] + t["experts"]:
                governance.private_profile(c, u["id"], p)
    try:
        fs = governance.attach(r, files, cmd)
        if any(f.get("image") for f in fs):
            require(
                all(p["vision"] for p in [t["host"]] + t["experts"]),
                "当前模型不能读图，请切换视觉模型",
            )
        with tx() as c:
            run(
                c,
                "insert into rooms(id,owner,title,goal,snap,files,status,updated) values(%s,%s,%s,%s,%s,%s,'running',%s)",
                r,
                u["id"],
                fs[0]["name"] if fs else goal[:60],
                goal,
                dump(t),
                dump(fs),
                now(),
            )
            run(
                c,
                "insert into jobs values(%s,%s,'start','{}','queued',%s)",
                cmd,
                r,
                now(),
            )
            run(
                c,
                "insert into room_domains values(%s,%s)",
                r,
                PERSONAL
                if u.get("personal")
                else u.get("space", governance.group(c, u["id"])),
            )
            if connection:
                run(c, "insert into room_model_selection values(%s,%s)", r, connection)
            for p in [t["host"]] + t["experts"]:
                governance.log_profile(c, cmd, p)
            governance.bind_files(c, r, cmd, fs)
            emit(
                c,
                r,
                "goal",
                u["display"],
                goal,
                cmd=cmd,
                pages=sum(f["pages"] for f in fs),
                hash=fs[0]["hash"] if fs else "",
            )
    except Exception:
        for p in Path("/store").glob(r + "-*"):
            p.unlink()
        raise
    return dict(id=r)


@app.get("/api/rooms/{r}")
def detail(r: str, u=U):
    with tx() as c:
        a = room(c, u, r)
        a["personal"] = is_personal(c, r)
        a["files"] = json.loads(a["files"])
        t = json.loads(a.pop("snap"))
        a["team"] = t["name"]
        a["actors"] = [
            dict(id=p["id"], name=p["name"], skills=[s["name"] for s in p["skills"]])
            for p in [t["host"]] + t["experts"]
        ]
        a["cards"] = deliveries.summaries(c, r)
        a["batches"] = rows(
            c,
            "select agent id,name,actor from review_deliveries where room=%s order by ts",
            r,
        )
        a["connection"] = (
            one(c, "select connection_id from room_model_selection where room=%s", r)
            or {}
        ).get("connection_id", t["host"]["model"])
        a["events"] = rows(c, "select * from timeline where room=%s order by seq", r)
        for e in a["events"]:
            e["meta"] = json.loads(e["meta"])
        a["calls"] = rows(
            c,
            "select id,actor,step,model,actual,state,tokens,elapsed,receipt,details,ts from calls where room=%s order by ts",
            r,
        )
        for b in a["calls"]:
            b["details"] = json.loads(b["details"])
        a["reports"] = rows(
            c, "select * from outputs where room=%s order by version desc", r
        )
        return a


@app.post("/api/rooms/{r}/feed")
async def feed(r: str, x: dict, req: Request, u=U):
    with tx() as c:
        room(c, u, r)

    async def stream():
        def evt(typ, **d):
            return "data: " + dump(dict(type=typ, **d)) + "\n\n"

        ids = dict(threadId=x.get("threadId", r), runId=x.get("runId", uid()))
        yield evt("RUN_STARTED", **ids)
        last = 0
        for i in range(230):
            with tx() as c:
                user(c, req.cookies.get("fac4"))
                a = room(c, u, r)
                seq = one(c, "select max(seq) n from timeline where room=%s", r)["n"]
                rev = one(c, "select sum(rev) n from deliveries where room=%s", r)["n"]
            current = (seq, int(rev or 0))
            if current != last:
                last = current
                yield evt(
                    "STATE_SNAPSHOT",
                    snapshot=dict(
                        room=r, seq=seq, revision=current[1], status=a["status"]
                    ),
                )
            elif i % 20 == 0:
                yield ": keepalive\n\n"
            if a["status"] not in ["running", "paused", "answering"]:
                break
            await asyncio.sleep(0.55)
        yield evt("RUN_FINISHED", **ids)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@app.get("/api/rooms/{r}/files/{f}")
def file(r: str, f: str, req: Request, u=U):
    with tx() as c:
        a = room(c, u, r)
        private = is_personal(c, r)
    b = check(next((x for x in json.loads(a["files"]) if x["id"] == f), None))
    ext = Path(b["name"]).suffix.lower()
    headers = {}
    prefs = json.loads(u["prefs"])
    if private:
        prefs = prefs.get("personal", {})
    if ext == ".pdf" and prefs.get("cache") == "private":
        headers = {
            "x-fac-pdf": "1",
            "ETag": '"' + sha(u["id"] + r + f + b["hash"]) + '"',
            "Vary": "Cookie",
        }
        if req.headers.get("if-none-match") == headers["ETag"]:
            return Response(status_code=304, headers=headers)
    return FileResponse(
        "/store/" + r + "-" + f + ext,
        filename=b["name"],
        headers=headers,
        content_disposition_type="inline" if ext == ".pdf" else "attachment",
    )


@app.post("/api/rooms/{r}/message")
def message(
    r: str, payload: str = Form(...), files: list[UploadFile] = File(default=[]), u=U
):
    x = json.loads(payload)
    require(
        x.get("op") in ["say", "check", "supplement"]
        and re.fullmatch("[a-z0-9-]{20,36}", x["cmd"])
    )
    with tx() as c:
        room(c, u, r, True)
        if one(c, "select id from jobs where id=%s and room=%s", x["cmd"], r):
            return {"ok": True}
    fs = governance.attach(r, files, x["cmd"])
    try:
        res = command(r, x, u, fs)
        if res.get("duplicate"):
            governance.discard(r, fs)
        return res
    except Exception:
        governance.discard(r, fs)
        raise


@app.post("/api/rooms/{r}")
def command_api(r: str, x: dict, u=U):
    return command(r, x, u)


def command(r: str, x: dict, u, files=None):
    with tx() as c:
        a = room(c, u, r, True)
        op = x["op"]
        s = a["status"]
        i = x["cmd"]
        require(re.fullmatch("[a-z0-9-]{20,36}", i))
        if one(c, "select id from jobs where id=%s", i):
            return {"ok": True, "duplicate": True}
        if op in ["note", "rename", "delete", "pause", "resume", "stop", "retry"]:
            run(
                c,
                "insert into jobs values(%s,%s,'control','{}','done',%s)",
                i,
                r,
                now(),
            )
        if op == "note":
            f = check(
                next((f for f in json.loads(a["files"]) if f["id"] == x["file"]), None)
            )
            require(
                0 < len(x["text"]) <= 2400
                and 1 <= x["page"] <= f["pages"]
                and len(x.get("quote", "")) <= 8000
            )
            require(
                1 <= len(x["rects"]) <= 150
                and all(
                    len(rect) == 4
                    and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in rect)
                    for rect in x["rects"]
                )
            )
            emit(
                c,
                r,
                "note",
                u["display"],
                x["text"],
                page=x["page"],
                file=x["file"],
                rects=x["rects"],
                quote=x.get("quote", ""),
            )
        elif op == "rename":
            require(0 < len(x["text"].strip()) < 180)
            run(c, "update rooms set title=%s where id=%s", x["text"], r)
        elif op == "delete":
            require(s not in ["running", "answering", "paused"], "请先停止任务")
            run(c, "update rooms set removed=1 where id=%s", r)
        elif op in ["pause", "resume", "stop"]:
            require(
                s
                in {
                    "pause": ["running"],
                    "resume": ["paused"],
                    "stop": ["running", "paused", "answering"],
                }[op],
                "当前状态不允许此操作",
            )
            status = {"pause": "paused", "resume": "running", "stop": "stopped"}[op]
            run(c, "update rooms set status=%s where id=%s", status, r)
            if op == "stop":
                run(
                    c,
                    "update jobs set state='cancelled' where room=%s and state in ('queued','working')",
                    r,
                )
            emit(
                c,
                r,
                "control",
                u["display"],
                dict(
                    pause="暂停，已发出的请求等待返回",
                    resume="已继续",
                    stop="已停止，不再分发新任务",
                )[op],
                status=status,
            )
        elif op == "retry":
            require(s == "failed", "只允许恢复失败的任务")
            check(
                not one(c, "select id from calls where room=%s and state!='ok'", r),
                "有未确认的调用，禁止自动重复扣费",
                409,
            )
            run(c, "update jobs set state='queued' where room=%s and kind='start'", r)
            run(c, "update rooms set status='running' where id=%s", r)
            emit(
                c,
                r,
                "control",
                u["display"],
                "从已完成步骤恢复，复用已确认的模型回执",
                status="running",
            )
        else:
            msg = x.get("text", "").strip()
            require(op in ["say", "check", "supplement"] and 0 < len(msg) <= 6000)
            require(s in ["running", "paused", "complete"], "请等待当前回复")
            if op == "supplement":
                require(s == "complete")
            kind = (
                ("supplement" if op == "supplement" else "follow")
                if s == "complete"
                else "insert"
            )
            x = governance.prepare(c, a, x, files or [], kind)
            if kind != "insert":
                require(1 <= int(x.get("version") or a["version"]) <= a["version"])
                run(c, "update rooms set status='answering' where id=%s", r)
            run(
                c,
                "insert into jobs values(%s,%s,%s,%s,'queued',%s)",
                i,
                r,
                kind,
                dump(x),
                now(),
            )
            emit(
                c,
                r,
                "question",
                u["display"],
                "@" + x["actor"] + " " + msg,
                cmd=i,
                phase=kind,
                model=x["model"],
                skills=x["skills"],
                attachments=x["attachments"],
            )
        return {"ok": True}


app.mount("/", StaticFiles(directory="ui/dist", html=True))
