from resources import *
import deliveries as dl
from fastapi import APIRouter, Response


def locate(path, page, quote):
    import pymupdf

    with pymupdf.open(path) as doc:
        p = doc[page - 1]
        hits = p.search_for(quote)
        # Never guess at repeated occurrences, rotated pages or absent quotes.
        norm = lambda s: re.sub(r"\s+", "", s).casefold()
        if (
            p.rotation
            or not hits
            or len(hits) > 12
            or norm(p.get_text()).count(norm(quote)) != 1
        ):
            return []
        return [
            [
                h.x0 / p.rect.width,
                h.y0 / p.rect.height,
                h.width / p.rect.width,
                h.height / p.rect.height,
            ]
            for h in hits
        ]


def bundle(c, a, v, agent):
    r = a["id"]
    out = io.BytesIO()
    snap = json.loads(a["snap"])
    files = json.loads(a["files"])
    agents = [x for x in snap["experts"] if not agent or x["id"] == agent]
    if agent and not agents:
        row = one(
            c,
            "select j.profile from review_deliveries d join job_actors j on j.job=d.job and j.actor=d.actor where d.room=%s and d.agent=%s",
            r,
            agent,
        )
        if row:
            agents = [json.loads(row["profile"])]
    check(agents)
    report = (
        None
        if agent
        else check(
            one(c, "select * from outputs where room=%s and version=%s", r, v),
            "报告尚未生成",
            404,
        )
    )
    if report:
        files = [x for x in files if x.get("ts", 0) <= report["ts"]]
        for b in rows(
            c,
            "select j.profile from review_deliveries d join job_actors j on j.job=d.job and j.actor=d.actor join jobs k on k.id=j.job join deliveries l on l.room=d.room and l.agent=d.agent where d.room=%s and k.kind in ('insert','supplement') and k.state='done' and l.updated<=%s order by d.ts",
            r,
            report["ts"],
        ):
            agents.append(json.loads(b["profile"]))
    elif agent:
        record = dl.load(c, r, agent)
        if record:
            files = [x for x in files if x["id"] in record["files"]]
    index = {"inputs": files, "experts": [], "scope": "independent", "version": v}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if report:
            z.writestr("report.md", report["body"])
            events = rows(
                c,
                "select seq,kind,actor,body,ts,json_extract(meta,'$.reply_to') reply_to from timeline where room=%s and ts<=%s and kind in ('dispatch','review','speech','route','cross','question','insertion','reply') order by seq",
                r,
                report["ts"],
            )
            z.writestr("discussion.json", dump(events))
        for n, p in enumerate(agents, 1):
            folder = f"expert-{n}/"
            d = dl.load(c, r, p["id"])
            index["experts"].append(
                dict(
                    folder=folder,
                    name=p["name"],
                    skills=[
                        {k: s[k] for k in ("name", "rev", "hash")} for s in p["skills"]
                    ],
                )
            )
            if not d:
                old = one(
                    c,
                    "select body from timeline where room=%s and actor=%s and kind='review' order by seq desc limit 1",
                    r,
                    p["name"],
                )
                if old:
                    z.writestr(folder + "opinion.md", old["body"])
                continue
            check(d["delivered"], "专家尚未交付", 409)
            export = dict(
                version="1.0",
                run_id=r,
                expert_id=p["id"],
                input_ids=list(d["files"]),
                plan=[
                    {k: x[k] for k in ("skill_id", "check_id", "label", "required")}
                    for x in d["plan"].values()
                ],
                checks=list(d["checks"].values()),
                findings=list(d["findings"].values()),
                expert=d["expert"],
                artifacts=list(d["artifacts"].values()),
            )
            z.writestr(
                folder + "monitor.json",
                dump(
                    dict(
                        timing=d.get("timing", {}),
                        warnings=d["warnings"],
                        coverage={
                            k: v
                            for k, v in dl.spec.card(d).items()
                            if isinstance(v, int)
                        },
                        sources={i: p["mode"] for i, p in d["plan"].items()},
                    )
                ),
            )
            z.writestr(folder + "records.json", dump(export))
            lines = [
                "# " + p["name"],
                dl.spec.brief(d),
                "## 独立审查明细" if d["plan"] else "文本意见，覆盖范围未统计。",
            ]
            for x in dl.details(d):
                y = x["result"]
                lines.extend(
                    [
                        "### "
                        + x["skill"]
                        + " · "
                        + x["label"]
                        + " ("
                        + y["status"]
                        + ")",
                        y.get("basis", "无核查记录"),
                    ]
                )
                for f in x["findings"]:
                    lines.append(
                        f["id"]
                        + " · "
                        + f["impact"]
                        + " · "
                        + f["claim"]
                        + " · "
                        + f["action"]
                    )
                for e in y["evidence"]:
                    filename = next(f["name"] for f in files if f["id"] == e["file_id"])
                    lines.append(
                        filename
                        + " · "
                        + e["locator"]
                        + " · "
                        + e["observation"]
                        + "\n\n"
                        + e.get("quote", "")
                    )
            z.writestr(folder + "opinion.md", "\n\n".join(lines))
            for meta in d["artifacts"].values():
                b = check(
                    one(
                        c,
                        "select content from delivery_files where room=%s and agent=%s and id=%s",
                        r,
                        p["id"],
                        meta["id"],
                    ),
                    "附件缺失",
                    409,
                )
                check(sha(b["content"]) == meta["sha256"], "附件校验失败", 409)
                z.writestr(
                    folder + "files/" + meta["id"] + "-" + meta["name"], b["content"]
                )
        # Link an immutable report to the actual artifacts produced for it.
        index["runs"] = []
        for item in rows(
            c, "select id,agent,meta from native_runs where room=%s order by ts", r
        ):
            meta = json.loads(item["meta"])
            if agent and item["agent"] != agent:
                continue
            if not agent and meta.get("report_version") != v:
                continue
            if meta.get("state") not in ("done", "partial"):
                continue
            path = Path("/store/native-runs", item["id"], "all.zip")
            if not path.is_file():
                continue
            name = f"runs/{len(index['runs'])+1:02}.zip"
            z.write(path, name, compress_type=zipfile.ZIP_STORED)
            index["runs"].append(
                dict(
                    actor=meta["actor"],
                    skill=meta["skill"],
                    state=meta["state"],
                    file=name,
                )
            )
        z.writestr("manifest.json", dump(index))
    trace("export", room=r, version=v, experts=len(agents), hash=sha(out.getvalue()))
    name = "expert" if agent else "report-V" + str(v)
    return Response(
        out.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="Factuality-{name}.zip"'
        },
    )


def router(U):
    api = APIRouter(prefix="/api/rooms/{r}")

    @api.get("/checks/{agent}")
    def details(
        r: str, agent: str, offset: int = 0, status: str = "", skill: str = "", u=U
    ):
        with tx() as c:
            room(c, u, r)
            check(not dl.sealed(c,r),"等待独立审查交齐",409)
            d = check(dl.load(c, r, agent))
        items = dl.details(d)
        if skill:
            items = [x for x in items if x["skill_id"] == skill]
        if status == "high":
            items = [
                x for x in items if any(f["impact"] == "high" for f in x["findings"])
            ]
        elif status == "gap":
            items = [
                x
                for x in items
                if x["required"] and x["result"]["status"] not in dl.spec.ASSESSED
            ]
        elif status:
            items = [x for x in items if x["result"]["status"] == status]
        require(offset >= 0)
        trace("checks.read", room=r, agent=agent, count=len(items), revision=d["rev"])
        return dict(
            items=items[offset : offset + 12],
            total=len(items),
            skills={x["skill_id"]: x["skill"] for x in d["plan"].values()},
            legacy=d["legacy"],
            artifacts=list(d["artifacts"].values()),
            rev=d["rev"],
        )

    @api.get("/anchor/{agent}/{item}/{idx}")
    def anchor(r: str, agent: str, item: str, idx: int, u=U):
        with tx() as c:
            a = room(c, u, r)
            check(not dl.sealed(c,r),"等待独立审查交齐",409)
            d = check(dl.load(c, r, agent))
        ev = check(d["checks"].get(item))["evidence"]
        check(0 <= idx < len(ev))
        e = ev[idx]
        f = check(
            next((x for x in json.loads(a["files"]) if x["id"] == e["file_id"]), None)
        )
        page = check(e.get("page"), "未提供可定位的页码", 422)
        rects = []
        snippet = ""
        if f["name"].lower().endswith(".pdf"):
            if e.get("quote"):
                rects = locate(
                    Path("/store", r + "-" + f["id"] + ".pdf"), page, e["quote"]
                )
        else:
            txt = Path("/store", r + "-" + f["id"] + ".txtdata").read_text()
            parts = re.split(r"【第\d+页/段】\n", txt)
            snippet = parts[page][:131072]
        trace("anchor", room=r, agent=agent, page=page, rects=len(rects))
        return dict(
            file=f["id"],
            page=page,
            rects=rects,
            quote=e.get("quote", ""),
            snippet=snippet,
            id=agent + "-" + item + "-" + str(idx),
            label=e["observation"],
        )

    @api.get("/bundle")
    def download(r: str, version: int = 0, agent: str = "", u=U):
        with tx() as c:
            a = room(c, u, r)
            check(not dl.sealed(c,r),"等待独立审查交齐",409)
            return bundle(c, a, version or a["version"], agent)

    return api
