"""Scoped read models for user workspaces and private review history."""

from .core import *


def preview(doc):
    if not isinstance(doc, dict):
        return ""
    return doc.get("text") or " ".join(preview(k) for k in doc.get("content", []))[:180]


def home_data(c, u, q, p):
    items = rows(
        c,
        """select s.*,d.name space,coalesce(a.display_name,a.name) author,a.name login,
    coalesce(m.display_name,m.name) manager,v.created submitted,coalesce(r.at_ms,0) seen,
    (select j.state from jobs j where j.version_id=v.id and j.parent_job is null order by j.created desc limit 1) ai,
    (select j.updated from jobs j where j.version_id=v.id and j.parent_job is null order by j.created desc limit 1) status_at
    from submissions s join domains d on d.id=s.domain join users a on a.id=s.owner
    left join users m on m.domain=s.domain and m.level=1
    join versions v on v.submission=s.id and v.num=s.latest
    left join read_marks r on r.submission=s.id and r.actor=%s where """ + q,
        u["id"],
        *p
    )
    by = {s["id"]: s for s in items}
    for s in items:
        s["activity"] = max(s["updated"], s["status_at"] or 0)
    messages = rows(
        c,
        """select p.id,p.submission,p.kind,p.version,p.body,p.created,coalesce(a.display_name,a.name) author
        from posts p join submissions s on s.id=p.submission join users a on a.id=p.author where """
        + q
        + " order by p.created desc limit 100",
        *p
    )
    if u["level"] < 2:
        messages += rows(
            c,
            """select n.id,n.submission,'internal' kind,s.latest version,n.body,n.created,coalesce(a.display_name,a.name) author from internal_notes n join submissions s on s.id=n.submission join users a on a.id=n.actor where """
            + q
            + " order by n.created desc limit 100",
            *p
        )
        for item in rows(
            c,
            """select s.id,max(n.created) stamp from internal_notes n join submissions s on s.id=n.submission where """
            + q
            + " group by s.id",
            *p
        ):
            if item["id"] in by:
                by[item["id"]]["activity"] = max(
                    by[item["id"]]["activity"], item["stamp"]
                )
    if u["level"] == 2:
        for s in items:
            s.pop("manager", None)
    for m in messages:
        m["body"] = (
            m["body"][:180]
            if m["kind"] == "internal"
            else preview(json.loads(m["body"]))
        )
    return dict(
        me=u,
        items=sorted(items, key=lambda x: (x["activity"], x["id"]), reverse=True),
        messages=sorted(messages, key=lambda m: m["created"], reverse=True),
    )


def jobs(c, i):
    data = rows(
        c,
        """select v.num,j.id,j.state,j.paused,j.error,j.detail,j.created,j.updated,j.config->>'$.model_name' model,
    j.config->>'$.skill_name' skill,j.config->>'$.protocol' protocol,j.config->>'$.model' requested,
    j.profile,j.skill skill_id,exists(select 1 from artifacts where job=j.id) bundle,
    r.coverage,r.card->>'$.mode' mode,r.summary,json_length(r.card,'$.findings') findings,
    (select count(*) from events e where e.job=j.id and json_extract(e.payload,'$.cli_completed')=true) calls,
    (select group_concat(distinct e.payload->>'$.returned') from events e where e.job=j.id) returned,
    (select max(e.payload->>'$.executor') from events e where e.job=j.id) engine
    from jobs j join versions v on v.id=j.version_id left join review_results r on r.job=j.id where v.submission=%s and j.parent_job is null order by v.num desc,j.created desc""",
        i,
    )
    return data


def history(c, j, after):
    raw = one(c, "select card,digest from review_results where job=%s", j)
    notes = rows(
        c,
        "select id,file_id attachment,page,rect,body label from annotations where job=%s order by created",
        j,
    )
    for n in notes:
        n["rects"] = [json.loads(n.pop("rect"))]
    follow = rows(
        c,
        "select id,question,state,created,result,error from jobs where parent_job=%s order by created",
        j,
    )
    for item in follow:
        item["answer"] = json.loads(item.pop("result") or "{}").get("formal")
    events = rows(
        c,
        "select seq,created,stage,payload from events where job=%s and seq>%s order by seq",
        j,
        after,
    )
    allowed = "input_tokens output_tokens cache_read_input_tokens ms requested returned identity call_id http executor cli_version tool tool_exit protocol cli_completed package digest error warnings coverage access".split()
    for e in events:
        payload = json.loads(e.pop("payload"))
        e.update({k: payload[k] for k in allowed if k in payload})
    return dict(
        card=json.loads(raw["card"]) if raw else {},
        digest=raw and raw["digest"],
        annotations=notes,
        follow=follow,
        events=events,
    )
