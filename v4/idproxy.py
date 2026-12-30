"""Proxy only the browser-facing realm and static resources, never the admin console."""

from fastapi import Request, Response
from urllib.parse import urlsplit
import os, httpx, accounts
from urllib.parse import parse_qs


def configure(app):
    if os.getenv("FAC_BUILTIN_IDENTITY") != "1":
        return

    @app.api_route("/identity/{path:path}", methods=["GET", "POST", "HEAD"])
    async def proxy(path: str, req: Request):
        if (
            not path.startswith(("realms/factuality/", "resources/"))
            or any(k in (".", "..") for k in path.split("/"))
            or any(k in path for k in ("\\", "%", "?", "#"))
        ):
            return Response(status_code=404)
        if "registration" in path.lower() or any(
            v == "create" for v in req.query_params.getlist("prompt")
        ):
            return Response(
                "请从 Factuality 登录页使用邀请码注册",
                status_code=403,
                media_type="text/plain",
            )
        if req.method == "POST":
            if len(await req.body()) > 64000:
                return Response(status_code=413)
            if (
                "registration" in path
                or "reset-credentials" in path
                or "required-action" in path
            ):
                form = parse_qs((await req.body()).decode("utf8", "replace"))
                target = (
                    (form.get("email") or form.get("username") or [""])[0]
                    .strip()
                    .lower()
                )
                if target:
                    accounts.throttle("mail:" + target, 4)
                accounts.throttle("auth-flow", 180)
        headers = {
            k: v
            for k, v in req.headers.items()
            if k
            in (
                "accept",
                "accept-language",
                "content-type",
                "origin",
                "user-agent",
                "referer",
            )
        }
        headers["cookie"] = "; ".join(
            p.strip()
            for p in req.headers.get("cookie", "").split(";")
            if p.strip()
            .split("=")[0]
            .startswith(("AUTH_SESSION", "KEYCLOAK_", "KC_", "OAuth_"))
        )
        headers.update(
            {
                "x-forwarded-proto": "https",
                "x-forwarded-port": "443",
                "x-forwarded-host": urlsplit(os.environ["FAC_APP_ORIGIN"]).netloc,
            }
        )
        async with httpx.AsyncClient(timeout=25, trust_env=False) as client:
            res = await client.request(
                req.method,
                "http://keycloak:8080/identity/" + path,
                params=req.query_params.multi_items(),
                headers=headers,
                content=await req.body(),
            )
        response = Response(res.content, status_code=res.status_code)
        for k, v in res.headers.multi_items():
            if k in (
                "set-cookie",
                "content-type",
                "location",
                "content-security-policy",
                "x-frame-options",
                "cache-control",
                "referrer-policy",
                "www-authenticate",
            ):
                response.headers.append(k, v)
        return response
