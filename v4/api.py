from resources import *
import review_api, deliveries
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
    if req.method != "GET" and req.headers.get("sec-fetch-site") == "cross-site":
        return Response(status_code=403)
    if int(req.headers.get("content-length") or "0") > 40000000:
        return Response(status_code=413)
    res = await call(req)
    res.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Cache-Control": "private,no-store",
            "Content-Security-Policy": "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; frame-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
        }
    )
    return res


@app.exception_handler(ValueError)
def invalid(req, exc):
    return JSONResponse({"detail": "参数格式错误"}, 422)


def me(req: Request):
    with tx() as c:
        return user(c, req.cookies.get("fac4"))


U = Depends(me)
app.include_router(review_api.router(U))


@app.get("/api/health")
def health():
    with tx() as c:
        run(c, "select 1")
    return {"version": "4.1"}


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
        t = secrets.token_urlsafe(32)
        run(c, "insert into logins values(%s,%s,%s)", sha(t), a["id"], now() + 86400000)
        res.set_cookie(
            "fac4", t, secure=True, httponly=True, samesite="lax", max_age=86400
        )
        trace("login", owner=a["id"])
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
        run(c, "delete from invites where token=%s", sha(x["token"]))
    return {"ok": True}


@app.post("/api/settings")
def settings(x: dict, u=U):
    with tx() as c:
        if x.get("password"):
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
            run(
                c,
                "update members set prefs=%s,display=%s where id=%s",
                dump(dict(team=x.get("team", ""))),
                x["display"],
                u["id"],
            )


@app.post("/api/member/{i}")
def toggle(i: str, u=U):
    with tx() as c:
        check(i != u["id"] and i in scope(c, u))
        run(c, "update members set active=1-active where id=%s", i)
        run(c, "delete from logins where owner=%s", i)


@app.get("/api/desk")
def desk(u=U):
    with tx() as c:
        ids = scope(c, u)
        members = rows(
            c,
            "select id,name,display,lvl,parent,active from members where id in %s order by lvl,ts",
            ids,
        )
        rooms = rows(
            c,
            "select id,owner,title,status,version,updated from rooms where owner in %s and not removed order by updated desc",
            ids,
        )
        items = rows(
            c,
            'select id,name,kind,rev,updated,data,cred!="" as saved from assets where owner=%s and not removed order by updated desc',
            u["id"],
        )
        for x in items:
            x["data"] = json.loads(x["data"])
            for k in ["script", "archive", "refs", "_pin"]:
                x["data"].pop(k, None)
        stats = rows(
            c,
            "select owner,count(*) n,sum(state='ok') ok,sum(tokens) tokens,sum(tokens is null) missing from calls where owner in %s and room!='' group by owner",
            ids,
        )
        shares = rows(
            c,
            "select s.*,m.display sender,a.name,a.kind from shares s join members m on m.id=s.owner join assets a on s.asset=a.id where s.owner=%s or s.target=%s order by s.ts desc",
            u["id"],
            u["id"],
        )
        u["prefs"] = json.loads(u["prefs"])
        return dict(
            me=u, members=members, rooms=rooms, items=items, stats=stats, shares=shares
        )


@app.post("/api/assets")
def save(x: dict, u=U):
    kind = x["kind"]
    i = x.get("id")
    name = str(x["name"]).strip()
    o = u["id"]
    require(0 < len(name) <= 110, "请填写名称")
    with tx() as c:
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
            trace("asset.update", id=i, kind=kind)
        else:
            i = create(c, o, kind, name, d, key)
        return {"id": i}


@app.delete("/api/assets/{i}")
def delete(i: str, u=U):
    with tx() as c:
        a = asset(c, u["id"], i)
        for z in rows(
            c,
            "select name,data from assets where owner=%s and id!=%s and not removed",
            u["id"],
            i,
        ):
            require(i not in z["data"], "仍由「" + z["name"] + "」使用，请先解除引用")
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
        invoke(u["id"], i, [{"role": "user", "content": "Only reply OK"}])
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
            return [create(c, u["id"], "skill", k, v) for k, v in unpack(raw)]
        except (zipfile.BadZipFile, UnicodeError, RuntimeError):
            raise HTTPException(422, "无法读取 ZIP 或 SKILL.md")


@app.get("/api/zip/{i}")
def archive(i: str, u=U):
    with tx() as c:
        d = asset(c, u["id"], i, "skill")["data"]
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(d.get("entry", "SKILL.md"), d["prompt"])
        for n, t in d.get("archive", {}).items():
            z.writestr(n, base64.b64decode(t))
    return Response(
        b.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=skill.zip"},
    )


@app.post("/api/share")
def share(x: dict, u=U):
    with tx() as c:
        o = u["id"]
        a = asset(c, o, x["id"])
        check(
            x["target"] in scope(c, u)
            and x["target"] != o
            and not a["data"].get("grant")
        )
        cap = int(x.get("cap", 200000))
        require(cap > 0)
        run(
            c,
            "insert into shares values(%s,%s,%s,%s,'offered',%s,%s,%s)",
            uid(),
            o,
            x["target"],
            a["id"],
            cap,
            now() + 604800000,
            now(),
        )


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
        prev = one(c, "select room from jobs where id=%s", cmd)
        if prev:
            return dict(id=room(c, u, prev["room"])["id"])
        t = snapshot(c, u["id"], team)
    try:
        for f in files:
            name = Path(f.filename).name[:180]
            i = uid()
            raw = f.file.read(30000001)
            require(len(raw) <= 30000000, "单文件限 30 MB")
            p = Path("/store", r + "-" + i + Path(name).suffix.lower())
            require(
                p.suffix in [".pdf", ".md", ".csv", ".txt", ".docx", ".pptx", ".xlsx"],
                "格式不支持",
            )
            p.write_bytes(raw)
            try:
                text, n = extract(p)
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(422, "无法提取文件文字，请检查格式和加密设置")
            Path("/store", r + "-" + i + ".txtdata").write_text(text)
            fs.append(
                dict(id=i, name=name, pages=n, hash=sha(raw), characters=len(text))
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
        a["files"] = json.loads(a["files"])
        t = json.loads(a.pop("snap"))
        a["team"] = t["name"]
        a["actors"] = [
            dict(id=p["id"], name=p["name"], skills=[s["name"] for s in p["skills"]])
            for p in [t["host"]] + t["experts"]
        ]
        a["cards"] = deliveries.summaries(c, r)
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
async def feed(r: str, x: dict, u=U):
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
def file(r: str, f: str, u=U):
    with tx() as c:
        a = room(c, u, r)
    b = check(next((x for x in json.loads(a["files"]) if x["id"] == f), None))
    ext = Path(b["name"]).suffix.lower()
    return FileResponse(
        "/store/" + r + "-" + f + ext,
        filename=b["name"],
        content_disposition_type="inline" if ext == ".pdf" else "attachment",
    )


@app.post("/api/rooms/{r}")
def command(r: str, x: dict, u=U):
    with tx() as c:
        a = room(c, u, r, True)
        op = x["op"]
        s = a["status"]
        i = x["cmd"]
        require(re.fullmatch("[a-z0-9-]{20,36}", i))
        if one(c, "select id from jobs where id=%s", i):
            return {"ok": True}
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
            require(op in ["say", "supplement"] and 0 < len(msg) <= 6000)
            require(s in ["running", "paused", "complete"], "请等待当前回复")
            if op == "supplement":
                require(s == "complete")
            actors = json.loads(a["snap"])
            who = next(
                (p for p in actors["experts"] if p["id"] == x.get("target")),
                actors["host"],
            )
            kind = (
                ("supplement" if op == "supplement" else "follow")
                if s == "complete"
                else "insert"
            )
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
                "@" + who["name"] + " " + msg,
                cmd=i,
                phase=kind,
            )
        return {"ok": True}


app.mount("/", StaticFiles(directory="ui/dist", html=True))
