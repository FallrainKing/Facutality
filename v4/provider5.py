"""Factuality 5.0: authenticated, metered single-call model transport for CrewAI."""

from resources import *
import asyncio
from contextvars import ContextVar
import httpx
from itertools import count
import logging
import socket
import ssl
import model_transport
from crewai import BaseLLM

logging.getLogger("httpx").setLevel(logging.WARNING)
_compacting = ContextVar("factuality_crewai_summary", default=False)


class Halt(Exception):
    pass


class Fault(Exception):
    pass


class ContextOverflow(Fault):
    pass


class ToolResponse(list):
    """Preserve the provider's visible companion text until CrewAI records the call."""

    def __init__(self, calls, text):
        super().__init__(calls)
        self.caption = text


def connection_error(exc):
    """Return a stable, safe diagnosis, never the URL, response body or key."""
    if isinstance(exc, Fault):
        return str(exc)
    if isinstance(exc, HTTPException):
        return "请检查模型服务地址和协议"
    if isinstance(exc, httpx.ConnectTimeout):
        return "连接模型服务超时，请检查地址、端口和网络"
    if isinstance(exc, httpx.TimeoutException):
        return "等待模型响应超时，请稍后重试"
    root = exc
    for _ in range(8):
        if isinstance(root, socket.gaierror):
            return model_transport.DNS_ERROR
        if isinstance(root, ssl.SSLError):
            return "模型服务 TLS 校验失败，请检查协议、域名和证书"
        if isinstance(root, ConnectionRefusedError):
            return "模型服务拒绝连接，请检查端口及服务状态"
        root = root.__cause__ or root.__context__
        if root is None:
            break
    if isinstance(exc, (httpx.InvalidURL, httpx.UnsupportedProtocol)):
        return "模型地址无效，请检查协议、域名和端口"
    if isinstance(exc, httpx.ConnectError):
        return "无法连接模型服务，请检查网络、端口和协议"
    if isinstance(exc, httpx.LocalProtocolError):
        return "请求格式不正确，请检查 API Key 的格式"
    if isinstance(exc, httpx.TransportError):
        return "模型连接中断，请检查服务或中间代理"
    if isinstance(exc, (KeyError, TypeError, AttributeError, IndexError, ValueError)):
        return "模型响应格式不匹配，请检查接口协议和路径"
    return "模型请求处理失败，请查看执行记录"


def gate(r):
    saved = False
    while True:
        with tx() as c:
            s = one(c, "select status from rooms where id=%s", r)["status"]
        if s == "paused":
            if not saved:
                from agent_tools import save_paused

                save_paused(r)
                saved = True
            time.sleep(0.35)
        elif s not in ["running", "answering"]:
            raise Halt()
        else:
            return


def _compatible_tools(tools):
    """Restore Pydantic defaults lost to CrewAI's strict-tool normalization."""
    compatible = []
    for item in tools or ():
        fn = item["function"]
        params = fn.get("parameters", {})
        properties = params.get("properties", {})
        required = [
            k
            for k in params.get("required", [])
            if "default" not in properties.get(k, {})
        ]
        compatible.append(
            item
            | {
                "function": fn
                | {"parameters": params | {"required": required}, "strict": False}
            }
        )
    return compatible or None


def _complete(d, key, msg, client):
    """Single official SDK request. CrewAI owns tool selection and message history."""
    url = destination(d)
    tools = _compatible_tools(d.get("_tools"))
    sdk_args = dict(
        api_key=key, http_client=client, timeout=client.timeout, max_retries=0
    )
    model = d["model"]
    # Use the pinned CrewAI providers as stateless wire-format converters.
    # Their full call() entry points can auto-switch API families or retry.
    # Neither is appropriate on metered third-party connections.
    if d["protocol"] == "messages":
        from anthropic import Anthropic
        from crewai.llms.providers.anthropic.completion import AnthropicCompletion

        fmt = AnthropicCompletion.model_construct(
            model=model, provider="anthropic", max_tokens=d["limit"], stream=False
        )
        msgs, system = fmt._format_messages_for_anthropic(msg)
        # The pinned formatter only emits tool_use for mixed assistant turns.
        # Restore the accompanying public text before its first tool_use.
        captions = {
            m["tool_calls"][0]["id"]: m["content"]
            for m in msg
            if m.get("role") == "assistant" and m.get("tool_calls")
            and isinstance(m.get("content"), str) and m["content"]
        }
        for m in msgs:
            blocks = m.get("content")
            if m.get("role") == "assistant" and isinstance(blocks, list):
                ref = next((b.get("id") for b in blocks if b.get("type") == "tool_use"), None)
                if ref in captions and not any(b.get("type") == "text" for b in blocks):
                    blocks.insert(0, {"type": "text", "text": captions[ref]})
        params = fmt._prepare_completion_params(msgs, system, tools)
        # Also support providers with a custom versioned Messages route.
        client.event_hooks["request"].append(
            lambda req: setattr(req, "url", httpx.URL(url))
        )
        api = Anthropic(base_url=url.removesuffix("/v1/messages"), **sdk_args)
        return api.messages.with_raw_response.create(**params).http_response

    from openai import OpenAI
    from crewai.llms.providers.openai.completion import OpenAICompletion

    responses = d["protocol"] == "responses"
    suffix = "/responses" if responses else "/chat/completions"
    base = url.removesuffix(suffix)
    api = OpenAI(base_url=base, **sdk_args)
    fmt = OpenAICompletion.model_construct(
        model=model,
        api="responses" if responses else "completions",
        base_url=base,
        max_tokens=None if d.get("auto") else d["limit"],
        store=False,
        stream=False,
    )
    if responses:
        # Existing gateways expect system turns in input, not the optional
        # top-level instructions parameter. Let CrewAI translate tool pairs.
        params = fmt._prepare_responses_params([], tools)
        params["input"] = [part for m in msg for part in fmt._to_responses_input(m)]
        # Optional tool arguments must remain optional on compatible gateways.
        for item in params.get("tools", []):
            item["strict"] = False
        params.update(truncation="disabled", stream=False)
        return api.responses.with_raw_response.create(**params).http_response
    params = fmt._prepare_completion_params(msg)
    if tools:
        params["tools"] = tools
    return api.chat.completions.with_raw_response.create(
        **params, stream=False
    ).http_response


def request(d, key, msg):
    p = d["protocol"]
    enabled = d.get("_tools") or []
    with httpx.Client(
        # httpcore retries TCP/TLS establishment only, before the HTTP request.
        # Keep SDK retries disabled even for transient HTTP and read failures.
        transport=httpx.HTTPTransport(trust_env=False, retries=0 if d.get("_probe") else 3),
        timeout=httpx.Timeout(45 if d.get("_probe") else 900, connect=12),
        trust_env=False,
        follow_redirects=False,
    ) as cl:
        try:
            # Count actual serialized vision inputs without retaining request bodies.
            def inspect_images(req):
                if d.get("_audit"):
                    count=sum(req.content.count(k) for k in (b'"input_image"',b'"type":"image_url"',b'"type":"image"'))
                    trace("pi.wire",**d["_audit"],images=count,body_bytes=len(req.content))
            cl.event_hooks["request"].append(inspect_images)
            res = _complete(d, key, msg, cl)
        except Exception as exc:
            # Never expose SDK messages, as these may contain request details.
            res = getattr(exc, "response", None)
            if not isinstance(res, httpx.Response):
                if isinstance(exc.__cause__, httpx.HTTPError):
                    raise exc.__cause__ from None
                raise
    if res.status_code in (400, 413, 422):
        from crewai.utilities.agent_utils import is_context_length_exceeded

        text = res.text[:4096]
        if is_context_length_exceeded(ValueError(text)) or any(
            t in text.lower()
            for t in ("prompt is too long", "context length limit", "上下文超限")
        ):
            raise ContextOverflow("模型服务拒绝了过长的上下文")
        # Return only fixed diagnoses, never provider text or invalid data.
        for patterns, reason in (
            (
                ("tool_call_id", "tool_use_id", "tool call id", "function_call_output"),
                "上游拒绝工具回执，请检查调用编号与工具协议",
            ),
            (
                (
                    "invalid_function_parameters",
                    "invalid schema",
                    "input_schema",
                    "additionalproperties",
                ),
                "上游不接受当前工具参数结构",
            ),
            (
                ("tool_choice", "tool_calls", "function calling", "tools["),
                "该接口不支持当前工具调用方式",
            ),
            (
                ("max_output_tokens", "max_completion_tokens", "max_tokens"),
                "上游拒绝输出长度参数，请核对模型上限",
            ),
            (
                ("input_image", "image_url", "vision", "image input"),
                "该接口不接受当前图像输入",
            ),
        ):
            if any(pattern in text.lower() for pattern in patterns):
                raise Fault(f"模型 HTTP {res.status_code} {reason}")
    if 300 <= res.status_code < 400:
        raise Fault("模型服务返回重定向，请填写最终接口地址")
    if res.status_code != 200:
        raise Fault(
            "模型 HTTP "
            + str(res.status_code)
            + " "
            + {
                401: "请检查密钥",
                402: "余额不足",
                403: "权限不足",
                404: "接口或模型不存在，请检查路径、协议和模型 ID",
                405: "接口不接受 POST 请求，请检查路径",
                408: "模型请求超时",
                413: "请求内容过大",
                422: "请求参数不兼容，请检查协议和模型 ID",
                429: "限流或额度不足",
                400: "请检查协议、上下文或输出上限",
                502: "上游网关连接失败",
                503: "模型服务暂不可用",
                504: "上游网关超时",
            }.get(res.status_code, "请检查连接")
        )
    try:
        obj = res.json()
    except ValueError:
        raise Fault("模型未返回 JSON，请检查接口路径，测试需支持非流式响应") from None
    if not isinstance(obj, dict) or obj.get("error"):
        raise Fault("模型服务未返回有效结果，请检查模型 ID 和接口协议")
    if p == "responses":
        if obj.get("status") in ["failed", "incomplete"]:
            raise Fault("模型响应不完整")
        text = "\n".join(
            b["text"]
            for o in obj.get("output", [])
            if o.get("type") == "message"
            for b in o.get("content", [])
            if b.get("type") == "output_text"
        )
    elif p == "chat":
        if obj["choices"][0].get("finish_reason") in ("length","content_filter"):
            raise Fault("模型未完整交付")
        # Some chat providers omit content entirely on a tool-only turn.
        text = obj["choices"][0]["message"].get("content")
    else:
        if obj.get("stop_reason") in ("max_tokens","refusal","pause_turn","model_context_window_exceeded"):
            raise Fault("模型未完整交付")
        text = "\n".join(b["text"] for b in obj["content"] if b["type"] == "text")
    text = (text or "").strip()
    if p == "responses":
        calls = [
            dict(id=x["call_id"], name=x["name"], arguments=x["arguments"])
            for x in obj.get("output", [])
            if x.get("type") == "function_call"
        ]
    elif p == "chat":
        calls = obj["choices"][0]["message"].get("tool_calls") or []
    else:
        calls = [x for x in obj["content"] if x.get("type") == "tool_use"]
    ids = [x.get("id") for x in calls]
    if calls and (
        not enabled
        or not all(isinstance(i, str) and i for i in ids)
        or len(set(ids)) != len(ids)
    ):
        raise Fault("模型返回的工具调用未授权或缺少唯一编号")
    if calls:
        previous = {m.get("tool_call_id") for m in msg if m["role"] == "tool"}
        if previous.intersection(ids):
            raise Fault("工具调用编号已经处理，已阻止重复执行")
    if not text and not calls and not obj.get("id"):
        raise Fault("模型未返回文本或请求回执")

    u = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}

    def count(n):
        return n if type(n) is int and 0 <= n < 2**62 else None

    tin = count(u.get("input_tokens", u.get("prompt_tokens")))
    tout = count(u.get("output_tokens", u.get("completion_tokens")))
    total = count(u.get("total_tokens"))
    if total is None and tin is not None and tout is not None:
        total = tin + tout
    return (
        ToolResponse(calls, text) if calls else text,
        str(obj.get("model") or "未返回")[:250],
        total,
        str(obj.get("id") or res.headers.get("x-request-id", ""))[:250],
        dict(
            input=tin,
            output=tout,
            function_calls=len(calls),
            native_tools=len(enabled),
            tool_call_ids=ids,
            tool_names=[x.get("function", x).get("name") for x in calls],
            has_companion_text=bool(calls and text),
        ),
    )


def visual(d, msg, r, files):
    if not files:
        return msg
    require(d.get("vision"), "当前连接不支持图片")
    protocol = d["protocol"]
    parts = []
    for f in files:
        if isinstance(f, dict) and "jpeg" in f:
            raw, mime = f["jpeg"], f.get("mime","image/jpeg")
            # Native tools may finish concurrently. Bind the caption to the
            # pixels here, regardless of the order in which the tools ran.
            parts.append(dict(
                type="input_text" if protocol == "responses" else "text",
                text="图像来源（文件名仅作标识）" + dump(
                    {k: f[k] for k in ("evidence_id", "name", "page")}
                ),
            ))
        elif isinstance(f, bytes):
            raw, mime = f, "image/jpeg"
        else:
            raw = Path(
                "/store", r + "-" + f["id"] + Path(f["name"]).suffix.lower()
            ).read_bytes()
            mime = "image/" + f["image"]
        data = base64.b64encode(raw).decode()
        url = "data:" + mime + ";base64," + data
        if protocol == "responses":
            parts.append(dict(type="input_image", image_url=url))
        elif protocol == "chat":
            parts.append(dict(type="image_url", image_url=dict(url=url)))
        else:
            parts.append(
                dict(
                    type="image", source=dict(type="base64", media_type=mime, data=data)
                )
            )
    return msg + [dict(role="user", content=parts)]


def invoke(
    owner,
    i,
    msg,
    r="",
    job="",
    step="test",
    actor="连接测试",
    rev=None,
    details=None,
    images=None,
    profile=None,
    workspace=None,
    tools=None,
    probe=False,
    with_usage=False,
):
    cid = uid()
    job = job or uid()
    if r:
        gate(r)
    with tx() as c:
        if r:
            governance.spaces.bind_room(c, owner, r)
        elif workspace:
            governance.spaces.bind(c, workspace)
        prev = one(c, "select * from calls where job=%s and step=%s", job, step)
        if prev:
            if prev["state"] == "ok":
                stored = json.loads(prev["details"])
                if stored.get("function_calls"):
                    raise Fault("此步骤已请求工具，禁止重新执行")
                if with_usage:
                    return prev["output"], prev["tokens"], prev["receipt"], stored
                return prev["output"]
            raise Fault("上次请求结果未确认，未自动重复调用")
        if profile:
            governance.authorize(c, owner, profile)
        a = model(c, owner, i)
        check(not rev or rev == a["rev"], "模型版本已变化，请新建会话")
        grant = (
            i
            if one(c, "select id from model_grants where id=%s", i)
            else asset(c, owner, i)["data"].get("grant", "")
        )
        d = a["data"] | dict(_probe=probe)
        if tools:
            d["_tools"] = tools
        if not a.get("cred"):
            raise Fault("尚未保存 API Key，请由连接所有者补充")
        key = cipher.decrypt(a["cred"].encode()).decode()
        size = len(dump(msg).encode()) + len(images or []) * 2048
        if d["limit"] < 256:
            raise Fault("输出空间不足")
        ts = now()
        meta = dict(
            details or {},
            protocol=d["protocol"],
            hash=sha(dump(msg)),
            bytes=size,
            limit=d["limit"],
        )
        if probe:
            meta.update(connection=i, revision=a["rev"])
        run(
            c,
            "insert into calls values(%s,%s,%s,%s,%s,%s,%s,'','sending',NULL,%s,0,'','',%s,%s)",
            cid,
            r,
            owner,
            job,
            step,
            actor,
            d["model"],
            ts,
            dump(meta),
            grant,
        )
        if r:
            emit(
                c,
                r,
                "model.start",
                actor,
                step=step,
                call=cid,
                model=d["model"],
                **meta,
            )
    try:
        if meta.get("framework")=="Pi":
            d["_audit"]=dict(room=r,phase=meta["phase"],turn=meta["turn"],actor=actor)
        inputs = visual(d, msg, r, images)
        ans, actual, tokens, receipt, usage = request(d, key, inputs)
    except Exception as exc:
        error = connection_error(exc)
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            meta["delivery"] = "before_http"
        with tx() as c:
            run(
                c,
                "update calls set state=%s,elapsed=%s,details=%s where id=%s",
                "failed" if isinstance(exc, ContextOverflow) else "unknown",
                now() - ts,
                dump(meta | dict(error=error, error_type=type(exc).__name__)),
                cid,
            )
            if r:
                emit(c, r, "model.error", actor, error, step=step, call=cid)
        if isinstance(exc, (ContextOverflow, Halt)):
            raise
        raise Fault(error) from None
    elapsed = now() - ts
    with tx() as c:
        run(
            c,
            "update calls set state=%s,actual=%s,tokens=%s,elapsed=%s,output=%s,receipt=%s,details=%s where id=%s",
            "ok" if ans else "empty",
            actual,
            tokens,
            elapsed,
            dump(ans) if isinstance(ans, list) else ans,
            receipt,
            dump(meta | usage),
            cid,
        )
        if r:
            emit(
                c,
                r,
                "model.end" if ans else "model.error",
                actor,
                "" if ans else "收到空响应，未执行工具",
                step=step,
                call=cid,
                model=actual,
                request=receipt,
                tokens=tokens,
                elapsed=now() - ts,
                function_calls=usage.get("function_calls", 0),
                native_tools=usage.get("native_tools", 0),
            )
    if not ans:
        raise Fault("未收到有效文本")
    if probe:
        return dict(actual=actual, tokens=tokens, elapsed=elapsed)
    if with_usage:
        return ans, tokens, receipt, usage
    return ans


class Gateway(BaseLLM):
    """CrewAI's metered provider adapter. No tool invocation, memory or turn loop."""

    def __init__(
        self,
        owner,
        room,
        job,
        step,
        profile,
        details,
        images=None,
        *,
        context,
        model_name,
        take_views=None,
        start_turn=0,
    ):
        super().__init__(model=model_name, context_window_size=context, stream=False)
        self._owner = owner
        self._room = room
        self._job = job
        self._step = step
        self._profile = profile
        self._details = details or {}
        self._images = list(images or [])
        self._take_views = take_views
        # CrewAI compacts independent chunks concurrently. Reserve an ordinal
        # once per request and keep it local even across callbacks and awaits.
        self._turns = count(start_turn + 1)
        self._rejected_size = None
        self._pending_caption = None
        self._metered_input = None

    def get_input_tokens_count(self, messages, tools=None, response_model=None):
        # CrewAI estimates compatible-model usage from text length alone. A
        # measured, text-only request still present in the same tool history
        # provides a lower bound without an extra remote counting request.
        estimate = super().get_input_tokens_count(messages, tools, response_model)
        anchor = self._metered_input
        if (anchor and tools and isinstance(messages, list) and not _compacting.get()
                and any(m.get("role") == "tool" and m.get("tool_call_id") == anchor[0]
                        for m in reversed(messages))):
            return max(estimate, anchor[1])
        return estimate

    def complete_tool_message(self, messages):
        """Complete the single tool turn owned by CrewAI, then release the text."""
        pending, self._pending_caption = self._pending_caption, None
        if not pending:
            return
        ids, caption = pending
        for message in reversed(messages):
            if message.get("role") != "assistant":
                continue
            if (not message.get("content") and
                    tuple(tc.get("id") for tc in message.get("tool_calls") or []) == ids):
                message["content"] = caption
            return

    def summarize_messages(self, messages, callbacks, verbose=True):
        # Tag CrewAI's own summary requests for accounting. The framework
        # remains responsible for selecting chunks and replacing messages.
        self._metered_input = None
        token = _compacting.set(True)
        try:
            return super().summarize_messages(messages, callbacks, verbose)
        finally:
            _compacting.reset(token)

    def supports_function_calling(self):
        return True

    def supports_stop_words(self):
        return False

    def supports_multimodal(self):
        return bool(self._profile.get("vision"))

    def call(
        self,
        messages,
        tools=None,
        callbacks=None,
        available_functions=None,
        from_task=None,
        from_agent=None,
        response_model=None,
    ):
        from crewai.events.types.llm_events import LLMCallType
        from crewai.llms.base_llm import llm_call_context
        from crewai.utilities.exceptions.context_window_exceeding_exception import (
            LLMContextLengthExceededError,
        )

        msgs = self._format_messages(messages)
        self._invoke_before_llm_call_hooks(msgs, from_agent=from_agent)
        turn = next(self._turns)
        summary = _compacting.get()
        if self._take_views and tools and not summary:
            self._images.extend(self._take_views())
        # A framework context-summary call after a rejected request does not
        # take ownership of images queued for the agent's next tool turn.
        images = [] if summary else self._images
        step = self._step
        if step.startswith("tool-") or turn > 1:
            step += "-" + str(turn)
        p = self._profile
        with llm_call_context() as crew_id:
            self._emit_call_started_event(
                messages=msgs,
                tools=tools,
                from_task=from_task,
                from_agent=from_agent,
            )
            try:
                info = dict(
                    self._details,
                    image_count=len(images),
                    framework="CrewAI",
                    crew_call=crew_id,
                    turn=turn,
                    context_summary=summary,
                )
                result, tokens, receipt, usage = invoke(
                    self._owner,
                    p["model"],
                    msgs,
                    self._room,
                    self._job,
                    step,
                    p["name"],
                    p["modelRev"],
                    info,
                    images,
                    p,
                    tools=tools,
                    with_usage=True,
                )
            except ContextOverflow as exc:
                self._emit_call_failed_event(str(exc), from_task, from_agent)
                if not summary:
                    # A second explicit provider rejection after the framework
                    # compacted to an equal or larger request is not recoverable
                    # by further compaction of the same fixed prompt.
                    size = len(dump([msgs, tools]).encode()) + len(images) * 2048
                    previous = self._rejected_size
                    self._rejected_size = size
                    if previous is not None and size >= previous:
                        raise Fault(
                            "模型再次拒绝过长的输入，摘要后输入未缩短。请核对上下文配置和固定指令长度。"
                        ) from None
                raise LLMContextLengthExceededError(str(exc)) from None
            except Exception as exc:
                self._emit_call_failed_event(type(exc).__name__, from_task, from_agent)
                raise
            if not summary and tools:
                if isinstance(result, list) and result and usage.get("input") and not images:
                    self._metered_input = (result[-1].get("id"), usage["input"])
            images.clear()
            if not summary:
                self._rejected_size = None
            metrics = dict(
                prompt_tokens=usage.get("input") or 0,
                completion_tokens=usage.get("output") or 0,
                total_tokens=tokens or 0,
            )
            self._track_token_usage_internal(metrics)
            tool_request = isinstance(result, list)
            self._emit_call_completed_event(
                response=result,
                messages=msgs,
                response_id=receipt,
                usage=metrics,
                call_type=LLMCallType.TOOL_CALL
                if tool_request
                else LLMCallType.LLM_CALL,
                from_task=from_task,
                from_agent=from_agent,
            )
            if tool_request:
                if isinstance(result, ToolResponse) and result.caption and not summary:
                    self._pending_caption = (tuple(tc["id"] for tc in result), result.caption)
                return result
            return self._invoke_after_llm_call_hooks(msgs, result, from_agent)

    async def acall(self, *args, **kwargs):
        return await asyncio.to_thread(self.call, *args, **kwargs)
