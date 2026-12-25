from fastapi import FastAPI, Request
from app.gateway import forward, GatewayError
from .core import tx, one, valid, hashstr, json

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.post("/relay/{job}")
async def relay(job: str, r: Request):
    with tx() as c:
        item = valid(
            one(
                c,
                "SELECT config FROM jobs WHERE id=%s AND ticket=%s AND state='running'",
                job,
                hashstr(r.headers.get("authorization", "")),
            )
        )
    cfg = json.loads(item["config"])
    try:
        return await forward(cfg, None, session=await r.json())
    except GatewayError as e:
        return {"failure": e.code, "hint": str(e)[:256], "meta": getattr(e, "meta", {})}
