"""facutality Web API. The private worker has no public listener."""

import asyncio
import hashlib
import hmac
import json
import secrets
import shutil
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .db import (
    COMMIT,
    DATA,
    ROOT,
    adduser,
    db,
    dump,
    event,
    hashstr,
    job,
    many,
    now,
    one,
    password,
    profile,
    secret,
    uid,
)
from .gateway import GatewayError, endpoint, local
from .skill_packages import LIMIT, Package, export_zip, parse_uploads

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/assets", StaticFiles(directory=ROOT / "web"), name="assets")


@app.get("/sessions")
@app.get("/sessions/{sid}")
@app.get("/sessions/{sid}/runs/{rid}")
@app.get("/sessions/{sid}/runs/{rid}/{pane}")
@app.get("/inbox")
@app.get("/inbox/{submission}")
@app.get("/settings/{section}")
@app.get("/")
def home():
    return FileResponse(ROOT / "web/index.html")


def require(value, msg="权限不足", status=403):
    if not value:
        raise HTTPException(status, msg)
    return value


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    return JSONResponse({"detail": "参数无效，请检查必填项、长度和格式。"}, 422)


@app.middleware("http")
async def guards(req: Request, call_next):
    if req.method not in ("GET", "HEAD"):
        if req.headers.get("x-facutality") != "1":
            return JSONResponse({"detail": "请求来源不符合要求"}, 403)
        size = req.headers.get("content-length", "0" if req.method == "DELETE" else "")
        if not size.isdigit() or int(size) > 53 * 1024 * 1024:
            return JSONResponse({"detail": "单批最多 50 MB"}, 413)
    resp = await call_next(req)
    resp.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; font-src 'self' data: blob:; worker-src 'self' blob:; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        }
    )
    return resp


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Body):
    name: str = Field(min_length=2, max_length=44)
    password: str = Field(min_length=8, max_length=160)
    invite: str = Field("", max_length=100)


class Change(Body):
    current: str = Field(max_length=160)
    new: str = Field(min_length=12, max_length=160)


attempts = defaultdict(deque)


def identity(req: Request):
    with db() as c:
        return require(
            one(
                c,
                "SELECT u.id,u.name,u.role,u.course,t.name AS course_name FROM logins l JOIN users u ON u.id=l.user JOIN courses t ON t.id=u.course WHERE l.token=? AND l.expires>?",
                hashstr(req.cookies.get("fac", "")),
                now(),
            ),
            "请登录",
            401,
        )


def admin(u=Depends(identity)):
    require(u["role"] == "admin")
    return u


@app.get("/v1/me")
def me(u=Depends(identity)):
    return u


@app.post("/v1/login")
def login(body: Login, req: Request, res: Response):
    queue = attempts[req.client.host]
    while queue and queue[0] < now() - 300:
        queue.popleft()
    require(len(queue) < 18, "登录尝试过多，请稍后再试", 429)
    queue.append(now())
    with db(True) as c:
        if body.invite:
            course = require(
                one(c, "SELECT id FROM courses WHERE invite=?", body.invite),
                "邀请码无效",
                400,
            )
            require(
                not one(c, "SELECT id FROM users WHERE name=?", body.name),
                "用户名已存在",
                409,
            )
            adduser(c, body.name, body.password, "user", course["id"])
        user = one(c, "SELECT * FROM users WHERE name=?", body.name)
        require(
            user
            and not one(c, "SELECT 1 FROM disabled WHERE user=?", user["id"])
            and hmac.compare_digest(
                user["pw"], password(body.password, user["pw"].split(":")[0])
            ),
            "用户名或密码不正确",
            401,
        )
        c.execute(
            "INSERT INTO member_info(user,last_login) VALUES(?,?) ON CONFLICT(user) DO UPDATE SET last_login=excluded.last_login",
            (user["id"], now()),
        )
        token = secrets.token_urlsafe(36)
        c.execute("DELETE FROM logins WHERE expires<=?", (now(),))
        c.execute(
            "INSERT INTO logins VALUES(?,?,?)",
            (hashstr(token), user["id"], now() + 43200),
        )
    res.set_cookie(
        "fac",
        token,
        max_age=43200,
        httponly=True,
        samesite="strict",
        secure=req.url.scheme == "https",
    )
    queue.clear()
    return {"ok": True}


@app.post("/v1/logout")
def logout(req: Request, res: Response):
    with db(True) as c:
        c.execute(
            "DELETE FROM logins WHERE token=?", (hashstr(req.cookies.get("fac", "")),)
        )
    res.delete_cookie("fac")
    return {}


@app.post("/v1/password")
def change(body: Change, u=Depends(identity)):
    with db(True) as c:
        pw = one(c, "SELECT pw FROM users WHERE id=?", u["id"])["pw"]
        require(
            hmac.compare_digest(pw, password(body.current, pw.split(":")[0])),
            "原密码错误",
            400,
        )
        c.execute("UPDATE users SET pw=? WHERE id=?", (password(body.new), u["id"]))
        c.execute("DELETE FROM resets WHERE user=?", (u["id"],))
        c.execute("DELETE FROM logins WHERE user=?", (u["id"],))
    return {}


@app.get("/health")
def health():
    with db() as c:
        beat = one(c, "SELECT ts FROM signals WHERE name='runner'")
        ready = beat and beat["ts"] > now() - 20
        return JSONResponse(
            {"web": "ok", "runner": "ok" if ready else "offline", "skill": COMMIT[:7]},
            200 if ready else 503,
        )


def plan(c, course):
    row = one(
        c,
        "SELECT p.rev,p.config FROM courses t JOIN plans p ON t.active=p.rev AND p.course=t.id WHERE t.id=?",
        course,
    )
    require(row, "尚未启用配置", 409)
    return row["rev"], json.loads(row["config"])


def masked(cfg):
    cfg = cfg.copy()
    cfg["has_key"] = bool(cfg.pop("key", ""))
    return cfg


class ModelSpec(Body):
    protocol: Literal["offline", "chat", "messages", "responses"]
    timeout: int = Field(210, ge=10, le=1800)
    parallel: int = Field(4, ge=1, le=8)
    chunk_bytes: int = Field(21000, ge=4096, le=128000)
    tool_limit: int | None = Field(None, ge=128, le=32000000)
    unit_limit: int | None = Field(None, ge=128, le=32000000)
    temperature: float | None = Field(None, ge=0, le=1)
    strict_model: bool = False
    require_usage: bool = False
    include_usage: bool = False
    url: str = Field(max_length=500)
    auth: Literal["bearer", "api_key"]
    model: str = Field(max_length=150)
    limit: int = Field(ge=128, le=32000000)
    context: int = Field(32768, ge=2048, le=32000000)
    token_field: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    stream: bool
    no_thinking: bool = False


class SkillSpec(Body):
    rounds: int = Field(3, ge=1, le=12)
    disabled_tools: list[
        Literal[
            "read_page",
            "search_paper",
            "extract_tables",
            "extract_figures",
            "inspect_evidence",
            "compare_images",
            "verify_statistics",
            "read_paper",
        ]
    ] = Field(default_factory=list, max_length=8)
    scope: Literal["all", "average", "statistic"] = "all"
    prompt: str = Field(min_length=1, max_length=24000)
    format: str = Field(min_length=1, max_length=4000)
    rng: bool
    deep: bool
    images: bool


class Config(ModelSpec, SkillSpec):
    pass


class Draft(Body):
    version: int
    config: Config
    key: str = Field("", max_length=4096)
    clear_key: bool = False


class Version(Body):
    version: int


class Publish(Version):
    test_id: str


@app.get("/v1/settings")
def settings(u=Depends(admin)):
    with db() as c:
        t = one(c, "SELECT * FROM courses WHERE id=?", u["course"])
        history = many(
            c,
            "SELECT rev,ts,config FROM plans WHERE course=? ORDER BY rev DESC",
            u["course"],
        )
        for h in history:
            h["config"] = masked(json.loads(h["config"]))
        return {
            "draft": masked(json.loads(t["draft"])),
            "version": t["version"],
            "active": t["active"],
            "history": history,
            "invite": t["invite"],
            "skill": COMMIT,
        }


@app.post("/v1/settings/invite")
def reset_code(u=Depends(admin)):
    with db(True) as c:
        c.execute(
            "UPDATE courses SET invite=? WHERE id=?",
            (secrets.token_urlsafe(14), u["course"]),
        )
    return {}


@app.put("/v1/settings")
def save(body: Draft, u=Depends(admin)):
    cfg = body.config.model_dump()
    require(cfg["context"] > cfg["limit"], "输出上限应低于上下文长度", 422)
    require(not cfg["deep"] or cfg["rng"], "深度图形检查需要随机模板检查", 422)
    require(
        not body.key or all(32 < ord(i) < 127 for i in body.key),
        "密钥不能含空格或控制字符",
        422,
    )
    with db(True) as c:
        t = one(c, "SELECT * FROM courses WHERE id=?", u["course"])
        require(t["version"] == body.version, "草稿已变化，请重新打开设置", 409)
        old = json.loads(t["draft"])
        same = all(old.get(k) == cfg[k] for k in ("protocol", "auth", "url"))
        cfg["key"] = (
            secret(body.key)
            if body.key
            else (old["key"] if same and not body.clear_key else "")
        )
        final = ""
        if cfg["protocol"] != "offline":
            try:
                final = endpoint(cfg["protocol"], cfg["url"])
            except GatewayError as e:
                raise HTTPException(422, str(e))
            require(cfg["model"], "请填写模型名称", 422)
            if local(final):
                cfg["key"] = ""
            else:
                require(cfg["key"], "更改地址或鉴权后需重新输入密钥", 422)
        c.execute(
            "UPDATE courses SET draft=?,version=version+1 WHERE id=?",
            (dump(cfg), u["course"]),
        )
        return {
            "version": body.version + 1,
            "endpoint": final,
            "has_key": bool(cfg["key"]),
        }


@app.post("/v1/settings/preview", status_code=202)
def preview(b: Version, u=Depends(admin)):
    with db(True) as c:
        t = one(c, "SELECT * FROM courses WHERE id=?", u["course"])
        require(t["version"] == b.version, "方案已变化", 409)
        return {"id": job(c, u["id"], "test", json.loads(t["draft"]), b.version)}


@app.post("/v1/settings/publish")
def publish(b: Publish, u=Depends(admin)):
    with db(True) as c:
        t = one(c, "SELECT * FROM courses WHERE id=?", u["course"])
        test = one(
            c,
            "SELECT config FROM jobs WHERE id=? AND owner=? AND kind='test' AND rev=? AND state='done'",
            b.test_id,
            u["id"],
            b.version,
        )
        require(
            t["version"] == b.version and test and test["config"] == t["draft"],
            "请先试跑当前草稿",
            409,
        )
        rev = t["active"] + 1
        c.execute(
            "INSERT INTO plans VALUES (?,?,?,?)", (u["course"], rev, t["draft"], now())
        )
        c.execute(
            "UPDATE courses SET active=?,version=version+1 WHERE id=?",
            (rev, u["course"]),
        )
        return {"rev": rev}


@app.post("/v1/settings/restore/{rev}")
def restore(rev: int, b: Version, u=Depends(admin)):
    with db(True) as c:
        row = require(
            one(
                c, "SELECT config FROM plans WHERE course=? AND rev=?", u["course"], rev
            ),
            "版本不存在",
            404,
        )
        require(
            c.execute(
                "UPDATE courses SET draft=?,version=version+1 WHERE id=? AND version=?",
                (row["config"], u["course"], b.version),
            ).rowcount,
            "草稿已更新",
            409,
        )
    return {}


class Session(Body):
    name: str = Field("新会话", min_length=1, max_length=80)
    archived: bool = False


@app.get("/v1/sessions")
def sessions(u=Depends(identity)):
    with db() as c:
        return many(
            c,
            """WITH activity AS (
                 SELECT s.id, count(CASE WHEN j.kind='audit' THEN 1 END) AS rounds,
                 count(CASE WHEN j.kind='audit' AND j.state='done' THEN 1 END) AS completed, max(j.rowid) AS last_job,
                        count(b.id) AS sent, count(nullif(b.feedback,'')) AS replies,
                        coalesce(sum(b.opened),0) AS opened,
                        sum(CASE WHEN j.state IN ('queued','running','audit','model','deep','planning') THEN 1 ELSE 0 END) AS pending
                 FROM sessions s LEFT JOIN jobs j ON j.session=s.id
                 LEFT JOIN submissions b ON b.job=j.id
                 WHERE s.owner=? AND s.id NOT IN (SELECT id FROM removed_sessions) GROUP BY s.id
               )
               SELECT s.*, a.rounds,a.completed,a.sent,a.replies,a.opened,a.pending,
                      j.state AS latest, b.state AS review
               FROM activity a JOIN sessions s ON s.id=a.id
               LEFT JOIN jobs j ON j.rowid=a.last_job
               LEFT JOIN submissions b ON b.job=j.id
               ORDER BY s.updated DESC, s.rowid DESC""",
            u["id"],
        )


@app.post("/v1/sessions")
def create(b: Session, u=Depends(identity)):
    s = uid()
    with db(True) as c:
        c.execute(
            "INSERT INTO sessions VALUES(?,?,?,?,?)", (s, u["id"], b.name, 0, now())
        )
    return {"id": s}


@app.patch("/v1/sessions/{sid}")
def patch(sid: str, b: Session, u=Depends(identity)):
    with db(True) as c:
        require(
            c.execute(
                "UPDATE sessions SET name=?,archived=?,updated=? WHERE id=? AND owner=? AND id NOT IN (SELECT id FROM removed_sessions)",
                (b.name, b.archived, now(), sid, u["id"]),
            ).rowcount
        )
    return {}


def valid_session(c, sid, u):
    return require(
        one(
            c,
            "SELECT * FROM sessions WHERE id=? AND owner=? AND id NOT IN (SELECT id FROM removed_sessions)",
            sid,
            u["id"],
        ),
        "会话不可用",
        404,
    )


@app.delete("/v1/sessions/{sid}")
def delete_session(sid: str, u=Depends(identity)):
    with db(True) as c:
        valid_session(c, sid, u)
        # A submission has its own immutable report and attachment grants.
        runs = many(
            c,
            "SELECT j.id,j.state,s.id shared FROM jobs j LEFT JOIN submissions s ON j.id=s.job WHERE j.session=?",
            sid,
        )
        chats = many(
            c,
            "SELECT j.id,j.state FROM chats t JOIN jobs j ON t.id=j.id JOIN jobs r ON t.run=r.id WHERE r.session=?",
            sid,
        )
        require(
            all(
                x["state"]
                in ("done", "failed", "cancelled", "planned", "clarify", "paused")
                for x in runs + chats
            ),
            "请先结束正在执行的审查或追问",
            409,
        )
        private = [r["id"] for r in runs if not r["shared"]] + [t["id"] for t in chats]
        for r in runs:
            c.execute("DELETE FROM chats WHERE run=?", (r["id"],))
            c.execute(
                "DELETE FROM annotations WHERE job=? AND submission IS NULL", (r["id"],)
            )
        for j in private:
            for table in ("traces", "events", "agents", "annotations"):
                c.execute(f"DELETE FROM {table} WHERE job=?", (j,))
            c.execute("DELETE FROM jobs WHERE id=?", (j,))
        kept = sum(bool(r["shared"]) for r in runs)
        if kept:
            c.execute(
                "UPDATE sessions SET archived=1,name='已删除会话' WHERE id=?", (sid,)
            )
            c.execute("INSERT INTO removed_sessions VALUES(?)", (sid,))
        else:
            c.execute("DELETE FROM sessions WHERE id=?", (sid,))
    for j in private:
        folder = DATA / "runs" / j
        if folder.is_dir():
            shutil.rmtree(folder)
    return dict(retained=kept)


@app.get("/v1/sessions/{sid}/reports")
def reports(sid: str, u=Depends(identity)):
    with db() as c:
        valid_session(c, sid, u)
        rows = many(
            c,
            """SELECT j.id,j.kind,j.rev,j.created,j.state,j.files,j.result,s.id AS submission,s.state AS review,s.feedback,s.opened,
    (SELECT note FROM events WHERE job=j.id ORDER BY seq DESC LIMIT 1) AS note
    FROM jobs j LEFT JOIN submissions s ON s.job=j.id WHERE j.session=? AND j.owner=? ORDER BY j.rowid""",
            sid,
            u["id"],
        )
        reviews, messages = [], []
        for r in rows:
            r["result"] = json.loads(r["result"]) if r["state"] == "done" else None
            if r["kind"] == "message":
                cfg = frozen(c, r["id"])[1]
                messages.append(
                    {
                        "id": r["id"],
                        "question": cfg["message"],
                        "state": r["state"],
                        "result": r["result"],
                        "note": r["note"],
                        "traces": traces(c, r["id"]),
                        **labels(cfg),
                    }
                )
                continue
            r["files"] = json.loads(r["files"])
            r.update(details(c, r["id"]))
            reviews.append(r)
        if messages:
            # One private conversation alongside the review rounds, never a report.
            reviews.insert(
                0,
                dict(
                    id=messages[0]["id"],
                    kind="dialog",
                    files=[],
                    messages=messages,
                    state=messages[-1]["state"],
                    model=messages[-1]["model"],
                ),
            )
        return reviews


def require_capacity(c, u):
    row = one(
        c,
        """SELECT count(*) AS n FROM jobs WHERE owner=?
           AND state IN ('running','queued','audit','model','deep','planning')""",
        u["id"],
    )
    require(row["n"] < 4, "已有四轮任务，请稍候", 429)


@app.post("/v1/sessions/{sid}/batches", status_code=202)
async def upload(
    sid: str,
    req: Request,
    files: list[UploadFile] = File(...),
    goal: str = Form("", max_length=1200),
    consent: bool | None = Form(
        None
    ),  # Legacy quick reviews may explicitly withhold excerpts.
    model_id: str = Form("", max_length=64),
    skill_ids: list[str] = Form([]),
    mode: Literal["full", "quick"] | None = Form(None),
    revision: int | None = Form(None),
    dedupe: str = Header(alias="Idempotency-Key", min_length=10, max_length=100),
    u=Depends(identity),
):
    require(
        set((await req.form()).keys())
        <= {"files", "goal", "revision", "consent", "mode", "model_id", "skill_ids"}
        and not req.query_params,
        "仅接受审查要求和文件",
        422,
    )
    require(1 <= len(files) <= 10, "每轮最多 10 个文件", 422)
    with db() as c:
        valid_session(c, sid, u)
    j = uid()
    folder = DATA / "runs" / j
    (folder / "in").mkdir(parents=True)
    total = 0
    manifest = []
    try:
        for i, f in enumerate(files):
            name = Path(f.filename or "").name[:200]
            ext = Path(name).suffix.lower()
            require(
                ext in (".pdf", ".xlsx", ".xls", ".csv", ".tsv", ".pptx", ".ppt", ".docx"),
                "支持 PDF、CSV、TSV、Excel、PPT、PPTX、DOCX",
                422,
            )
            alias = f"{i + 1:02d}" + ext
            h = hashlib.sha256()
            with (folder / "in" / alias).open("xb") as out:
                while chunk := await f.read(1024 * 512):
                    if out.tell() == 0:
                        require(
                            (ext != ".pdf" or b"%PDF-" in chunk[:1024])
                            and (ext not in (".xlsx",".pptx",".docx") or chunk.startswith(b"PK"))
                            and (ext not in (".xls",".ppt") or chunk.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))),
                            "文件内容与格式不匹配",
                            422,
                        )
                    total += len(chunk)
                    require(total <= 50 * 1024 * 1024, "每轮最多 50 MB", 413)
                    h.update(chunk)
                    out.write(chunk)
                require(out.tell(), "不能上传空文件", 422)
            manifest.append({"name": name, "alias": alias, "sha256": h.hexdigest()})
        with db(True) as c:
            s = valid_session(c, sid, u)
            prev = one(
                c,
                "SELECT id,session,files FROM jobs WHERE owner=? AND dedupe=?",
                u["id"],
                dedupe,
            )
            if prev:
                require(
                    prev["session"] == sid and prev["files"] == dump(manifest),
                    "请求编号重复",
                    409,
                )
                old = one(c, "SELECT plan FROM agents WHERE job=?", prev["id"])
                require(
                    not old or json.loads(old["plan"])["initial"] == goal.strip(),
                    "审查要求不同",
                    409,
                )
                if old and "choice" in json.loads(old["plan"]):
                    require(
                        json.loads(old["plan"])["choice"]
                        == [model_id, skill_ids, mode, consent],
                        "本轮选择已更改",
                        409,
                    )
                shutil.rmtree(folder)
                return {"id": prev["id"]}
            require(not s["archived"], "请先恢复会话", 409)
            require_capacity(c, u)
            rev, cfg = plan(c, u["course"])
            require(
                revision is None or revision == rev,
                "模型或 Skill 已切换，请确认配置后重新发送",
                409,
            )
            cfg = chosen(c, u, cfg, model_id, skill_ids)
            require_runnable(c, cfg)
            supports_full = (
                cfg["protocol"] != "offline" and cfg.get("scope", "all") == "all"
            )
            full = (
                (supports_full and consent is not False)
                if mode is None
                else mode == "full"
            )
            require(
                not full or supports_full, "全文审查需要综合审查 Skill 和模型连接", 422
            )
            job(
                c,
                u["id"],
                "audit",
                cfg,
                rev,
                id=j,
                session=sid,
                files=manifest,
                dedupe=dedupe,
            )
            data = dict(
                choice=[model_id, skill_ids, mode, consent],
                depth=full,
                auto_start=full and not goal.strip(),
                initial=goal.strip(),
                use_evidence=full or consent is not False,
                goal=goal.strip(),
                history=[],
                focus=cfg.get("scope", "all"),
                basis="",
                weights=[],
                stage="plan",
            )
            c.execute("INSERT INTO agents VALUES(?,?,NULL)", (j, dump(data)))
            event(c, j, "queued", "正在根据材料和 Skill 制定计划")
            c.execute(
                "UPDATE sessions SET name=CASE WHEN name='新会话' THEN ? ELSE name END,updated=? WHERE id=?",
                ((Path(manifest[0]["name"]).stem or "材料")[:60], now(), sid),
            )
        return {"id": j}
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def own(c, j, u):
    return require(
        one(
            c,
            "SELECT id,state,kind,result FROM jobs WHERE id=? AND owner=? AND (session IS NULL OR session NOT IN (SELECT id FROM removed_sessions)) AND (kind NOT IN ('question','test','probe','doctor') OR ?='admin')",
            j,
            u["id"],
            u["role"],
        ),
        "任务不可用",
        404,
    )


@app.get("/v1/runs/{j}")
def status(j: str, u=Depends(identity)):
    with db() as c:
        row = own(c, j, u)
        if row["kind"] == "audit":
            row.update(details(c, j))
        row["result"] = json.loads(row["result"]) if row["state"] == "done" else None
        row["traces"] = traces(c, j)
        row["note"] = one(
            c, "SELECT note FROM events WHERE job=? ORDER BY seq DESC LIMIT 1", j
        )["note"]
        return row


@app.get("/v1/runs/{j}/events")
async def events(j: str, req: Request, u=Depends(identity)):
    with db() as c:
        own(c, j, u)

    async def feed():
        cursor = req.headers.get("last-event-id", "0")
        for i in range(1200):
            with db() as c:
                if i % 20 == 0 and not one(
                    c,
                    "SELECT 1 FROM logins WHERE token=? AND user=? AND expires>?",
                    hashstr(req.cookies.get("fac", "")),
                    u["id"],
                    now(),
                ):
                    return
                rows = many(
                    c,
                    "SELECT * FROM events WHERE job=? AND seq>? ORDER BY seq",
                    j,
                    cursor,
                )
            for r in rows:
                cursor = r["seq"]
                yield f"id: {cursor}\ndata: {dump(r)}\n\n"
                if r["status"] in ("done", "failed", "cancelled"):
                    return
            if i % 20 == 0:
                yield ": ping\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(feed(), media_type="text/event-stream")


@app.post("/v1/runs/{j}/cancel")
def cancel(j: str, u=Depends(identity)):
    with db(True) as c:
        require(
            own(c, j, u)["state"]
            in (
                "queued",
                "running",
                "audit",
                "model",
                "deep",
                "planned",
                "clarify",
                "paused",
                "planning",
            ),
            "任务已结束",
            409,
        )
        event(c, j, "cancelled", "已取消")
    return {}


class Share(Body):
    pdf: bool = False
    data: bool = False
    job_id: str
    recipient: str = ""


class Confirm(Share):
    digest: str


def snapshot(c, j, u, recipient, pdf, data):
    r = own(c, j, u)
    require(r["kind"] == "audit" and r["state"] == "done", "尚无完整报告", 409)
    choices = recipients(c, u)
    t = require(
        next(
            (
                x
                for x in choices
                if x["id"] == recipient or not recipient and len(choices) == 1
            ),
            None,
        ),
        "请选择接收管理员",
        422,
    )
    return {
        "recipient": t["name"],
        "report": json.loads(r["result"]),
        "digest": hashstr(t["id"] + j + r["result"] + dump([pdf, data])),
    }, t["id"]


@app.post("/v1/submissions/preview")
def pre(b: Share, u=Depends(identity)):
    with db() as c:
        return snapshot(c, b.job_id, u, b.recipient, b.pdf, b.data)[0]


@app.post("/v1/submissions")
def submit(b: Confirm, u=Depends(identity)):
    with db(True) as c:
        data, t = snapshot(c, b.job_id, u, b.recipient, b.pdf, b.data)
        require(
            hmac.compare_digest(data["digest"], b.digest), "报告已变更，请重新预览", 409
        )
        c.execute(
            "INSERT OR IGNORE INTO submissions(id,job,teacher,report,ts) VALUES(?,?,?,?,?)",
            (uid(), b.job_id, t, dump(data["report"]), now()),
        )
        entry = require(
            one(c, "SELECT id FROM submissions WHERE job=? and teacher=?", b.job_id, t),
            "本轮已提交给其他管理员",
            409,
        )
        old = one(
            c, "select pdf,data from access_files where submission=?", entry["id"]
        )
        require(
            (
                not old
                and not one(
                    c, "SELECT 1 FROM submissions WHERE id=? AND opened=1", entry["id"]
                )
            )
            or (old and bool(old["pdf"]) == b.pdf and bool(old["data"]) == b.data),
            "已提交的授权不能通过重复提交更改",
            409,
        )
        c.execute(
            "INSERT OR IGNORE INTO access_files VALUES(?,?,?)",
            (entry["id"], b.pdf, b.data),
        )
        return entry


@app.delete("/v1/submissions/{sid}")
def withdraw(sid: str, u=Depends(identity)):
    with db(True) as c:
        require(
            c.execute(
                "DELETE FROM submissions WHERE id=? AND opened=0 AND job IN (SELECT id FROM jobs WHERE owner=? AND session NOT IN (SELECT id FROM removed_sessions))",
                (sid, u["id"]),
            ).rowcount,
            "管理员已读或提交不可用",
            409,
        )
    return {}


@app.get("/v1/inbox")
def inbox(u=Depends(admin)):
    with db() as c:
        return many(
            c,
            """SELECT s.id,s.ts,s.opened,s.state,j.rev,a.name,
                 json_extract(s.report,'$.scope') AS scope,
                 row_number() OVER series AS edition,
                 first_value(s.id) OVER series AS series_id
               FROM submissions s JOIN jobs j ON j.id=s.job
               JOIN users a ON a.id=j.owner
               WHERE s.teacher=? AND a.course=?
               WINDOW series AS (PARTITION BY j.session ORDER BY s.ts,s.rowid)
               ORDER BY s.ts DESC,s.rowid DESC""",
            u["id"],
            u["course"],
        )


def authorized(c, sid, u):
    return require(
        one(c, "SELECT * FROM submissions WHERE id=? AND teacher=?", sid, u["id"]),
        "报告不可用",
        404,
    )


@app.post("/v1/submissions/{sid}/open")
def view(sid: str, u=Depends(admin)):
    with db(True) as c:
        row = authorized(c, sid, u)
        c.execute("UPDATE submissions SET opened=1 WHERE id=?", (sid,))
        row["report"] = json.loads(row["report"])
        row["files"] = shared_files(c, row["id"], row["job"])
        # Comparison uses only previously opened, explicitly shared snapshots.
        # Never expose the private session, filenames or the student's round count.
        prior = one(
            c,
            """SELECT p.id, p.report, p.feedback, j.rev FROM submissions p
               JOIN jobs j ON j.id=p.job JOIN submissions current ON current.id=?
               JOIN jobs active ON active.id=current.job
               WHERE p.teacher=? AND p.opened=1 AND j.session=active.session
                 AND p.rowid < current.rowid
               ORDER BY p.rowid DESC LIMIT 1""",
            sid,
            u["id"],
        )
        if prior:
            previous = json.loads(prior.pop("report"))
            prior.update(
                scope=previous["scope"],
                partial=previous["partial"],
                findings=len(previous["findings"]),
            )
        row["previous"] = prior
        row["questions"] = many(
            c,
            "SELECT q.id,q.question,j.state,j.result FROM questions q JOIN jobs j ON j.id=q.id WHERE q.submission=? ORDER BY q.rowid",
            sid,
        )
        for q in row["questions"]:
            q["result"] = json.loads(q["result"]) if q["result"] else None
            q["traces"] = traces(c, q["id"])
        return row


class Answer(Body):
    state: Literal["需补证", "已结案"]
    feedback: str = Field(min_length=1, max_length=2000)


@app.post("/v1/submissions/{sid}/reviews")
def review(sid: str, b: Answer, u=Depends(admin)):
    with db(True) as c:
        row = authorized(c, sid, u)
        require(row["opened"] and row["state"] == "待复核", "此提交已处理或未打开", 409)
        c.execute(
            "UPDATE submissions SET state=?,feedback=? WHERE id=?",
            (b.state, b.feedback, sid),
        )
    return {}


class Ask(Body):
    question: str = Field(min_length=1, max_length=1200)


@app.post("/v1/submissions/{sid}/questions", status_code=202)
def ask(sid: str, b: Ask, u=Depends(admin)):
    with db(True) as c:
        source = authorized(c, sid, u)
        require(source["opened"])
        rev, cfg = frozen(c, source["job"])
        j = job(c, u["id"], "question", cfg, rev)
        c.execute("INSERT INTO questions VALUES (?,?,?)", (j, sid, b.question))
        return {"id": j}


def recipients(c, u):
    return many(
        c,
        "SELECT id,name FROM users WHERE course=? AND role='admin' AND id<>? AND id NOT IN (SELECT user FROM disabled) ORDER BY name",
        u["course"],
        u["id"],
    )


@app.get("/v1/workspace")
def workspace(u=Depends(identity)):
    with db() as c:
        rev, cfg = plan(c, u["course"])
        return dict(
            rev=rev,
            recipients=recipients(c, u),
            options=options(c, u, cfg),
            **labels(cfg),
        )


def labels(cfg):
    return dict(
        model_id=cfg.get("model_id", ""),
        skill_ids=cfg.get("skill_ids")
        or ([cfg["skill_id"]] if cfg.get("skill_id") else []),
        model=cfg.get("model") or "离线复算",
        display=cfg.get("model_name", ""),
        skill=cfg.get("skill_name", "综合审查"),
        mode=cfg["protocol"],
        external=cfg["protocol"] != "offline"
        and not local(endpoint(cfg["protocol"], cfg["url"])),
        scope=cfg.get("scope", "all"),
    )


class Member(Body):
    role: Literal["user", "admin"]
    disabled: bool


@app.patch("/v1/members/{mid}")
def member(mid: str, b: Member, u=Depends(admin)):
    with db(True) as c:
        require(mid != u["id"], "不能修改自己的权限", 409)
        require(
            one(c, "SELECT id FROM users WHERE course=? AND id=?", u["course"], mid)
        )
        if b.disabled or b.role != "admin":
            require(
                not one(
                    c,
                    "SELECT id FROM submissions WHERE teacher=? AND state='待复核'",
                    mid,
                ),
                "该管理员有待复核的报告",
                409,
            )
        c.execute("DELETE FROM resets WHERE user=?", (mid,))
        c.execute(
            "INSERT INTO actions VALUES(?,?,?,?)",
            (u["id"], mid, "停用" if b.disabled else "设置权限 · " + b.role, now()),
        )
        c.execute("UPDATE users SET role=? WHERE id=?", (b.role, mid))
        c.execute(
            "INSERT OR IGNORE INTO disabled VALUES(?)"
            if b.disabled
            else "DELETE FROM disabled WHERE user=?",
            (mid,),
        )
        c.execute("DELETE FROM logins WHERE user=?", (mid,))
    return {}


class Profile(Body):
    name: str = Field(min_length=1, max_length=64)
    source: str = ""
    key: str = Field("", max_length=4096)
    spec: ModelSpec | SkillSpec


def getprofile(c, u, i, kind):
    return require(
        one(
            c,
            "SELECT * FROM profiles WHERE course=? AND id=? AND kind=?",
            u["course"],
            i,
            kind,
        ),
        "配置不存在",
        404,
    )


@app.get("/v1/library")
def library(u=Depends(admin)):
    with db() as c:
        t = one(c, "SELECT active,version,invite FROM courses WHERE id=?", u["course"])
        t["profiles"] = many(
            c,
            """SELECT *,id IN (SELECT id FROM shared_profiles) shared,
            (SELECT count(*) FROM skill_files f WHERE f.profile=profiles.id AND path!='SKILL.md') attachments
            FROM profiles WHERE course=? ORDER BY rowid""",
            u["course"],
        )
        for row in t["profiles"]:
            cfg = json.loads(row.pop("payload"))
            row["has_key"] = bool(cfg.pop("key", ""))
            row["spec"] = cfg
            if row["kind"] == "model":
                row["usage"] = many(
                    c,
                    """
                    select j.kind, count(distinct j.id) jobs,count(*) calls,
                    sum(json_extract(t.payload,'$.input_tokens')) input_tokens,
                    sum(json_extract(t.payload,'$.output_tokens')) output_tokens,
                    max(t.ts) last from traces t join jobs j on j.id=t.job
                    join users u on j.owner=u.id where u.course=? and
                    json_extract(j.config,'$.model_id')=? and json_extract(t.payload,'$.reply_chars')>0
                    group by j.kind""",
                    u["course"],
                    row["id"],
                )
            elif row["attachments"]:
                from .runtime import info

                paths = [
                    x["path"]
                    for x in many(
                        c, "select path from skill_files where profile=?", row["id"]
                    )
                ]
                row["runtime"] = info(paths) | dict(
                    paths=paths,
                    enabled=bool(
                        one(c, "select 1 from enabled_tools where profile=?", row["id"])
                    ),
                )
        t["members"] = many(
            c,
            """SELECT u.id,u.name,u.role,u.id IN (SELECT user FROM disabled) AS disabled,m.created,m.last_login,
        (SELECT count(*) FROM sessions s WHERE s.owner=u.id AND s.id NOT IN (SELECT id FROM removed_sessions)) as sessions,
        (SELECT count(*) from jobs j where j.owner=u.id and j.kind='audit') as audits,
        (SELECT count(*) from jobs j join submissions s on s.job=j.id where j.owner=u.id) as submitted
        FROM users u left join member_info m on m.user=u.id WHERE u.course=? ORDER BY u.name""",
            u["course"],
        )
        t["history"] = many(
            c,
            "SELECT rev,ts,config FROM plans WHERE course=? ORDER BY rev DESC",
            u["course"],
        )
        for h in t["history"]:
            x = json.loads(h.pop("config"))
            h.update(
                labels(x),
                skill_id=x.get("skill_id"),
                limit=x["limit"],
            )
        t["verified"] = [
            r["pair"]
            for r in many(
                c,
                """SELECT DISTINCT json_extract(config,'$.model_id')||':'||json_extract(config,'$.skill_id') AS pair
            FROM jobs j JOIN users u ON j.owner=u.id WHERE u.course=? AND j.kind='test' AND j.state='done' AND json_extract(config,'$.engine_rev')=?""",
                u["course"],
                COMMIT,
            )
        ]
        t["connected"] = [
            r["mid"]
            for r in many(
                c,
                """SELECT DISTINCT json_extract(config,'$.model_id') mid FROM jobs j JOIN users u ON u.id=j.owner WHERE u.course=? AND j.state='done' and j.kind IN ('probe','test')""",
                u["course"],
            )
        ]
        t["actions"] = many(
            c,
            "select a.name actor,b.name subject,x.action,x.ts from actions x join users a on a.id=x.actor join users b on b.id=x.subject where a.course=? order by x.rowid desc limit 30",
            u["course"],
        )
        t["commit"] = COMMIT
        return t


@app.post("/v1/library")
def create_profile(b: Profile, u=Depends(admin)):
    return store_profile(b, u)


@app.put("/v1/library/{pid}")
def update_profile(pid: str, b: Profile, u=Depends(admin)):
    return store_profile(b, u, pid)


def store_profile(b, u, pid=""):
    cfg = b.spec.model_dump()
    with db(True) as c:
        if pid:
            require(not b.source or b.source == pid, "不能借用其他配置的密钥", 422)
            b.source = pid
            kind = "model" if isinstance(b.spec, ModelSpec) else "skill"
            getprofile(c, u, pid, kind)
            ensure_mutable(c, u, pid)
        if isinstance(b.spec, ModelSpec):
            kind = "model"
            require(cfg["limit"] < cfg["context"], "输出上限应低于上下文长度", 422)
            old = (
                json.loads(getprofile(c, u, b.source, kind)["payload"])
                if b.source
                else {}
            )
            require(
                all(32 < ord(i) < 127 for i in b.key), "密钥不能含空格或控制字符", 422
            )
            cfg["key"] = ""
            if cfg["protocol"] != "offline":
                require(cfg["model"], "请填写模型 ID", 422)
                try:
                    final = endpoint(cfg["protocol"], cfg["url"])
                except GatewayError as exc:
                    raise HTTPException(422, str(exc))
                if not local(final):
                    if b.key:
                        cfg["key"] = secret(b.key)
                    elif all(old.get(k) == cfg[k] for k in ("protocol", "url", "auth")):
                        cfg["key"] = old.get("key", "")
                    require(cfg["key"], "请填写密钥，修改接口或鉴权后需要重新输入", 422)
        else:
            kind = "skill"
            require(not cfg["deep"] or cfg["rng"], "深度图形检查需要随机模板检查", 422)
        # Rotate identifiers so a previous connection test cannot authorize a changed endpoint.
        new = profile(c, u["course"], kind, b.name, cfg)
        if kind == "skill" and b.source:
            getprofile(c, u, b.source, "skill")
            c.execute(
                "INSERT INTO skill_files SELECT ?,path,content,mode FROM skill_files WHERE profile=?",
                (new, b.source),
            )
        if pid:
            c.execute("DELETE FROM profiles WHERE id=?", (pid,))
        return {"id": new}


class Pair(Version):
    model_id: str
    skill_id: str


def combine(c, u, b):
    t = one(c, "SELECT * FROM courses WHERE id=?", u["course"])
    require(t["version"] == b.version, "配置已更新，请重新打开设置", 409)
    model = getprofile(c, u, b.model_id, "model")
    skill = getprofile(c, u, b.skill_id, "skill")
    cfg = (
        json.loads(model["payload"])
        | json.loads(skill["payload"])
        | dict(
            model_name=model["name"],
            model_id=model["id"],
            skill_name=skill["name"],
            skill_id=skill["id"],
            engine_rev=COMMIT,
        )
    )
    require_runnable(c, cfg)
    return t, cfg


def require_runnable(c, cfg):
    for pid in cfg.get("skill_ids") or [cfg.get("skill_id")]:
        if one(
            c,
            """select 1 from skill_files where profile=? and
            path in ('scripts/audit.py','scripts/check.py')""",
            pid,
        ):
            require(
                one(c, "select 1 from enabled_tools where profile=?", pid),
                "此 Skill 的脚本尚未启用，请管理员在 Skill 库完成自检并启用。",
                409,
            )


@app.post("/v1/library/test", status_code=202)
def test_pair(b: Pair, u=Depends(admin)):
    with db(True) as c:
        _, cfg = combine(c, u, b)
        return {"id": job(c, u["id"], "test", cfg, b.version)}


@app.post("/v1/library/activate")
def activate(b: Pair, u=Depends(admin)):
    with db(True) as c:
        t, cfg = combine(c, u, b)
        require(
            one(
                c,
                "SELECT 1 FROM jobs j JOIN users a ON j.owner=a.id WHERE a.course=? AND j.kind='test' AND j.config=? AND j.state='done'",
                u["course"],
                dump(cfg),
            )
            or one(
                c,
                """select 1 from jobs j join users a on a.id=j.owner where a.course=? and j.state='done' and j.kind in ('probe','test') and json_extract(j.config,'$.model_id')=?""",
                u["course"],
                b.model_id,
            ),
            "请先测试所选模型的连接",
            409,
        )
        rev = t["active"] + 1
        c.execute(
            "INSERT INTO plans VALUES(?,?,?,?)", (u["course"], rev, dump(cfg), now())
        )
        c.execute(
            "UPDATE courses SET active=?,version=version+1,draft=? WHERE id=?",
            (rev, dump(cfg), u["course"]),
        )
        c.execute(
            "INSERT INTO actions VALUES(?,?,?,?)",
            (
                u["id"],
                u["id"],
                "启用 V"
                + str(rev)
                + " · "
                + cfg["model_name"]
                + " / "
                + cfg["skill_name"],
                now(),
            ),
        )
        return {"rev": rev}


def frozen(c, j):
    row = one(c, "SELECT rev,config FROM jobs WHERE id=?", j)
    return row["rev"], json.loads(row["config"])


def details(c, j):
    from .depth import progress

    a = one(c, "SELECT plan FROM agents WHERE job=?", j)
    turns = many(
        c,
        "SELECT q.id,q.question,w.state,w.result,(SELECT note FROM events WHERE job=q.id ORDER BY seq DESC LIMIT 1) AS note FROM chats q JOIN jobs w ON q.id=w.id WHERE q.run=? ORDER BY q.rowid",
        j,
    )
    for m in turns:
        m.update(labels(frozen(c, m["id"])[1]))
        m["result"] = json.loads(m["result"]) if m["state"] == "done" else None
        m["traces"] = traces(c, m["id"])
    return dict(
        progress=progress(c, j),
        plan=json.loads(a["plan"]) if a else None,
        grants=one(
            c,
            "SELECT pdf,data FROM access_files f JOIN submissions s ON s.id=f.submission WHERE s.job=?",
            j,
        ),
        artifacts=many(
            c,
            "select name,length(data) bytes,digest from artifacts where job=? order by name",
            j,
        ),
        traces=traces(c, j),
        messages=turns,
        events=many(c, "SELECT status,note,ts FROM events WHERE job=? ORDER BY seq", j),
        **labels(frozen(c, j)[1]),
    )


class Action(Body):
    action: Literal["confirm", "revise", "answer", "pause", "resume", "rebuild"]
    goal: str = Field("", max_length=1200)
    focus: Literal["all", "average", "statistic"] | None = None
    basis: Literal["", "equal", "weighted", "unknown"] = ""
    weights: list[float] = Field(default_factory=list, max_length=256)


@app.post("/v1/runs/{j}/action")
def action(j: str, b: Action, u=Depends(identity)):
    import math

    with db(True) as c:
        r = own(c, j, u)
        row = require(
            one(c, "SELECT plan FROM agents WHERE job=?", j), "旧版报告仅支持追问", 409
        )
        a = json.loads(row["plan"])
        state = r["state"]
        if b.action == "rebuild":
            require(
                state == "done"
                and a.get("depth")
                and json.loads(r["result"]).get("packages"),
                "仅支持带 Skill 包的全文报告",
                409,
            )
            require(
                not one(c, "select 1 from submissions where job=?", j),
                "已提交的报告不能重写",
                409,
            )
            cfg = frozen(c, j)[1]
            allowed = {p["id"] for p in options(c, u, plan(c, u["course"])[1])}
            require(
                cfg.get("model_id") in allowed
                and set(cfg.get("skill_ids") or [cfg.get("skill_id")]) <= allowed
            )
            require_runnable(c, cfg)
            require_capacity(c, u)
            # Keep the previous revision available until the replacement has been generated.
            c.execute("delete from reads where job=? and kind='汇总'", (j,))
            c.execute("delete from request_cache where job=? and outcome='done' and (stage like '汇总%' or stage like '报告%' or stage like '规则核对%' or stage like '补核规则%')",(j,))
            c.execute(
                "update artifacts set name='previous-'||?||'/'||name where job=? and instr(name,'/')=0",
                (uid()[:8], j),
            )
            a.pop("pause", None)
            state, note = "queued", "复用已核读内容，重新汇总报告和规则依据"
        elif b.action == "pause":
            require(
                state
                in (
                    "queued",
                    "planned",
                    "clarify",
                    "audit",
                    "running",
                    "planning",
                    "deep",
                ),
                "当前阶段无法暂停",
                409,
            )
            if state in ("audit", "running", "planning", "deep"):
                a["pause"] = True
                note = "将在本步骤结束后暂停"
            else:
                a["resume"] = state
                state, note = "paused", "已暂停"
        elif b.action == "resume":
            require(state == "paused", "当前未暂停", 409)
            state, note = a.pop("resume", "queued"), "已继续"
        elif b.action == "answer":
            require(state == "clarify" and b.basis, "请确认计算口径", 409)
            if b.basis == "weighted":
                require(
                    len(b.weights) == a.get("n", 0) > 0
                    and all(math.isfinite(x) and 0 <= x < 1e12 for x in b.weights)
                    and sum(b.weights) > 0,
                    "请按列填写非负权重，合计需大于零",
                    422,
                )
            a.update(
                basis=b.basis,
                weights=b.weights if b.basis == "weighted" else [],
                stage="explain",
            )
            state, note = "queued", "已记录口径，继续核对证据"
        else:
            require(state == "planned", "计划已变化，请刷新", 409)
            if b.action == "revise":
                require(
                    not a.get("depth") or b.focus in (None, "all"),
                    "全文模式须保留全部范围",
                    422,
                )
                scope = frozen(c, j)[1].get("scope", "all")
                require(
                    not b.focus or scope == "all" or b.focus == scope,
                    "超出当前 Skill 的范围",
                    422,
                )
                a["history"].append(dict(goal=a["goal"], steps=a["steps"]))
                a.update(
                    goal=b.goal or a["goal"],
                    focus=b.focus or scope,
                    explicit=bool(b.focus),
                    stage="plan",
                )
                state, note = "queued", "正在调整计划"
            else:
                a["stage"] = "execute"
                state, note = "queued", "计划已确认"
        c.execute("UPDATE agents SET plan=? WHERE job=?", (dump(a), j))
        event(c, j, state, note)
    return {}


class Follow(Ask):
    model_id: str = ""
    skill_ids: list[str] = Field(default_factory=list, max_length=8)
    revision: int | None = None


@app.post("/v1/sessions/{sid}/messages", status_code=202)
def message(sid: str, b: Follow, u=Depends(identity)):
    """Ask a question before uploading materials, without creating an audit."""
    with db(True) as c:
        session = valid_session(c, sid, u)
        require(not session["archived"], "请先恢复会话", 409)
        require(
            not one(
                c,
                """SELECT 1 FROM jobs WHERE session=? AND kind='message'
                   AND state NOT IN ('done','failed','cancelled')""",
                sid,
            ),
            "上一条仍在回答",
            409,
        )
        require_capacity(c, u)
        rev, cfg = plan(c, u["course"])
        require(b.revision is None or b.revision == rev, "配置已更新，请重新选择", 409)
        cfg = chosen(c, u, cfg, b.model_id, b.skill_ids)
        i = job(c, u["id"], "message", cfg | {"message": b.question}, rev, session=sid)
        c.execute(
            """UPDATE sessions SET name=CASE WHEN name='新会话' THEN ? ELSE name END,
               updated=? WHERE id=?""",
            (" ".join(b.question.split())[:40], now(), sid),
        )
        return {"id": i}


@app.post("/v1/runs/{j}/questions", status_code=202)
def follow(j: str, b: Follow, u=Depends(identity)):
    with db(True) as c:
        r = own(c, j, u)
        require(r["kind"] == "audit" and r["state"] == "done", "请等待报告完成", 409)
        require(
            not one(
                c,
                "SELECT 1 FROM chats q JOIN jobs w ON w.id=q.id WHERE q.run=? AND w.state NOT IN ('done','failed','cancelled')",
                j,
            ),
            "上一条仍在回答",
            409,
        )
        rev, cfg = frozen(c, j)
        if b.model_id or b.skill_ids:
            current, base = plan(c, u["course"])
            require(current == b.revision, "配置已更新，请重新选择", 409)
            rev, cfg = current, chosen(c, u, base, b.model_id, b.skill_ids)
        i = job(c, u["id"], "follow", cfg, rev)
        c.execute("INSERT INTO chats VALUES(?,?,?)", (i, j, b.question))
        c.execute(
            "UPDATE sessions SET updated=? WHERE id=(SELECT session FROM jobs WHERE id=?)",
            (now(), j),
        )
        return {"id": i}


def traces(c, j):
    return [
        {"ts": r["ts"], "stage": r["stage"], **json.loads(r["payload"])}
        for r in many(
            c, "SELECT ts,stage,payload FROM traces WHERE job=? ORDER BY id", j
        )
    ]


@app.post("/v1/library/doctor/{pid}", status_code=202)
def check_environment(pid: str, u=Depends(admin)):
    with db(True) as c:
        getprofile(c, u, pid, "skill")
        require(
            one(c, "select 1 from skill_files where profile=?", pid),
            "此 Skill 无附件",
            422,
        )
        return {"id": job(c, u["id"], "doctor", dict(skill_id=pid), 0)}


@app.post("/v1/library/enable/{pid}")
def enable_tools(pid: str, u=Depends(admin), test: str = ""):
    with db(True) as c:
        getprofile(c, u, pid, "skill")
        if test:
            row = require(
                one(
                    c,
                    """select p.version from job_packages p join jobs j on j.id=p.job
              where p.profile=? and j.id=? and j.owner=? and j.kind='doctor' and j.state='done'""",
                    pid,
                    test,
                    u["id"],
                ),
                "需要此版本成功的沙箱自检",
                409,
            )
            c.execute(
                "insert or replace into enabled_tools values(?,?)",
                (pid, row["version"]),
            )
        else:
            c.execute("delete from enabled_tools where profile=?", (pid,))
        c.execute(
            "insert into actions values(?,?,?,?)",
            (u["id"], u["id"], ("启用" if test else "禁用") + "脚本 " + pid[:8], now()),
        )
        return {"enabled": bool(test)}


@app.get("/v1/runs/{j}/receipts")
def download_receipts(j: str, u=Depends(identity)):
    import csv
    import io
    from datetime import datetime, timezone

    with db() as c:
        own(c, j, u)
        rows = traces(c, j)
    merged = {}
    for row in rows:
        if row.get("call_id"):
            item = merged.setdefault(
                row["call_id"],
                dict(start=row["ts"], stage_name=row["stage"].rsplit(" · ", 1)[0]),
            )
            item.update(row)
    buf = io.StringIO()
    writer = csv.writer(buf)
    keys = (
        "profile",
        "stage_name",
        "call_id",
        "protocol",
        "requested",
        "returned",
        "http",
        "request_id",
        "response_id",
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
        "budget",
        "ms",
        "error",
        "prompt_hash",
        "output_hash",
    )
    writer.writerow(["started_utc", "state", *keys])
    for item in merged.values():
        cells = [str(item.get(k, "")) for k in keys]
        state = (
            "error"
            if item.get("error")
            else "success"
            if item.get("reply_chars")
            else "unconfirmed"
        )
        writer.writerow(
            [
                datetime.fromtimestamp(item["start"], timezone.utc).isoformat(),
                state,
                *[
                    "'" + s if s.lstrip().startswith(("+", "-", "@", "=")) else s
                    for s in cells
                ],
            ]
        )
    return Response(
        buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="receipts-' + j[:8] + '.csv"'
        },
    )


def pdf_response(payload):
    from .report_pdf import render_report

    return Response(
        render_report(json.loads(payload)),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="facutality-review.pdf"'},
    )


@app.get("/v1/runs/{j}/report.pdf")
def owner_pdf(j: str, u=Depends(identity)):
    with db() as c:
        row = own(c, j, u)
        require(row["kind"] == "audit" and row["state"] == "done" and row["result"], "审查尚未完成", 409)
    return pdf_response(row["result"])


@app.get("/v1/submissions/{sid}/report.pdf")
def submission_pdf(sid: str, u=Depends(admin)):
    with db() as c:
        row = authorized(c, sid, u)
        require(row["opened"], "请先接收提交", 409)
    return pdf_response(row["report"])


@app.get("/v1/runs/{j}/artifacts")
def download_artifacts(j: str, u=Depends(identity)):
    import io, zipfile

    buf = io.BytesIO()
    with db() as c:
        row = own(c, j, u)
        require(row["kind"] == "audit" and row["state"] == "done", "审查尚未完成", 409)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in c.execute(
                "select name,data from artifacts where job=?", (j,)
            ):
                z.writestr(name, data)
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="review-' + j[:8] + '.zip"',
            "Cache-Control": "private,no-store",
        },
    )


@app.post("/v1/library/probe/{mid}", status_code=202)
def probe(mid: str, u=Depends(admin)):
    with db(True) as c:
        m = getprofile(c, u, mid, "model")
        cfg = json.loads(m["payload"])
        require(cfg["protocol"] != "offline", "离线模式无需模型连接", 422)
        return {"id": job(c, u["id"], "probe", cfg | dict(model_id=mid), 0)}


def member_link(c, mid, u):
    require(
        one(
            c,
            "select id from users where id=? and course=? and role='user' and id not in (select user from disabled)",
            mid,
            u["course"],
        ),
        "仅能为启用的普通用户生成链接",
        409,
    )
    token = secrets.token_urlsafe(36)
    exp = now() + 1800
    c.execute(
        "INSERT OR REPLACE INTO resets VALUES(?,?,?,?)",
        (hashstr(token), mid, exp, u["id"]),
    )
    c.execute(
        "INSERT INTO actions VALUES(?,?,?,?)",
        (u["id"], mid, "生成一次性密码链接", now()),
    )
    return dict(token=token, expires=exp)


class NewUser(Body):
    name: str = Field(min_length=2, max_length=44)


@app.post("/v1/members")
def create_member(b: NewUser, u=Depends(admin)):
    with db(True) as c:
        require(
            not one(c, "select 1 from users where name=?", b.name),
            "此用户名已注册",
            409,
        )
        adduser(c, b.name, secrets.token_urlsafe(40), "user", u["course"])
        return member_link(
            c, one(c, "select id from users where name=?", b.name)["id"], u
        )


@app.post("/v1/members/{mid}/reset")
def reset_member(mid: str, u=Depends(admin)):
    with db(True) as c:
        return member_link(c, mid, u)


class NewPassword(Body):
    token: str = Field(min_length=32, max_length=100)
    password: str = Field(min_length=12, max_length=160)


@app.post("/v1/reset")
def use_reset(b: NewPassword):
    with db(True) as c:
        entry = require(
            one(
                c,
                """select r.user from resets r join users u on u.id=r.user join users a on a.id=r.issuer
             where digest=? and expires>? and u.role='user' and a.role='admin' and a.course=u.course
             and not exists(select 1 from disabled d where d.user in (u.id,a.id))""",
                hashstr(b.token),
                now(),
            ),
            "链接已失效，请申请新链接",
            400,
        )
        mid = entry["user"]
        c.execute("UPDATE users SET pw=? WHERE id=?", (password(b.password), mid))
        c.execute("DELETE FROM logins WHERE user=?", (mid,))
        c.execute("DELETE FROM resets WHERE user=?", (mid,))
        c.execute(
            "INSERT INTO actions VALUES(?,?,?,?)", (mid, mid, "完成密码重置", now())
        )
        return {}


def manifest(c, j):
    return json.loads(one(c, "SELECT files FROM jobs WHERE id=?", j)["files"])


def shared_files(c, sid, j):
    grant = one(c, "SELECT * FROM access_files WHERE submission=?", sid)
    if not grant:
        return []
    return [
        dict(alias=f["alias"], sha256=f["sha256"])
        for f in manifest(c, j)
        if grant["pdf" if f["alias"].endswith(".pdf") else "data"]
    ]


class Grant(Body):
    pdf: bool = False
    data: bool = False


@app.post("/v1/submissions/{sid}/grant")
def grant(sid: str, b: Grant, u=Depends(identity)):
    with db(True) as c:
        require(
            one(
                c,
                "select 1 from submissions s join jobs j on s.job=j.id where s.id=? and j.owner=? and j.session not in (select id from removed_sessions)",
                sid,
                u["id"],
            )
        )
        c.execute(
            "INSERT INTO access_files VALUES(?,?,?) ON CONFLICT(submission) DO UPDATE SET pdf=max(pdf,excluded.pdf),data=max(data,excluded.data)",
            (sid, b.pdf, b.data),
        )
        return {}


def access(c, j, alias, u, sid):
    if sid:
        require(u["role"] == "admin")
        s = authorized(c, sid, u)
        require(s["opened"] and s["job"] == j)
        files = shared_files(c, sid, j)
    else:
        own(c, j, u)
        files = manifest(c, j)
    return require(
        next((f for f in files if f["alias"] == alias), None), "文件不存在或未授权", 404
    )


@app.get("/v1/papers/{j}/{alias}")
def original(j: str, alias: str, submission: str = "", u=Depends(identity)):
    with db() as c:
        f = access(c, j, alias, u, submission)
    path = DATA / "runs" / j / "in" / f["alias"]
    require(path.is_file() and not path.is_symlink(), "原文件不可用", 404)
    with path.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == f["sha256"],
            "原文校验未通过",
            409,
        )
    return FileResponse(
        path,
        media_type="application/pdf"
        if alias.endswith(".pdf")
        else "application/octet-stream",
        filename=alias,
        content_disposition_type="inline" if alias.endswith(".pdf") else "attachment",
        headers={"Cache-Control": "private,no-store"},
    )


class Note(Body):
    page: int = Field(ge=1, le=100000)
    rects: list[tuple[float, float, float, float]] = Field(max_length=100)
    content: str = Field(min_length=1, max_length=1800)


@app.get("/v1/papers/{j}/{alias}/notes")
def notes(j: str, alias: str, submission: str = "", u=Depends(identity)):
    with db() as c:
        access(c, j, alias, u, submission)
        rows = many(
            c,
            """SELECT id,page,rects,content,ts,author=? as mine FROM annotations
        WHERE job=? AND alias=? AND (author=? OR (?='' AND submission IS NOT NULL)) ORDER BY ts""",
            u["id"],
            j,
            alias,
            u["id"],
            submission,
        )
        for x in rows:
            x["rects"] = json.loads(x["rects"])
        return rows


@app.post("/v1/papers/{j}/{alias}/notes")
def annotate(j: str, alias: str, b: Note, submission: str = "", u=Depends(identity)):
    with db(True) as c:
        access(c, j, alias, u, submission)
        require(
            all(all(-0.01 <= v <= 1.01 for v in rect) for rect in b.rects),
            "无效的选区",
            422,
        )
        c.execute(
            "INSERT INTO annotations VALUES(?,?,?,?,?,?,?,?,?)",
            (
                uid(),
                j,
                u["id"],
                submission or None,
                alias,
                b.page,
                dump(b.rects),
                b.content,
                now(),
            ),
        )
    return {}


@app.delete("/v1/notes/{nid}")
def erase(nid: str, u=Depends(identity)):
    with db(True) as c:
        require(
            c.execute(
                "DELETE FROM annotations WHERE id=? AND author=?", (nid, u["id"])
            ).rowcount
        )
    return {}


def ensure_mutable(c, u, pid):
    _, cfg = plan(c, u["course"])
    require(
        pid not in (cfg.get("model_id"), cfg.get("skill_id")),
        "请先切换工作区默认配置",
        409,
    )


class Visibility(Body):
    shared: bool


@app.patch("/v1/library/{pid}/visibility")
def visibility(pid: str, b: Visibility, u=Depends(admin)):
    with db(True) as c:
        p = require(
            one(c, "SELECT * FROM profiles WHERE course=? AND id=?", u["course"], pid),
            "配置不存在",
            404,
        )
        if (
            b.shared
            and p["kind"] == "model"
            and json.loads(p["payload"])["protocol"] != "offline"
        ):
            require(
                one(
                    c,
                    "SELECT 1 FROM jobs j JOIN users u ON u.id=j.owner WHERE u.course=? AND j.kind IN ('test','probe') AND j.state='done' AND json_extract(j.config,'$.model_id')=?",
                    u["course"],
                    pid,
                ),
                "请先测试该 API 的连接",
                409,
            )
        c.execute(
            "INSERT OR IGNORE INTO shared_profiles VALUES(?)"
            if b.shared
            else "DELETE FROM shared_profiles WHERE id=?",
            (pid,),
        )
    return {}


@app.delete("/v1/library/{pid}")
def remove_profile(pid: str, u=Depends(admin)):
    with db(True) as c:
        ensure_mutable(c, u, pid)
        require(
            c.execute(
                "DELETE FROM profiles WHERE id=? AND course=?", (pid, u["course"])
            ).rowcount,
            "配置不存在",
            404,
        )
    return {}


def options(c, u, active):
    """Expose only display fields, never endpoints, prompts, credentials or usage history."""
    items = []
    for row in many(
        c,
        "SELECT * FROM profiles WHERE course=? AND (? OR id IN (?,?) OR id IN (SELECT id FROM shared_profiles)) ORDER BY rowid",
        u["course"],
        u["role"] == "admin",
        active.get("model_id"),
        active.get("skill_id"),
    ):
        item = {k: row[k] for k in ("id", "name", "kind")}
        spec = json.loads(row["payload"])
        if row["kind"] == "model":
            info = labels(spec)
            item.update({k: info[k] for k in ("mode", "external", "model")})
        else:
            item["scope"] = spec.get("scope", "all")
        items.append(item)
    return items


def chosen(c, u, base, mid, ids):
    if not mid and not ids:
        return base
    require(
        len(ids) <= 8 and len(ids) == len(set(ids)), "请选择至多 8 个不同的 Skill", 422
    )
    allowed = {x["id"] for x in options(c, u, base)}

    def read(i, kind):
        require(i in allowed, "该配置不可用，请重新选择", 403)
        p = getprofile(c, u, i, kind)
        return p["name"], json.loads(p["payload"])

    cfg = base.copy()
    if mid:
        name, spec = read(mid, "model")
        # Do not inherit protocol, sampling, or verification options from the default.
        for key in ModelSpec.model_fields:
            cfg.pop(key, None)
        cfg.update({k: v for k, v in spec.items() if k in ModelSpec.model_fields})
        cfg.update(model_id=mid, model_name=name, key=spec.get("key", ""))
    if ids:
        pairs = [read(i, "skill") for i in ids]
        scopes = {s.get("scope", "all") for _, s in pairs}
        require(len(scopes) == 1, "组合 Skill 需要相同审查范围", 422)
        parts = [(n, SkillSpec.model_validate(s).model_dump()) for n, s in pairs]
        cfg.update(parts[0][1])
        cfg.update(
            skill_ids=ids, skill_id=ids[0], skill_name=" + ".join(n for n, _ in parts)
        )
        if len(parts) > 1:
            for field in ("prompt", "format"):
                cfg[field] = "\n\n".join(f"【{n}】\n{s[field]}" for n, s in parts)
            for field in ("images", "rng", "deep"):
                cfg[field] = any(s[field] for _, s in parts)
            cfg["disabled_tools"] = sorted(
                {t for _, s in parts for t in s["disabled_tools"]}
            )
            cfg["rounds"] = max(s["rounds"] for _, s in parts)
    if cfg["protocol"] != "offline":
        require(
            len((cfg["prompt"] + cfg["format"]).encode()) + 2048
            < cfg.get("context", 32768),
            "所选指令超过模型上下文，请精简 Skill 或更换模型",
            422,
        )
    return cfg


class SkillFile(Body):
    name: str = Field(min_length=1, max_length=64)
    spec: SkillSpec


class SkillFiles(Body):
    items: list[SkillFile] = Field(min_length=1, max_length=20)


@app.post("/v1/skills/import")
def import_skills(b: SkillFiles, u=Depends(admin)):
    ids = []
    with db(True) as c:
        for item in b.items:
            require(not item.spec.deep or item.spec.rng, "请先启用随机模板检查", 422)
            ids.append(
                profile(c, u["course"], "skill", item.name, item.spec.model_dump())
            )
    return dict(ids=ids)


class Selection(Body):
    index: int = Field(ge=0, lt=20)
    name: str = Field(min_length=1, max_length=64)


class PackageImport(Body):
    items: list[Selection] = Field(min_length=1, max_length=20)


@app.post("/v1/skills/packages")
def skill_packages(
    files: list[UploadFile] = File(...),
    selection: str = Form(""),
    u=Depends(admin),
):
    """Preview without writing. Re-parse the same files on confirmation, never trust browser paths."""
    require(1 <= len(files) <= 20, "每次最多选择 20 个文件", 422)
    try:
        packages = parse_uploads(files)
        for p in packages:
            require(isinstance(p.name, str), "请检查 Skill 名称", 422)
            p.spec = SkillSpec.model_validate(p.spec).model_dump()
            require(not p.spec["deep"] or p.spec["rng"], "请先启用随机模板检查", 422)
        choices = (
            PackageImport.model_validate_json(selection).items if selection else []
        )
    except ValidationError as e:
        raise HTTPException(422, "请检查名称和审查选项，指令须为 1 至 24000 字") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if not choices:
        return {
            "items": [
                dict(
                    source=p.source,
                    name=p.name,
                    spec=p.spec,
                    attachments=[path for path in p.files if path != "SKILL.md"],
                )
                for p in packages
            ]
        }
    require(
        len({x.index for x in choices}) == len(choices)
        and all(x.index < len(packages) for x in choices),
        "请重新选择 Skill",
        422,
    )
    ids = []
    with db(True) as c:
        for item in choices:
            p = packages[item.index]
            pid = profile(c, u["course"], "skill", item.name, p.spec)
            c.executemany(
                "INSERT INTO skill_files VALUES(?,?,?,?)",
                [(pid, path, data, mode) for path, (data, mode) in p.files.items()],
            )
            ids.append(pid)
    return dict(ids=ids)


class PackageExport(Body):
    ids: list[str] = Field(min_length=1, max_length=20)


@app.post("/v1/skills/export")
def download_skills(b: PackageExport, u=Depends(admin)):
    require(len(set(b.ids)) == len(b.ids), "不能重复选择同一 Skill", 422)
    packages = []
    remaining = LIMIT
    with db() as c:
        c.execute("BEGIN")
        for pid in b.ids:
            row = getprofile(c, u, pid, "skill")
            files = {}
            for path, data, mode in c.execute(
                "SELECT path,content,mode FROM skill_files WHERE profile=?", (pid,)
            ):
                remaining -= len(data)
                require(remaining >= 0, "导出超过 40 MB，请拆分下载", 422)
                files[path] = (data, mode)
            packages.append(Package("", row["name"], json.loads(row["payload"]), files))
    try:
        data = export_zip(packages)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="skills.zip"'},
    )
