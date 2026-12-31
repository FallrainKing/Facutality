"""Published Skill runs. A field references validated records, never free-text matches."""

from db import *
import io, re, zipfile
from fastapi import APIRouter
from fastapi.responses import FileResponse
from review_api import locate
from trace_projection import visible_run


def summaries(c, r):
    return [
        visible_run(a["meta"])
        for a in rows(c, "select meta from native_runs where room=%s order by ts", r)
    ]


def valid_boxes(rects):
    return [
        b
        for b in rects
        if isinstance(b, list)
        and len(b) == 4
        and all(type(n) in (float, int) and 0 <= n <= 1 for n in b)
        and min(b[2:]) > 0
        and b[0] + b[2] <= 1.000001
        and b[1] + b[3] <= 1.000001
    ]


def directory(run_id):
    return Path("/store/native-runs", run_id)


def router(U):
    api = APIRouter(prefix="/api/rooms/{r}/native/{rid}")

    def get(r, rid, u):
        with tx() as c:
            a = room(c, u, r)
            import deliveries
            check(not deliveries.sealed(c,r),"等待独立审查交齐",409)
            t = check(
                one(
                    c,
                    "select id,meta,result from native_runs where room=%s and id=%s",
                    r,
                    rid,
                )
            )
        result = json.loads(t["result"])
        return a, visible_run(t["meta"]) | result

    @api.get("")
    def details(r: str, rid: str, u=U):
        _, d = get(r, rid, u)
        return d

    @api.get("/anchor/{eid}")
    def anchor(r: str, rid: str, eid: str, u=U):
        a, d = get(r, rid, u)
        e = check(
            next((e for e in d.get("evidence", []) if e["id"] == eid), None),
            "证据不存在",
            404,
        )
        f = check(
            next(
                (
                    f
                    for f in json.loads(a["files"])
                    if f["id"] == e.get("file_id", d.get("source_id"))
                    and f["hash"] == e["sha256"]
                ),
                None,
            ),
            "材料版本不匹配",
            409,
        )
        page = e["page"]
        require(type(page) == int and 1 <= page <= f["pages"], "页码不可用")
        path = Path("/store", r + "-" + f["id"] + ".pdf")
        check(path.is_file() and sha(path.read_bytes()) == f["hash"], "原件已变更", 409)
        rects = valid_boxes(e.get("rects") or [])
        quote = e.get("quote", "")
        if not rects and quote:
            rects = locate(path, page, quote)
        trace(
            "native.anchor", room=r, run=rid, evidence=eid, page=page, rects=len(rects)
        )
        return dict(
            id=rid + "-" + eid,
            file=f["id"],
            page=page,
            rects=rects,
            label=e.get("label", "原文依据"),
            quote=quote,
            snippet="",
        )

    @api.get("/download/{filename:path}")
    def download(r: str, rid: str, filename: str, u=U):
        a, d = get(r, rid, u)
        check(
            filename in ["all.zip", *d.get("files", [])],
            "没有该文件",
            404,
        )
        p = directory(d["id"]) / filename
        check(
            p.resolve() == p and p.is_relative_to(directory(d["id"])),
            "文件路径无效",
            404,
        )
        check(p.is_file() and not p.is_symlink(), "文件尚未生成", 404)
        trace("native.download", room=r, run=rid, file=filename)
        return FileResponse(
            p,
            media_type="application/octet-stream",
            filename=p.name,
            headers={"Content-Security-Policy": "sandbox; default-src 'none'"},
        )

    return api
