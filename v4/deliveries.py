"""Persistent 4.1 expert projections, separate from chat and provider receipts."""

from db import *
import contracts as spec


def load(c, r, agent):
    x = one(c, "select body from deliveries where room=%s and agent=%s", r, agent)
    return json.loads(x["body"]) if x else None


def save(c, r, agent, d, kind, **fields):
    d["rev"] += 1
    summary = spec.card(d)
    ts = now()
    run(
        c,
        "replace into deliveries values(%s,%s,%s,%s,%s,%s)",
        r,
        agent,
        d["rev"],
        dump(summary),
        dump(d),
        ts,
    )
    trace(
        kind,
        room=r,
        agent=agent,
        revision=d["rev"],
        assessed=summary["assessed"],
        gaps=summary["gaps"],
        **fields
    )


def begin(r, p, files):
    with tx() as c:
        d = load(c, r, p["id"])
        if d and d["delivered"]:
            return d
        d = spec.initial(p, files)
        run(c, "delete from delivery_files where room=%s and agent=%s", r, p["id"])
        save(c, r, p["id"], d, "expert.started", planned=len(d["plan"]))
        emit(c, r, "expert.started", p["name"], agent=p["id"])
        return d


def record(r, agent, d, s, line):
    sid = d["skills"].get(s["id"])
    if not sid:
        return
    try:
        event = json.loads(line)
        if not spec.ingest(d, sid, event):
            return
        payload = event["payload"]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        spec.warn(d, s["name"] + " 的事件格式、证据或编号无效")
        trace("check.invalid", room=r, agent=agent, skill=sid)
        return
    if event["type"] in ("check.started", "check.result"):
        i = (
            payload["check"]["check_id"]
            if event["type"] == "check.result"
            else payload["check_id"]
        )
        clock = d.setdefault("timing", {}).setdefault(i, {})
        if event["type"] == "check.started":
            clock.setdefault("started", now())
        else:
            clock["received"] = now()
    with tx() as c:
        if event["type"] == "artifact":
            raw = payload["text"].encode()
            d["artifacts"][payload["id"]]["sha256"] = sha(raw)
            run(
                c,
                "insert into delivery_files values(%s,%s,%s,%s)",
                r,
                agent,
                payload["id"],
                raw,
            )
        save(
            c,
            r,
            agent,
            d,
            event["type"],
            skill=sid,
            check=(
                payload.get("check", {}).get("check_id")
                if event["type"] == "check.result"
                else payload.get("check_id")
            ),
        )


def instructions(d):
    if not d or not d["plan"]:
        return ""
    model = [v for v in d["plan"].values() if v["mode"] == "model"]
    script = [
        dict(id=i, status=x["status"], basis=x["basis"][:160])
        for i, x in d["checks"].items()
    ]
    return (
        """
独立审查的最终答复只输出一个 JSON 对象，不要 Markdown 围栏。所有说明用中文。
{"checks":[{"check_id":"清单中的原始编号","status":"pass","basis":"判断依据或缺失原因","evidence":[{"file_id":"文件原始ID","page":1,"locator":"第1页 摘要","observation":"观察到的事实","quote":"原文中可搜索的短句"}]}],"findings":[],"expert":{"judgment":"needs_review","summary":"160字内专业判断","priority_ids":[],"limitations":["边界"],"next_step":"建议"}}
只对模型清单的每一项给出一条 checks；模型清单为空则 checks 和 findings 均为空数组。脚本结果已入库，不可重复提交。
状态只能是 pass / issue / uncertain / blocked / error / not_applicable。前三者必有真实 evidence。无证据时 blocked 并给出原因。页码从 1 起。quote 必须从原文连续摘录，勿译写。每个 issue 必须在最外层 findings 数组提供 {"id":"唯一英文编号","check_ids":["单一检查编号"],"impact":"high","claim":"事实","action":"建议"}，impact 可取 high/medium/low。其他状态不产生发现。
expert.judgment 只能是 no_issue_found / needs_review / insufficient_evidence。priority_ids 只引用真实发现 id，至多三个。汇总本专家全部 Skill 的工作，保留局限。
材料ID及页数："""
        + dump(d["files"])
        + "\n模型清单："
        + dump(model)
        + "\n脚本记录："
        + dump(script)
        + "\n脚本发现："
        + dump(list(d["findings"].values())[:30])
    )


def deliver(r, p, d, answer):
    spec.finish(d, answer)
    for i in d["checks"]:
        d.setdefault("timing", {}).setdefault(i, {"received": now()})
    note = spec.brief(d)
    with tx() as c:
        save(c, r, p["id"], d, "expert.delivered", warnings=len(d["warnings"]))
        if not p.get("source_id"):
            emit(
                c,
                r,
                "review",
                p["name"],
                note[:1500],
                agent=p["id"],
                phase="independent",
            )
    return note


def summaries(c, r):
    return {
        x["agent"]: dict(**json.loads(x["summary"]), updated=x["updated"])
        for x in rows(
            c, "select agent,summary,updated from deliveries where room=%s", r
        )
    }


def details(d):
    result = []
    for i, p in d["plan"].items():
        v = d["checks"].get(i)
        state = (
            "missing"
            if d["delivered"]
            else ("running" if i in d["started"] else "waiting")
        )
        result.append(
            dict(
                **p,
                timing=d.get("timing", {}).get(i, {}),
                result=v or dict(status=state, evidence=[]),
                findings=[f for f in d["findings"].values() if i in f["check_ids"]]
            )
        )
    return result
