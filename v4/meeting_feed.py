"""CopilotKit / AG-UI projection of the committed meeting log.

Reading the timeline never submits work. A separate command agent uses the
existing authenticated, idempotent application command handler.
"""
import asyncio
import json
import os
import re
from uuid import uuid4

import httpx
from ag_ui import core as ag
from ag_ui.encoder import EventEncoder
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import ValidationError

from db import check, dump, one, require, room, rows, trace, tx, user

RUNTIME = os.getenv("FAC_COPILOT_ORIGIN", "http://runtime:3900").rstrip("/")
ONGOING = {"running", "paused", "answering"}
TEXT = {"chair.pending", "chair.default", "speech", "dispatch", "review", "route", "cross", "insertion", "reply", "report"}
ENCODER = EventEncoder()
SSE = {"X-Accel-Buffering": "no", "Cache-Control": "no-store"}
MAX_BATCH = 128


def _props(data):
    return data.forwarded_props if isinstance(data.forwarded_props, dict) else {}


def _command(data):
    opts = _props(data).get("action")
    require(isinstance(opts, dict))
    require(opts.get("op") in ("say", "check", "supplement"))
    require(isinstance(opts.get("cmd"), str) and re.fullmatch(r"[a-z0-9-]{20,36}", opts["cmd"]))
    require(len(data.messages) == 1 and data.messages[0].role == "user")
    text = data.messages[0].content
    require(isinstance(text, str) and 0 < len(text.strip()) <= 131072)
    keys = ("op", "target", "connection", "skills", "keep", "cmd", "version")
    return {k: opts[k] for k in keys if k in opts} | {"text": text}


def _fields(c, r, viewer, cursor, version, prior):
    # Authorization is rechecked for every read, including shared sessions.
    room(c, viewer, r, access_only=True)
    head = one(c, "select status,version,owner,updated from rooms where id=%s", r)
    items = rows(c, "select seq,kind,actor,body,meta,ts from timeline "
                 "where room=%s and seq>%s order by seq limit 129", r, cursor)
    more = len(items) > MAX_BATCH
    items = items[:MAX_BATCH]
    owner = head.pop("owner") == viewer["id"]
    for item in items:
        item["meta"] = json.loads(item["meta"])
        if not owner:
            item["meta"].pop("request", None)
    from trace_projection import label_views, visible_run
    if owner:
        label_views(c,r,items)
    head.update(room=r, seq=items[-1]["seq"] if items else cursor, more=more)
    revision = one(c, "select coalesce(sum(rev),0) n from deliveries where room=%s",r)
    head["revision"] = int(revision["n"])
    initial = prior is None
    import deliveries
    sealed = deliveries.sealed(c,r)
    cards_changed = initial or any(e["kind"]=="discussion.open" for e in items) or head["revision"] != prior.get("revision")
    if not (cards_changed or items or head["status"] not in ONGOING):
        return head, items, {}
    delta = {}
    call_ids = sorted({e["meta"]["call"] for e in items if e["meta"].get("call")})
    if call_ids:
        calls = rows(c, "select id,actor,step,model,actual,state,tokens,elapsed,"
                     "receipt,details,ts from calls where room=%s and id in %s order by ts",
                     r, tuple(call_ids))
        for call in calls:
            details = json.loads(call["details"])
            if not owner:
                call.pop("receipt", None)
                details = {k: details.get(k) for k in ("protocol", "input", "output")}
            call["details"] = details
        delta["calls"] = calls
    if cards_changed:
        delta["cards"] = {
            a["agent"]: json.loads(a["summary"]) | {"updated": a["updated"]}
            for a in rows(c, "select agent,summary,updated from deliveries where room=%s", r)
        }
    if initial or any(e["kind"] == "question" for e in items):
        delta["batches"] = rows(c, "select agent id,name,actor from review_deliveries "
                               "where room=%s order by ts", r)
        delta["files"] = json.loads(one(c, "select files from rooms where id=%s", r)["files"])
        if owner:
            ref = one(c, "select connection_id from room_model_selection where room=%s", r)
            if ref:
                delta["connection"] = ref["connection_id"]
    if head["version"] > version:
        delta["reports"] = rows(c, "select version,ts,body from outputs where room=%s "
                                "and version>%s order by version desc", r, version)
    if not sealed and (initial or head["status"] not in ONGOING or any(
            e["kind"] in ("native.progress", "report","discussion.open") for e in items)):
        # The append-only progress history is already in the browser. Only the
        # suffix for each changed expert crosses the wire after reconnect.
        delta["native"] = [visible_run(a["meta"]) for a in rows(
            c, "select meta from native_runs where room=%s order by ts", r)]
    if "cards" in delta:
        delta["cards"]=deliveries.project(delta["cards"],sealed)
    if sealed:
        delta["native"]=[]
    return head, items, delta


def _read(token, r, cursor, version, prior):
    with tx() as c:
        return _fields(c, r, user(c, token), cursor, version, prior)


def _project(head, items, delta, native_counts, steps):
    indexed = []
    for item in items:
        seq, meta, kind, actor = item["seq"], item["meta"], item["kind"], item["actor"]
        message_id = "meeting-" + str(seq)
        label = actor + " · " + str(meta.get("step") or kind)
        timestamp = item["ts"]
        if kind.startswith("model."):
            call = meta.get("call") or label
            label += " · " + str(call)
            if kind == "model.start":
                steps[call] = label
                yield ag.StepStartedEvent(step_name=label, timestamp=timestamp)
            elif kind in ("model.end", "model.error"):
                # A resumed subscriber can see a receipt for a step that
                # began before its cursor. AG-UI lifecycles are per stream.
                if call not in steps:
                    yield ag.StepStartedEvent(step_name=label, metadata={"resumed": True})
                yield ag.StepFinishedEvent(step_name=steps.pop(call, label), timestamp=timestamp)
        if kind == "native.progress" and meta.get("tool") and meta.get("action_id") and meta.get("status") in {"done", "failed"}:
            tool = "tool-" + str(meta["action_id"])
            # A receipt is emitted only when the isolated tool has returned.
            # Never expose arguments, shell commands, outputs, or model keys.
            yield ag.ToolCallStartEvent(tool_call_id=tool, tool_call_name=meta["tool"])
            yield ag.ToolCallArgsEvent(tool_call_id=tool, delta="{}")
            yield ag.ToolCallEndEvent(tool_call_id=tool)
            yield ag.ToolCallResultEvent(tool_call_id=tool, message_id=message_id,
                                         content=dump(dict(actor=actor, ok=meta["status"]=="done")))
        if kind in TEXT and item["body"]:
            yield ag.TextMessageStartEvent(message_id=message_id, role="assistant",
                                            name=actor, timestamp=timestamp)
            text = item["body"]
            for i in range(0, len(text), 1024):
                yield ag.TextMessageContentEvent(message_id=message_id, delta=text[i:i+1024])
            yield ag.TextMessageEndEvent(message_id=message_id)
            item = {**item, "body": "", "messageId": message_id}
        indexed.append(item)
    if not head["more"] and head["status"] not in ONGOING:
        # A stop can detach the UI while a provider request is still in flight.
        for name in steps.values():
            yield ag.StepFinishedEvent(step_name=name, metadata={"detached": True})
        steps.clear()
    for run in delta.get("native", []):
        progress = run.get("progress", [])
        start = native_counts.get(run["id"], 0)
        if start > len(progress):
            start = 0
        native_counts[run["id"]] = len(progress)
        run.update(progress=progress[start:], progressFrom=start)
    if delta.get("reports"):
        yield ag.CustomEvent(name="report.available", value={"version": head["version"]})
    yield ag.StateDeltaEvent(delta=[
        {"op": "replace", "path": "/meeting", "value": head | delta | {"events": indexed}}
    ])


def _counter(x):
    return x if type(x) is int and 0 <= x < 2**53 else 0


async def _subscription(req, r, data):
    props = _props(data)
    cursor, version = _counter(props.get("after")), _counter(props.get("version"))
    counts = props.get("progress") or {}
    counts = {k: _counter(v) for k, v in counts.items()} if isinstance(counts, dict) else {}
    ids = dict(thread_id=data.thread_id, run_id=data.run_id)
    yield ENCODER.encode(ag.RunStartedEvent(**ids))
    yield ENCODER.encode(ag.StateSnapshotEvent(snapshot={"meeting": None}))
    trace("agui.subscribe", room=r, after=cursor)
    previous = None
    heartbeat = 0
    steps = {}
    try:
        while not await req.is_disconnected():
            try:
                head, events, changes = await run_in_threadpool(
                    _read, req.cookies.get("fac4"), r, cursor, version, previous)
            except HTTPException:
                yield ENCODER.encode(ag.RunErrorEvent(message="会话访问权限已变更", code="ACCESS"))
                return
            status = head["status"]
            if head != previous or events or changes:
                for event in _project(head, events, changes, counts, steps):
                    yield ENCODER.encode(event)
                cursor, version, previous = head["seq"], head["version"], head
                heartbeat = 0
            if head["more"]:
                continue
            if status not in ONGOING:
                trace("agui.terminal", room=r, seq=cursor, status=status)
                if status == "failed":
                    yield ENCODER.encode(ag.RunErrorEvent(message="任务执行失败", code="FAILED"))
                else:
                    yield ENCODER.encode(ag.RunFinishedEvent(**ids, result={"status": status}))
                return
            heartbeat += 1
            if heartbeat >= 12:
                yield ": keep-alive\n\n"
                heartbeat = 0
            await asyncio.sleep(1)
    finally:
        trace("agui.detach", room=r, after=cursor)


async def _relay(req, viewer, agent=None, data=None):
    headers = {"x-fac-owner": viewer["id"]}
    endpoint = RUNTIME + "/api/copilotkit/"
    if data is None:
        method, url, payload = "GET", endpoint + "info", None
    else:
        check(agent in ("roundtable", "composer"), "未知智能体", 404)
        props = _props(data)
        rid = props.get("room")
        require(isinstance(rid, str) and re.fullmatch(r"[a-z0-9]{24}", rid))
        with tx() as c:
            room(c, viewer, rid, access_only=True)
        if agent == "composer":
            _command(data)
        headers.update({"x-fac-room": rid, "cookie": "fac4=" + req.cookies["fac4"]})
        if req.headers.get("x-workspace"):
            headers["x-workspace"] = req.headers["x-workspace"]
        # Transport threads are short lived and unique across tabs and users.
        # Histories, browser-defined tools and proxy metadata are never trusted.
        payload = {"threadId": str(uuid4()), "runId": data.run_id,
                   "messages": [data.messages[0].model_dump(mode="json", by_alias=True, exclude_none=True)]
                                if agent == "composer" else [],
                   "state": {}, "context": [], "tools": [],
                   "forwardedProps": {k: props[k] for k in ("after","version","progress","action") if k in props}}
        method, url = "POST", endpoint + "agent/" + agent + "/run"
    client = httpx.AsyncClient(timeout=httpx.Timeout(45, connect=5), trust_env=False)
    try:
        response = await client.send(client.build_request(method, url, headers=headers, json=payload), stream=True)
    except httpx.HTTPError:
        await client.aclose()
        raise HTTPException(503, "会议连接暂不可用") from None
    if response.status_code != 200 or data is None:
        try:
            if response.status_code != 200:
                raise HTTPException(503, "会议连接暂不可用")
            await response.aread()
            return JSONResponse(response.json())
        finally:
            await response.aclose()
            await client.aclose()

    async def chunks():
        try:
            async for chunk in response.aiter_bytes():
                yield chunk
        finally:
            await response.aclose()
            await client.aclose()

    return StreamingResponse(chunks(), media_type="text/event-stream", headers=SSE)


def router(U, command):
    routes = APIRouter()

    @routes.get("/api/copilotkit/info")
    async def info(req: Request, u=U):
        return await _relay(req, u)

    @routes.post("/api/copilotkit/agent/{agent}/run")
    async def runtime(agent: str, data: ag.RunAgentInput, req: Request, u=U):
        return await _relay(req, u, agent, data)

    @routes.post("/api/rooms/{r}/feed")
    async def feed(r: str, payload: dict, req: Request, u=U):
        with tx() as c:
            room(c, u, r, access_only=True)
        try:
            data = ag.RunAgentInput.model_validate(payload)
        except ValidationError:
            raise HTTPException(422, "无效的订阅请求") from None
        return StreamingResponse(_subscription(req, r, data), media_type="text/event-stream", headers=SSE)

    @routes.post("/api/rooms/{r}/command")
    def submit(r: str, data: ag.RunAgentInput, u=U):
        action = _command(data)
        ids = dict(thread_id=data.thread_id, run_id=data.run_id)
        # The application handler enforces owner-only writes, role and model
        # permissions, and exactly-once command IDs for all transports.
        try:
            result = command(r, action, u)
        except HTTPException as exc:
            result = {"ok": False, "message": str(exc.detail)[:240]}
        trace("agui.command", room=r, accepted=bool(result.get("ok")))
        events = (ag.RunStartedEvent(**ids), ag.CustomEvent(name="command.result", value=result),
                  ag.RunFinishedEvent(**ids, result=result))
        return StreamingResponse((ENCODER.encode(e) for e in events),
                                 media_type="text/event-stream", headers=SSE)
    return routes
