"""CrewAI tools backed by a per-expert workspace.

The broker owns the files. CrewAI owns task execution, tool selection, model
turns and completion. This module has no model client or conversation history.
"""

import asyncio
import base64
import json
import re
import socket
import threading
import zipfile
from collections.abc import Callable
from contextlib import ExitStack
from copy import copy
from pathlib import Path

from crewai.tools import BaseTool
from crewai.tools.base_tool import _never_cache_function
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

import workspace_resume
import seat_memory
from db import dump, emit, now, one, rows, run, sha, trace, tx, uid
from output_api import directory
from output_records import ingest


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: str = Field(
        default="", description="可选的简短中文进度标题，勿含隐私或内部标识。"
    )
    observation: str = Field(
        default="",
        description="可选。简记上一步的证据编号、可见事实和未确认处，不含推理过程。",
    )


class PathInput(Operation):
    path: str = Field(min_length=1, description="工作区内文件路径")


class ListInput(PathInput):
    recursive: bool = True


class ReadInput(PathInput):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=6000, gt=0)


class WriteInput(PathInput):
    text: str
    append: bool = False


class ExecInput(Operation):
    command: str = Field(min_length=1)
    cwd: str = ""
    timeout: int = Field(default=300, gt=0)
    stdin: str = ""


class FetchInput(PathInput):
    url: str = Field(pattern=r"^https://")


class PublicPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(pattern=r"^https://")
    offset: int = Field(default=0, ge=0)


class ViewInput(PathInput):
    revisit: str = Field(default="", description="可选。再次查看时可标注需核实的细节。")
    page: int = Field(default=1, ge=1)


class EntryInput(Operation):
    index: int = Field(ge=1)


_TOOLS = {
    "list": (ListInput, "列出工作区目录及文件大小，默认递归。"),
    "read": (ReadInput, "按字符读取 UTF-8 文本。返回 truncated 时从 next 续读原文件。"),
    "fetch": (
        FetchInput,
        "下载公开 HTTPS 资源到 /work/job 的指定路径。禁止外发私人资料或凭据。",
    ),
    "write": (
        WriteInput,
        "写入或追加 UTF-8 文本。中间文件在 /work/job，全部交付文件放在 /work/output。",
    ),
    "exec": (
        ExecInput,
        "在本任务隔离环境通过 Bash 执行脚本或多行命令。默认目录为首个技能包，否则 /work/job。"
        "原件 /work/input 与技能 /work/skills 只读。可写 /work/job、/tmp 和交付目录 /work/output。"
        "每次使用新进程，文件保留。长输出请重定向到文件，回执有 output_path 时可用 read 续读。",
    ),
    "view": (
        ViewInput,
        "查看图片或 PDF 的指定页，页码从 1 开始。图像随工具结果进入本席历史，可跨页对照。按 evidence_id 匹配图像和回执。",
    ),
    "entry": (
        EntryInput,
        "运行声明了事件入口的旧版 Skill 脚本并记录事件，index 是包序号。",
    ),
}

_TITLES = {
    "list": "查看目录",
    "read": "读取文件",
    "write": "写入文件",
    "fetch": "查阅公开资料",
    "exec": "执行命令",
    "view": "查看图像",
    "entry": "执行技能脚本",
}


class WorkspaceTool(BaseTool):
    """A single CrewAI tool bound at runtime, never serializing its workspace."""

    _invoke: Callable = PrivateAttr()

    def _run(self, **kwargs) -> str:
        # Native and structured CrewAI paths can call _run directly.
        args = self.args_schema.model_validate(kwargs).model_dump()
        return self._invoke(self.name, args)

    async def _arun(self, **kwargs) -> str:
        return await asyncio.to_thread(self._run, **kwargs)


_live = set()
_registry = threading.Lock()


def save_paused(room):
    """Called at a pause gate. Never hold a registry lock during file I/O."""
    with _registry:
        boxes = [box for box in _live if box.r == room]
    for box in boxes:
        box.save_files()


FETCH = """import sys,pathlib,urllib.request as u,hashlib,json
url,path=sys.argv[1:]
assert url.startswith('https://')
p=pathlib.Path(path);p.parent.mkdir(exist_ok=True,parents=True)
with u.urlopen(u.Request(url,headers={'User-Agent':'Factuality/5.0 research'}),timeout=45) as r:
 data=r.read(67108865)
 assert len(data)<=67108864 and r.status==200
 p.write_bytes(data);print(json.dumps(dict(http=r.status,bytes=len(data),sha256=hashlib.sha256(data).hexdigest())))
"""


# Rasterisation runs inside the same disposable filesystem as the input.
VIEW = """import sys,pymupdf as pdf,base64
with pdf.open(sys.argv[1]) as doc:
 page=doc[int(sys.argv[2])-1]
 scale=min(2.0,1500/max(page.rect.width,page.rect.height))
 pix=page.get_pixmap(matrix=pdf.Matrix(scale,scale),colorspace=pdf.csRGB,alpha=False)
 print(base64.b64encode(pix.tobytes('jpg',jpg_quality=88)).decode())
"""


def _store_bytes(w, path, raw):
    for i in range(0, len(raw), 2**20):
        res = w.call(
            "write",
            path=path,
            data=base64.b64encode(raw[i : i + 2**20]).decode(),
            append=i > 0,
        )
        if not res.get("ok"):
            return None
    return path


class Dequeue(Exception):
    """Close the pending socket when paused and rejoin only after resume."""


class Workspace:
    def __init__(self, spec, on_wait=None):
        self.on_wait = on_wait
        self.spec = spec
        self.lock = threading.Lock()

    def exchange(self, value):
        with self.lock:
            self.s.sendall((dump(value) + "\n").encode())
            return json.loads(self.f.readline())

    def call(self, action, **payload):
        return self.exchange(dict(action=action, payload=payload))

    def __enter__(self):
        self.s = socket.socket(socket.AF_UNIX)
        try:
            self.s.settimeout(1800)
            self.s.connect("/store/tools.sock")
            self.f = self.s.makefile("rb")
            self.s.settimeout(120)  # liveness of a single frame, never total queue time
            d = self.exchange(dict(self.spec, admission_events=True))
            while "queued" in d:
                if self.on_wait:
                    self.on_wait(d["queued"])
                d = json.loads(self.f.readline())
            self.s.settimeout(1800)
            if not d["ok"]:
                raise ValueError(d["error"])
            return self
        except BaseException:
            self.s.close()
            if hasattr(self, "f"):
                self.f.close()
            raise

    def __exit__(self, *exc):
        self.f.close()
        self.s.close()

    def chunks(self, path, action="read"):
        off = 0
        while True:
            d = self.call(
                action, path=path, offset=off, encoding="base64", limit=1024 * 1024
            )
            if not d["ok"]:
                raise ValueError(d.get("error", "读取失败"))
            yield d["data"]
            if not d["truncated"]:
                break
            if d["next"] <= off:
                raise ValueError("读取无进展")
            off = d["next"]

    def copy_to(self, other, path):
        for n, data in enumerate(self.chunks(path)):
            if not other.call("write", path=path, data=data, append=bool(n))["ok"]:
                raise ValueError("文件传输失败")


def label(tool, a):
    if tool == "exec":
        command = str(a.get("command", ""))
        scripts = list(
            dict.fromkeys(re.findall(r"(?<![\w-])([\w.-]+\.(?:py|js|sh|R))\b", command))
        )
        return "、".join(scripts)[:160] or "Bash"
    return Path(str(a.get("path", ""))).name[:120]


def read_public(args):
    """Text-only seats have no filesystem. Use the same isolated egress policy."""
    page = PublicPage.model_validate(args)
    path = "/work/job/source"
    with Workspace(dict(online=True, skills=[], inputs=[])) as w:
        result = w.call("exec", command=["python", "-I", "-c", FETCH, page.url, path])
        if not result.get("ok") or result.get("code") != 0:
            return dict(ok=False, error="未能取得公开 HTTPS 资料，请核对网址、站点访问条件或标注未核实。")
        stats = json.loads(result["stdout"])
        text = w.call("read", path=path, offset=page.offset, limit=6000)
        return {**stats, **text}


def _tool_result(workspace, result, budget=24000):
    """Keep a large response accessible without re-running its command."""
    raw = dump(result)
    if len(raw.encode()) <= budget:
        return raw
    if "text" in result:
        # read() offsets count Unicode characters, including supplementary ones.
        text = result["text"][:max(1,budget//6)]
        return dump(
            dict(result, text=text, truncated=True, next=result["offset"] + len(text))
        )
    path = _store_bytes(
        workspace, "/work/job/.receipt-" + uid() + ".json", raw.encode()
    )
    if not path:
        return dump(
            dict(ok=False, error="回执过长且无法保存原始回执，请查看工作区文件。")
        )
    preview = {
        k: result[k]
        for k in (
            "ok",
            "code",
            "timed_out",
            "error",
            "stdout_path", "stderr_path",
            "stdout_bytes",
            "stderr_bytes",
            "entry_dir",
            "event_count",
        )
        if k in result
    }
    for key in ("stdout", "stderr"):
        if key in result:
            preview[key] = result[key][:2000]
    if "files" in result:
        preview["files"] = result["files"][:10]
    return dump(dict(preview, output_path=path, truncated=True))


class Toolbox:
    """Own an isolated expert workspace for the duration of one CrewAI task."""

    def __init__(self, r, job, step, p, files, check_gate, *, trusted=True, entry=None):
        self.entry = entry
        self._resources = ExitStack()
        self.cached = None
        self.workspace = None
        self.scope = ""
        self._views = []
        self._seen_images = set()
        self.resume_turn = 0
        self._peer_turn = 0
        self.restored = []
        self.trusted = trusted
        self.r, self.job, self.step, self.p = r, job, step, p
        self.files, self.gate = files, check_gate
        self.skills = [s for s in p["skills"] if s.get("package")]
        self.aliases = [
            f"{i:02}" + Path(f["name"]).suffix.lower() for i, f in enumerate(files, 1)
        ]
        self.spec = dict(
            skills=[
                {k: s["package"][k] for k in ["sha256", "root"]} for s in self.skills
            ],
            inputs=[
                dict(
                    alias=a, source=r + "-" + f["id"] + Path(a).suffix, sha256=f["hash"]
                )
                for f, a in zip(files, self.aliases)
            ],
            online=True,
        )
        self.lock = threading.RLock()
        self.operation = threading.Lock()
        self.rid = sha(dump([r, job, p["id"], step]))[:24]
        self.meta = dict(
            id=self.rid,
            actor=p["name"],
            phase=step.split("-")[0],
            skill="、".join(s["name"] for s in p["skills"]) or p["name"],
            state="running",
            stage="准备工作区",
            progress=[],
            report_version=0,
        )
        self.data = dict(
            receipts=[],
            files=[],
            fields=[],
            rules=[],
            findings=[],
            evidence=[],
            counts={},
            limitations=[],
            summary="",
            paper={},
            markdown="",
        )

        self.inputs = [
            dict(name=f["name"], path="/work/input/" + alias)
            for f, alias in zip(files, self.aliases)
        ]

    def fork(self, name):
        """Separate tool bindings for a CrewAI coworker in this expert's task."""
        peer = copy(self)
        peer.scope = str(name)[:48]
        peer.resume_turn = self._peer_turn
        peer._views = []
        peer._seen_images = set()
        peer.entry = None
        return peer

    def take_views(self):
        """Consume only this seat's images. Match receipts by id, not batch order."""
        with self.lock:
            images, self._views = self._views, []
            return images

    def recovery_index(self):
        """Compact index into the restored files, never replay a tool request."""
        if not self.resume_turn and not self.restored:
            return None
        actions = [
            (e["tool"], e["status"], e["stage"])
            for e in self.meta["progress"]
            if e.get("tool") and e.get("status") in ("done", "failed")
        ]
        return dict(files=self.restored, operations=len(actions), recent=actions[-48:])

    def available(self):
        names = ["list", "read", "fetch"]
        if self.trusted:
            names += ["write", "exec"]
            if self.p.get("vision"):
                names.append("view")
            if self.entry and any(x.get("script") for x in self.skills):
                names.append("entry")
        return names

    def tools(self):
        result = []
        for name in self.available():
            schema, description = _TOOLS[name]
            if name == "entry":
                ids = [i for i, x in enumerate(self.skills, 1) if x.get("script")]
                description += "可用入口序号 " + dump(ids)
            # A mutable workspace can never safely read another invocation's
            # cache, including a same-named tool used by a different expert.
            tool = WorkspaceTool(
                name=name,
                description=description,
                args_schema=schema,
                cache_function=_never_cache_function,
                keep_across_turns=False,
            )
            tool._invoke = lambda op, args: self.invoke(op, args)
            result.append(tool)
        return result

    def invoke(self, tool, args):
        if tool not in self.available():
            raise ValueError("当前任务未开放此工具")
        # Queue native tools on this one connection. A gate may wait for resume,
        # so it must never hold the lock used to save any of the workspaces.
        with self.operation:
            self.gate()
            return self._invoke(tool, args)

    def _invoke(self, tool, args):
        with self.lock:
            self.meta["workspace_saved"] = False
            observation = args.pop("observation", "").strip()
            stage = args.pop("stage", "").strip() or _TITLES[tool]
            if tool == "view" and stage == _TITLES[tool]:
                stage = "查看原件 · 第 " + str(args.get("page", 1)) + " 页"
            if self.scope:
                stage = self.scope + " · " + stage
            stage = stage[:160]
            action_id = uid()
            fingerprint = sha(dump([tool, self.scope, args]))
            prior = seat_memory.match(self.meta["progress"], stage, fingerprint)
            event = dict(tool=tool, action_id=action_id)
            self.record(stage, **event)
            try:
                result = self.action(self.workspace, tool, args, self.scope)
                image = result.pop("_view", None)
                if image:
                    self._views.append(image)
                success = bool(result.get("ok") and not result.get("code"))
                result["ok"] = success
                budget = getattr(self,"receipt_budget",24000)
                reply = _tool_result(self.workspace, result, budget)
                if observation:
                    # Keep the agent's short evidence note in CrewAI's text
                    # history, separate from workspace output and tool logs.
                    reply = dump(dict(json.loads(reply), observation=observation))
            except Exception:
                self.record(stage, "failed", "工具通信失败", **event)
                raise
            if result.get("reused"):
                stage = "复用已查看的图像 · 第 " + str(result["page"]) + " 页"
            if tool == "fetch":
                stage = "已获取公开资料" if success else "获取公开资料失败"
            if success:
                value = json.loads(reply)
                event["fingerprint"] = fingerprint
                if value.get("output_path"):
                    event["output_path"] = value["output_path"]
                if prior:
                    event["similar"] = True
                    value["prior_action"] = dict(stage=prior["stage"], output_path=prior.get("output_path"),
                        hint="本席有相同请求或同名操作。此次照常执行。请沿用有效证据，只补新差异或未解决项，及时保存进度。")
                    reply = dump(value)
            self.record(stage, "done" if success else "failed", **event)
            return reply

    def save_files(self):
        with self.lock:
            if (
                self.workspace is None
                or self.meta["state"] != "running"
                or self.meta.get("workspace_saved")
            ):
                return
            try:
                count = workspace_resume.save(self.workspace, self.rid)
            except Exception as error:
                self.meta["workspace_saved"] = False
                trace(
                    "workspace.save.error",
                    room=self.r,
                    run_id=self.rid,
                    error=type(error).__name__,
                )
                self.record("保存工作文件失败，请保留当前服务进程", "failed")
                return
            self.meta["workspace_saved"] = True
            trace("workspace.saved", room=self.r, run_id=self.rid, files=count)
            self.record(f"已保存工作文件 {count} 个", "done")

    def record(self, stage, status="started", detail="", state=None, **event):
        with self.lock:
            if state:
                self.meta["state"] = state
            self.meta["stage"] = stage[:180]
            self.meta["progress"].append(
                dict(
                    stage=stage[:180],
                    status=status,
                    detail=detail[:180],
                    ts=now(),
                    **event,
                )
            )
            with tx() as c:
                run(
                    c,
                    "insert into native_runs values(%s,%s,%s,%s,%s,%s,%s,%s) on duplicate key update meta=values(meta),result=values(result)",
                    self.rid,
                    self.r,
                    self.job,
                    self.p["id"],
                    sha(self.step)[:24],
                    dump(self.meta),
                    dump(self.data),
                    now(),
                )
                emit(
                    c,
                    self.r,
                    "native.progress",
                    self.p["name"],
                    stage[:180],
                    run_id=self.rid,
                    status=status,
                    **{k:v for k,v in event.items() if k not in ("output_path","fingerprint")},
                )

    def receipt(self, tool, ok, **kw):
        item = dict(tool=tool, status="done" if ok else "failed", **kw)
        trace(
            "native.tool",
            room=self.r,
            run_id=self.rid,
            **{k: v for k, v in item.items() if k not in ["detail", "session"]},
        )
        with self.lock:
            self.data["receipts"].append(dict(ts=now(), **item))

    def action(self, w, tool, args, scope):
        start = now()
        try:
            if not self.trusted and tool not in ("list", "read", "fetch"):
                raise ValueError("当前账号未开放脚本运行")
            if tool == "view":
                page = args.get("page", 1)
                if not self.p.get("vision") or type(page) != int or page < 1:
                    raise ValueError("此连接不支持图片或页码无效")
                result = w.call(
                    "exec",
                    command=["python", "-I", "-c", VIEW, str(args["path"]), str(page)],
                    max_output=1024 * 1024,
                )
                if result.get("code") != 0 or result.get("truncated"):
                    raise ValueError("渲染失败，请提供可读的单页或缩略图")
                jpeg = base64.b64decode(result["stdout"].strip(), validate=True)
                if not jpeg.startswith(b"\xff\xd8"):
                    raise ValueError("渲染无效")
                # Stable for an identical repeat so CrewAI can still recognize
                # duplicate tool calls. Separate tasks, seats and edits differ.
                digest = sha(jpeg)
                evidence_id = "img-" + sha(
                    dump([self.rid, scope, args["path"], page, digest])
                )[:12]
                name = label(tool, args)
                source = dict(evidence_id=evidence_id, name=name, page=page)
                # Never infer evidence from a page number. Only suppress identical
                # pixels already sent during this seat's current synthesis step.
                synthesis = self.step == "summary" or self.step.startswith("amend-")
                reused = not getattr(self,"native_media",False) and synthesis and evidence_id in self._seen_images and not args.get("revisit", "").strip()
                self._seen_images.add(evidence_id)
                self.receipt(
                    tool, True, session=scope, detail=name, evidence_id=evidence_id, reused=reused,
                    page=page, bytes=len(jpeg), result_hash=digest
                )
                if reused:
                    return dict(ok=True, **source, reused=True,
                                hint="本次汇总已提供相同图片，本轮未重发。请复用已有证据完成报告，"
                                     "若确有待核实的新问题，在 revisit 写明具体核查点即可重看。")
                return dict(
                    ok=True, **source, _view=dict(source, jpeg=jpeg),
                    hint="图像已随回执提供。可用 observation 简记证据编号、"
                    "可核实的观察和未确认处，勿记录推理过程。长期引用可用 write 保存到 /work/job。",
                )
            if tool == "entry" and not scope and self.entry:
                out = self.entry(w, args["index"])
            elif tool == "fetch":
                out = w.call(
                    "exec",
                    command=["python", "-I", "-c", FETCH, args["url"], args["path"]],
                )
            elif tool in ("exec", "read", "write", "list"):
                out = w.call(tool, **args)
            else:
                return dict(ok=False, error="不可用的工具 " + tool)
            for log in out.pop("network", []):
                self.receipt(
                    "network",
                    log["status"] == 200,
                    host=log["host"],
                    code=log["status"],
                    bytes=log.get("bytes", 0),
                    session=scope,
                    detail="HTTPS 连接",
                )
            ok = out.get("ok") and not out.get("code", 0)
            attr = dict(
                code=out.get("code"),
                detail=label(tool, args),
                elapsed_ms=now() - start,
                session=scope,
            )
            if tool == "fetch" and ok:
                stats = json.loads(out["stdout"])
                attr.update(
                    bytes=stats["bytes"], sha256=stats["sha256"], code=stats["http"]
                )
            if tool in ("exec", "entry"):
                attr.update(
                    cmd_hash=sha(dump(args.get("command", args.get("index")))),
                    result_hash=sha(out.get("stdout", "")),
                    bytes=out.get("stdout_bytes", 0),
                )
            self.receipt(tool, ok, **attr)
            if tool == "read" and "data" in out:
                out.pop("data")
            return out
        except (KeyError, ValueError, TypeError) as e:
            self.receipt(tool, False, session=scope)
            return dict(ok=False, error=str(e)[:250])

    def harvest(self, w):
        folder = directory(self.rid)
        folder.mkdir(parents=True, exist_ok=True)
        listing = w.call("list", path="/work/output")
        files = []
        for name in listing["files"]:
            file = folder / name
            if (
                file.resolve() != file
                or not file.is_relative_to(folder)
                or name == "all.zip"
            ):
                raise ValueError("输出路径无效")
            file.parent.mkdir(exist_ok=True, parents=True)
            with file.open("wb") as f:
                for b in w.chunks(name, "collect"):
                    f.write(base64.b64decode(b, validate=True))
            if file.stat().st_size != listing["sizes"][name]:
                raise ValueError("收取的文件长度不匹配")
            files.append(name)
        self.data["files"] = files
        try:
            self.data.update(ingest(folder, files, self.files, self.aliases))
        except Exception as e:
            trace("native.index.error", room=self.r, error=type(e).__name__)
            self.data["limitations"].append("结构化索引失败，已保留原文件。")
        monitor = dict(
            progress=self.meta["progress"],
            receipts=self.data["receipts"],
            skills=self.spec["skills"],
            inputs=[
                {k: x[k] for k in ("alias", "sha256")} for x in self.spec["inputs"]
            ],
        )
        with zipfile.ZipFile(folder / "all.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for item in files:
                z.write(folder / item, item)
            prefix = "factuality/"
            while any(item.startswith(prefix) for item in files):
                prefix = "_" + prefix
            z.writestr(prefix + "monitor.json", dump(monitor))
            z.writestr(
                prefix + "index.json",
                dump({k: self.data[k] for k in ("fields", "counts", "evidence")}),
            )

    def __enter__(self):
        with tx() as c:
            old = one(c, "select meta,result from native_runs where id=%s", self.rid)
        prior = json.loads(old["meta"])["state"] if old else None
        if prior in ("done", "partial"):
            self.meta = json.loads(old["meta"])
            self.data = json.loads(old["result"])
            self.cached = self.data["answer"]
            return self

        resuming = prior == "running"
        if prior in ("waiting", "running", "failed"):
            with tx() as c:
                previous = rows(
                    c,
                    "select step,state,json_unquote(json_extract(details,'$.error_type')) error_type "
                    "from calls where room=%s and job=%s and "
                    "(step like %s or step=%s or step like %s)",
                    self.r,
                    self.job,
                    "tool-" + self.rid + "-%",
                    "peer-" + self.rid,
                    "peer-" + self.rid + "-%",
                )
            if any(
                row["state"] not in ("ok", "empty", "not_sent")
                and not (
                    row["state"] == "failed"
                    and row.get("error_type") == "ContextOverflow"
                )
                for row in previous
            ):
                raise ValueError("存在未确认调用，禁止自动重试")
            # A delegated coworker can make more calls than the main expert.
            # Never reuse a model or tool receipt across their two streams.
            for row in previous:
                key = row["step"]
                if key == "peer-" + self.rid:
                    self._peer_turn = max(self._peer_turn, 1)
                elif key.startswith("peer-"):
                    self._peer_turn = max(self._peer_turn, int(key.split("-")[-1]))
                else:
                    self.resume_turn = max(self.resume_turn, int(key.split("-")[-1]))
            resuming |= bool(previous)
            self.meta = json.loads(old["meta"])
            self.data.update(json.loads(old["result"]))
            if resuming and self.meta.get("workspace_saved") is False:
                raise ValueError(
                    "没有可用的最新工作文件存档，已保留旧记录，禁止自动重试"
                )
        self.gate()
        position = None
        def waiting(n):
            nonlocal position
            with tx() as c:
                if one(c, "select status from rooms where id=%s", self.r)["status"] not in ("running", "answering"):
                    raise Dequeue()
            if n != position:
                position = n
                self.record(f"工作区排队 · 第 {n} 位", workspace="queued", position=n)
        try:
            while True:
                self.record("申请工作区", state="running" if resuming else "waiting", workspace="starting")
                try:
                    self.workspace = self._resources.enter_context(Workspace(self.spec, waiting))
                    break
                except Dequeue:
                    position = None
                    self.gate()
            if resuming:
                self.record("恢复已有工作文件", workspace="restoring")
                restored = workspace_resume.restore(self.workspace, self.rid)
                self.restored = restored["paths"]
                self.record(
                    f"恢复工作文件 {restored['files']} 个", "done", state="running"
                )
            self.record("工作区已就绪", "done", state="running", workspace="ready")
            with _registry:
                _live.add(self)
            return self
        except BaseException:
            self._resources.close()
            self.workspace = None
            self.record("工作区恢复失败" if resuming else "工作区创建失败",
                        "failed", state="failed", workspace="failed")
            raise

    def finish(self, answer, state="done"):
        if self.cached is not None:
            return self.cached
        if (
            state not in ("done", "partial")
            or not isinstance(answer, str)
            or not answer.strip()
        ):
            raise ValueError("专家没有有效交付")
        self.harvest(self.workspace)
        self.data["answer"] = answer
        if not self.data["summary"]:
            self.data["summary"] = answer
        self.record(
            "交付完成" if state == "done" else "部分交付，请查看限制",
            state,
            state=state,
        )
        self.cached = answer
        return answer

    def __exit__(self, kind, exc, tb):
        if self.workspace is None:
            return
        with _registry:
            _live.discard(self)
        try:
            if self.cached is None:
                self.save_files()
                try:
                    self.harvest(self.workspace)
                except Exception as error:
                    trace(
                        "native.harvest.error", room=self.r, error=type(error).__name__
                    )
                self.record("执行中断", "failed", state="failed")
                if exc is None:
                    raise RuntimeError("任务结束时缺少专家交付")
        finally:
            with self.lock:
                self._resources.close()
                self.workspace = None
