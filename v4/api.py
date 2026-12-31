from resources import *
import mailauth
import invitation_codes
import notices
import output_api, review_api, deliveries, plaza, identity, spaces, accounts, idproxy
from fastapi import FastAPI, Request, Response, UploadFile, File, Depends
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import asyncio, collections, logging, sys
from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app):
    init()
    sys.stdout = open(os.devnull, "w")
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
app.include_router(output_api.router(U))
app.include_router(plaza.router(U))
app.include_router(identity.router(U))
app.include_router(accounts.router(U))
app.include_router(mailauth.router(U))
app.include_router(spaces.router(U))
app.include_router(invitation_codes.router(U))
idproxy.configure(app)


@app.get("/api/health")
def health():
    with tx() as c:
        run(c, "select 1")
    return {"version": "5.3"}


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
    name = str(x.get("name") or "").strip()
    require(0 < len(name) <= 254, "请输入账号或邮箱")
    with tx() as c:
        if "@" in name:
            address = mailauth.digest(mailauth.email(name))
            a = one(
                c,
                "select m.*,v.provider from verified_mail v join members m on m.id=v.person where v.address=%s and m.active=1 for update",
                address,
            )
        else:
            a = one(
                c, "select * from members where name=%s and active=1 for update", name
            )
        if a and (
            a.get("provider")
            or (
                a["pw"] == "!"
                and one(c, "select 1 from external_identities where person=%s", a["id"])
            )
        ):
            return {"external": True}
        name = a["id"] if a else sha(name.lower())
        failed[name] = [t for t in failed[name] if t > now() - 300000]
        check(len(failed[name]) < 12, "登录尝试过多，请稍后再试", 429)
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
def invite(x: dict | None = None, u=U):
    with tx() as c:
        return invitation_codes.create(c, u, "", x or {})


@app.post("/api/settings")
def settings(x: dict, u=U):
    require(
        not {"old", "password", "code", "confirm", "token"}.intersection(x),
        "请在账户与安全中验证身份后修改密码",
    )
    display = x.get("display")
    require(
        isinstance(display, str) and 0 < len(display.strip()) < 70,
        "请填写真实姓名，最多 69 个字",
    )
    with tx() as c:
        spaces.bind(c, u)
        if not {"team", "model", "cache"}.intersection(x):
            run(
                c, "update members set display=%s where id=%s", display.strip(), u["id"]
            )
        else:
            if x.get("team"):
                governance.resolve(c, u["id"], x["team"], "team")
            if x.get("model"):
                governance.lock_model(c, u["id"], x["model"])
            prefs = json.loads(
                one(c, "select prefs from members where id=%s for update", u["id"])[
                    "prefs"
                ]
            )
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
            i != u["id"] and u["lvl"] == 0 and one(c, "select id from members where id=%s", i),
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
        notices.reroute(c)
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
        failed_rooms=tuple(x["id"] for x in rooms if x["status"]=="failed")
        awaiting={x["room"] for x in rows(c,"select room from review_gates where room in %s and stage='blocked' and partial=0",failed_rooms)} if failed_rooms else set()
        for roomrow in rooms:
            roomrow["awaiting_partial"]=roomrow["id"] in awaiting
            roomrow["filenames"] = [f["name"] for f in json.loads(roomrow.pop("files"))]
        items = rows(
            c,
            """select a.id,a.name,a.kind,a.rev,a.updated,a.data,a.cred!='' as saved,
                      i.release_id
                 from assets a left join release_installs i
                   on i.person=a.owner and i.asset_id=a.id
                where a.owner=%s and not a.removed order by a.updated desc""",
            u["id"],
        )
        for x in items:
            x["data"] = json.loads(x["data"])
            if x["kind"] == "skill" and x["data"].get("native"):
                # Only project immutable package metadata in the library.
                old = x["data"].pop("native")
                x["data"]["package"] = dict(
                    {k: old[k] for k in ("files", "envelope", "root", "sha256") if k in old},
                    executable=True, legacy=False, extras=True,
                )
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


def _owned_asset_for_update(c, owner, i, kind=None):
    check(
        one(
            c,
            "select id from assets where owner=%s and id=%s and not removed for update",
            owner,
            i,
        ),
        "配置不存在、已删除或不是你创建的，无法编辑或删除",
        409,
    )
    return asset(c, owner, i, kind)


@app.post("/api/assets")
def save(x: dict, u=U):
    kind = x.get("kind")
    i = x.get("id")
    name = str(x.get("name") or "").strip()
    o = u["id"]
    require(0 < len(name) <= 110, "请填写名称")
    require(isinstance(x.get("data"), dict), "请填写配置")
    key = ""
    if kind == "model":
        require(isinstance(x.get("key", ""), str), "请检查 API Key")
        key = x.get("key", "").strip()
        x = dict(x, key=key)
    with tx() as c:
        spaces.bind(c, u)
        old = _owned_asset_for_update(c, o, i, kind) if i else None
        check(not old or not old["data"].get("grant"), "不能编辑他人共享的模型连接")
        if old and kind == "model":
            check(
                x.get("rev", old["rev"]) == old["rev"],
                "模型连接已更改，请刷新后重新编辑",
                409,
            )
            require(key or old["cred"], "此连接未保存密钥，请填写 API Key")
            governance.idle_model_refs(c, old)
        d = clean(c, o, kind, x, old and old["data"])
        if (
            old
            and old["data"].get("_pin")
            and old["data"].get("url") == d.get("url")
            and old["data"].get("protocol") == d.get("protocol")
        ):
            d["_pin"] = old["data"]["_pin"]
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
        spaces.bind(c, u)
        a = _owned_asset_for_update(c, u["id"], i)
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
        if a["kind"] == "model":
            refs = governance.idle_model_refs(c, a)
            for grant in rows(
                c,
                "select id from model_grants where connection_id=%s and issuer=%s and revoked is null for update",
                i,
                u["id"],
            ):
                governance.revoke(c, u["id"], grant["id"])
            governance.clear_model_defaults(c, refs)
            run(c, "delete from model_connections where id=%s and owner=%s", i, u["id"])
        run(
            c,
            "update shares set state='revoked' where asset=%s and owner=%s",
            i,
            u["id"],
        )
        run(c, "update assets set removed=1,cred='',data='{}' where id=%s", i)
        trace("asset.delete", id=i, kind=a["kind"])
        return {"deleted": i}


@app.post("/api/test/{i}")
def test(i: str, u=U):
    from provider5 import invoke, Fault

    try:
        return invoke(
            u["id"], i, [{"role": "user", "content": "Only reply OK"}],
            workspace=u, probe=True,
        )
    except Fault as e:
        raise HTTPException(422, str(e))


def _import_skills(source, u):
    items = unpack(source)
    with tx() as c:
        result = [create(c, u["id"], "skill", name, data) for name, data in items]
    for i, (_, data) in zip(result, items):
        meta = data["package"]
        trace("skill.import", skill=i, files=meta["files"], sha256=meta["sha256"],
              legacy=meta["legacy"], executable=meta["executable"])
    return result


@app.post("/api/import")
def upload(file: UploadFile, u=U):
    return _accept_skill_upload(file, u)


@app.post("/api/import/chunks/{upload_id}")
def upload_chunk(upload_id: str, file: UploadFile, offset: int = 0, last: bool = False, u=U):
    return _accept_skill_upload(file, u, upload_id, offset, last)


def _accept_skill_upload(file, u, upload_id="", offset=0, last=False):
    # File uploads are already spooled by Starlette. Avoid retaining their
    # bytes in the database or copying the whole multipart body into memory.
    try:
        if upload_id:
            with skill_packages.upload_part(
                u["id"], upload_id, offset, file.file, last
            ) as stream:
                return _import_skills(stream, u) if last else {"offset": stream.tell()}
        return _import_skills(file.file, u)
    except ValueError as exc:
        raise HTTPException(
            422, "Skill 清单无效" if len(str(exc)) > 120 else str(exc)
        ) from None
    except (zipfile.BadZipFile, RuntimeError, RecursionError, EOFError):
        raise HTTPException(422, "无法读取 ZIP 或 SKILL.md") from None
    except OSError:
        raise HTTPException(507, "工作区存储不足，请释放空间或稍后重试") from None


@app.get("/api/zip/{i}")
def archive(i: str, u=U, format: str = "original"):
    from tempfile import TemporaryFile

    with tx() as c:
        d = asset(c, u["id"], i, "skill")["data"]
    # Never accept a digest from the client. Access is restricted to the
    # authorized immutable resource, including its exact original filename tree.
    path = skill_packages.download_path(d, format)
    if path:
        check(path.is_file(), "归档文件不可用，请恢复原始文件", 409)
        return FileResponse(path, media_type="application/zip", filename="skill.zip")

    def chunks():
        with TemporaryFile(dir="/store") as f:
            skill_packages.write_export(d, format, f)
            f.seek(0)
            while block := f.read(skill_packages.CHUNK):
                yield block

    return StreamingResponse(
        chunks(),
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
        0 < len(goal.strip()) <= 131072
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
            # Uploads happen outside the transaction. Validate the exact
            # revisions again before making the room visible to workers.
            spaces.bind(c, u)
            for ref, rev in sorted(
                {(p["model"], p["modelRev"]) for p in [t["host"]] + t["experts"]}
            ):
                governance.lock_model(c, u["id"], ref, rev)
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
            run(c, "insert into review_gates(room,stage) values(%s,'independent')",r)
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


def room_readers(c, r):
    return rows(
        c,
        """select m.id,m.name,m.display,m.active
        from room_readers rr join members m on m.id=rr.person
        where rr.room=%s order by rr.ts desc""",
        r,
    )


@app.get("/api/rooms/{r}/sharing")
def sharing(r: str, u=U):
    with tx() as c:
        room(c, u, r, True)
        return room_readers(c, r)


@app.post("/api/rooms/{r}/sharing")
def share_room(r: str, x: dict, u=U):
    with tx() as c:
        room(c, u, r, True)
        action = x.get("action")
        require(action in ("find", "share", "revoke"))
        if action == "revoke":
            target = x.get("id")
            require(isinstance(target, str) and re.fullmatch("[a-f0-9]{24}", target))
            run(c, "delete from room_readers where room=%s and person=%s", r, target)
            notices.revoke(c, r, target)
            return room_readers(c, r)
        name = x.get("name")
        require(isinstance(name, str) and 0 < len(name.strip()) <= 64)
        target = one(
            c,
            "select id,name,display,lvl from members where name=%s and active=1 for update",
            name.strip(),
        )
        message = "未找到可分享的用户，请核对用户名和所属课题组"
        require(target, message)
        require(target["id"] != u["id"], "无需分享给自己")
        domain = c.fac_space
        if domain not in (PERSONAL, None) and target["lvl"] != 0:
            require(
                one(
                    c,
                    """select 1 from group_members where gid=%s and person=%s
                    and active=1 for update""",
                    domain,
                    target["id"],
                ),
                message,
            )
        if action == "find":
            return {k: target[k] for k in ("id", "name", "display")}
        require(x.get("id") == target["id"], "接收人已变更，请重新确认")
        run(
            c,
            """insert into room_readers(room,person,ts) values(%s,%s,%s)
              on duplicate key update ts=ts""",
            r,
            target["id"],
            now(),
        )
        notices.send(c, target["id"], "room", r, domain)
        return room_readers(c, r)


@app.get("/api/rooms/{r}/access")
def check_room_access(r: str, u=U):
    with tx() as c:
        room(c, u, r, access_only=True)
        return {"ok": True}


@app.get("/api/rooms/{r}")
def detail(r: str, u=U):
    with tx() as c:
        a = room(c, u, r)
        a["grouped"] = c.fac_space not in (None, PERSONAL)
        a["personal"] = c.fac_space == PERSONAL or (
            c.fac_space is None
            and a["owner"] != u["id"]
            and (u.get("personal") or u["lvl"] != 0)
        )
        a["files"] = json.loads(a["files"])
        t = json.loads(a.pop("snap"))
        a["team"] = t["name"]
        a["actors"] = [
            dict(id=p["id"], name=p["name"], skills=[s["name"] for s in p["skills"]])
            for p in [t["host"]] + t["experts"]
        ]
        sealed = deliveries.sealed(c,r)
        a["cards"] = deliveries.project(deliveries.summaries(c, r),sealed)
        a["native"] = [] if sealed else output_api.summaries(c, r)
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
            if a["owner"] != u["id"]:
                e["meta"].pop("request", None)
        if a["owner"] == u["id"]:
            from trace_projection import label_views
            label_views(c, r, a["events"])
        a["calls"] = rows(
            c,
            "select id,actor,step,model,actual,state,tokens,elapsed,receipt,details,ts from calls where room=%s order by ts",
            r,
        )
        for b in a["calls"]:
            b["details"] = json.loads(b["details"])
        if a["owner"] != u["id"]:
            a.pop("connection", None)
            for b in a["calls"]:
                b.pop("receipt", None)
                b["details"] = {
                    k: b["details"].get(k) for k in ("protocol", "input", "output")
                }
        elif a["connection"]:
            try:
                model(c, u["id"], a["connection"])
            except HTTPException:
                # The immutable historical snapshot can outlive the connection.
                a["connection"] = ""
        a["reports"] = rows(
            c, "select * from outputs where room=%s order by version desc", r
        )
        return a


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
        if op in ["compact", "note", "rename", "delete", "pause", "resume", "stop", "retry"]:
            run(
                c,
                "insert into jobs values(%s,%s,'control','{}','done',%s)",
                i,
                r,
                now(),
            )
        if op == "compact":
            snap=json.loads(a["snap"])
            seat=check(next((p for p in [snap["host"],*snap["experts"]] if p["id"]==x.get("text")),None))
            emit(c,r,"compact.request",seat["name"],"将在本席下次发言前压缩历史",seat=seat["id"])
            return {"ok":True}
        if op == "note":
            f = check(
                next((f for f in json.loads(a["files"]) if f["id"] == x["file"]), None)
            )
            require(
                0 < len(x["text"]) <= 131072
                and 1 <= x["page"] <= f["pages"]
                and len(x.get("quote", "")) <= 131072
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
            run(c, "delete from room_readers where room=%s", r)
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
            if op == "resume" and one(c, "select id from jobs where room=%s and state='queued' and kind='start'", r):
                from workspace_resume import archive_path
                check(not one(c, "select id from calls where room=%s and state in ('unknown','sending')", r),
                      "暂停前有未确认的请求，无法自动续跑", 409)
                for row in rows(c, "select id from native_runs where room=%s and json_unquote(json_extract(meta,'$.state'))='running'", r):
                    check(archive_path(row["id"]).is_file(), "缺少工作目录存档。已保留原有结果，未执行任何请求", 409)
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
            if x.get("partial"):
                require(one(c,"select room from review_gates where room=%s and stage='blocked'",r))
                run(c,"update review_gates set partial=1 where room=%s",r)
            require(s == "failed", "只允许恢复失败的任务")
            from model_transport import unsent
            pending = rows(c,
                "select id, step, state, receipt, tokens, details from calls "
                "where room=%s and state not in ('ok','empty','not_sent') "
                "and not (state='failed' and coalesce(json_unquote(json_extract(details,'$.error_type')),'')='ContextOverflow') for update", r)
            check(
                all(unsent(x) for x in pending),
                "有未确认的调用，禁止自动重复扣费",
                409,
            )
            for previous in pending:
                run(c, "update calls set state='not_sent', step=concat('not-sent-', id), "
                    "details=json_set(details,'$.attempted_step',%s) where id=%s",
                    previous["step"],previous["id"])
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
            require(op in ["say", "check", "supplement"] and 0 < len(msg) <= 131072)
            require(s in ["running", "paused", "complete"], "请等待当前回复")
            if op == "supplement":
                require(s == "complete")
            kind = (
                ("supplement" if op == "supplement" else "follow")
                if s == "complete"
                else "insert"
            )
            pending = x.get("pending")
            if pending is not None:
                require(kind == "supplement" and type(pending) is int and 0 < pending < 2**53)
                require(x.get("target") in {p["id"] for p in json.loads(a["snap"])["experts"]},
                        "请选择本场参会专家")
                require(one(c,"select seq from timeline where room=%s and kind='chair.pending' and seq=%s",
                            r,pending), "未找到待核查发言")
                require(not one(c,"select seq from timeline where room=%s and kind='question' "
                                "and json_extract(meta,'$.pending')=%s",r,pending), "此条发言已转交")
                require(x.get("version") == a["version"], "请刷新后使用最新报告")
            x = governance.prepare(c, a, x, files or [], kind)
            post = kind=="insert" and one(c,"select room from review_gates where room=%s and stage='summary'",r)
            if post:
                kind = "post"
            if kind not in ("insert","post"):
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
                target=x["target"],target_name=x["actor"],
                phase=kind,
                pending=pending,
                model=x["model"],
                skills=x["skills"],
                attachments=x["attachments"],
            )
        return {"ok": True}


import meeting_feed
app.include_router(meeting_feed.router(U, command))

app.mount("/", StaticFiles(directory="ui/dist", html=True))
