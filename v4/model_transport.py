"""Never repeat a paid request when its delivery to the provider is uncertain."""
import json
import socket
import time

DNS_ERROR = "模型域名解析失败，请检查域名和服务端 DNS"


def unresolved(exc):
    import httpx
    if not isinstance(exc, httpx.ConnectError):
        return False
    cause = exc
    seen = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, socket.gaierror):
            return True
        cause = cause.__cause__ or cause.__context__
    return False


def send(request, gate, *, grace=60):
    """Only DNS failures before connect may wait for local resolver recovery."""
    import httpx
    until = time.monotonic() + grace
    delay = 1
    while True:
        try:
            return request()
        except httpx.ConnectError as exc:
            if not unresolved(exc) or time.monotonic() + delay >= until:
                raise
            time.sleep(delay)
            delay = min(8, 2 * delay)
            gate()


def unsent(call):
    # The owner can resume only a known pre-send failure. Never infer delivery
    # from a missing receipt alone, or from arbitrary provider text.
    if call["state"] != "unknown" or call["receipt"] or call["tokens"] is not None:
        return False
    details = json.loads(call["details"])
    kind = details.get("error_type")
    if "delivery" in details:
        return (details["delivery"] == "before_http"
                and kind in ("ConnectError", "ConnectTimeout"))
    if kind != "ConnectError":
        return False
    if details.get("error") == DNS_ERROR:
        return True
    # Initial CrewAI gateway used direct httpx, no redirects and zero SDK
    # retries, but didn't record a phase. Limit compatibility to its exact
    # local connection diagnostic. Read, write and response errors stay locked.
    return (details.get("framework") == "CrewAI"
            and bool(details.get("crew_call"))
            and details.get("protocol") in ("chat", "messages", "responses")
            and details.get("error") == "无法连接模型服务，请检查网络、端口和协议")
