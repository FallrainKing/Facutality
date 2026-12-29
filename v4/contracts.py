"""Factuality v1: no domain rules, only scoped, verifiable delivery records."""

import json, re, hashlib
from typing import Literal, Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

ID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
ASSESSED = ("pass", "issue", "uncertain")


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Item(Record):
    check_id: ID
    label: Text = Field(max_length=120)
    required: bool


class Manifest(Record):
    version: Literal["1.0"]
    skill_id: ID
    mode: Literal["model", "script"]
    plan: list[Item] = Field(min_length=1, max_length=200)


def manifest(skill):
    refs = skill.get("refs", {})
    raw = refs.get("factuality.json", refs.get("facutality.json"))
    if "factuality.json" in refs and "facutality.json" in refs:
        legacy = Manifest.model_validate_json(refs["facutality.json"])
        current = Manifest.model_validate_json(raw)
        if legacy != current or json.loads(raw) != json.loads(refs["facutality.json"]):
            raise ValueError(
                "factuality.json 和 facutality.json 内容冲突，请只保留一份清单"
            )
    if raw is None:
        return
    try:
        m = Manifest.model_validate_json(raw)
        ids = [x.check_id for x in m.plan]
        if len(set(ids)) != len(ids) or not all(
            i.startswith(m.skill_id + ".") for i in ids
        ):
            raise ValueError()
        if m.mode == "script" and not skill.get("script"):
            raise ValueError()
        return m
    except ValueError:
        raise ValueError(
            "factuality.json 需提供 1.0 清单、唯一的 skill_id.检查编号及对应入口"
        ) from None


class Evidence(Record):
    file_id: ID
    locator: Text = Field(max_length=180)
    observation: Text
    page: int | None = Field(default=None, ge=1)
    quote: Text | None = None
    artifact_id: ID | None = None


class Check(Record):
    check_id: ID
    status: Literal["pass", "issue", "uncertain", "error", "blocked", "not_applicable"]
    basis: Text
    evidence: list[Evidence] = Field(max_length=10)


class Finding(Record):
    id: ID
    check_ids: list[ID] = Field(min_length=1, max_length=200)
    impact: Literal["high", "medium", "low"]
    claim: Text
    action: Text


class Expert(Record):
    judgment: Literal["no_issue_found", "needs_review", "insufficient_evidence"]
    summary: Text = Field(max_length=160)
    priority_ids: list[ID] = Field(max_length=3)
    limitations: list[Text] = Field(max_length=16)
    next_step: Text


class Artifact(Record):
    id: ID
    name: Annotated[
        str,
        StringConstraints(
            pattern=r"^[\p{L}\p{N}_-][\p{L}\p{N} _.-]{0,100}\.(csv|jsonl|json|txt|md)$"
        ),
    ]
    text: str = Field(min_length=1, max_length=128000)


def initial(p, files):
    plan = {}
    seen = set()
    modes = {}
    for s in p["skills"]:
        m = manifest(s)
        if not m:
            continue
        if m.skill_id in seen:
            raise ValueError("同一专家的 Skill 标识不能重复")
        seen.add(m.skill_id)
        modes[s["id"]] = m.skill_id
        for x in m.plan:
            if x.check_id in plan or len(plan) >= 300:
                raise ValueError("检查编号重复或超过每位专家 300 项")
            plan[x.check_id] = dict(
                **x.model_dump(), skill_id=m.skill_id, skill=s["name"], mode=m.mode
            )
    return dict(
        plan=plan,
        skills=modes,
        files={x["id"]: x["pages"] for x in files},
        checks={},
        findings={},
        artifacts={},
        started={},
        warnings=[],
        events={},
        expert=None,
        delivered=False,
        legacy="",
        rev=0,
    )


def warn(d, msg):
    if len(d["warnings"]) < 10 and msg not in d["warnings"]:
        d["warnings"].append(msg)


def accept(d, raw, findings, source, skill=None):
    c = Check.model_validate(raw)
    i = c.check_id
    p = d["plan"].get(i)
    if (
        not p
        or p["mode"] != source
        or (skill and p["skill_id"] != skill)
        or i in d["checks"]
    ):
        raise ValueError("scope")
    if c.status in ASSESSED and not c.evidence:
        raise ValueError("evidence")
    for e in c.evidence:
        if e.file_id not in d["files"]:
            raise ValueError("file")
        n = re.search(r"第\s*(\d+)\s*页|(?:^|\b)p(?:age)?\.?\s*(\d+)", e.locator, re.I)
        if n:
            v = int(n.group(1) or n.group(2))
            if e.page is not None and e.page != v:
                raise ValueError("page")
            e.page = v
        if e.page is not None and not 1 <= e.page <= d["files"][e.file_id]:
            raise ValueError("page")
        if e.artifact_id and e.artifact_id not in d["artifacts"]:
            raise ValueError("artifact")
    if not isinstance(findings, list) or len(findings) > 12:
        raise ValueError("findings")
    ff = [Finding.model_validate(x) for x in findings]
    if bool(ff) != (c.status == "issue") or len(set(f.id for f in ff)) != len(ff):
        raise ValueError("issue")
    for f in ff:
        if f.check_ids != [i] or f.id in d["findings"]:
            raise ValueError("reference")
    d["checks"][i] = c.model_dump(exclude_none=True)
    d["findings"].update({f.id: f.model_dump() for f in ff})


def ingest(d, sid, event):
    """Only runner-supplied sid may write to that Skill's frozen partition."""
    ident = event["event_id"]
    if not isinstance(ident, str) or not re.fullmatch(r"[\w.-]{1,96}", ident):
        raise ValueError()
    key = sid + "/" + ident
    digest = hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()
    if key in d["events"]:
        if digest != d["events"][key]:
            raise ValueError("conflict")
        return False
    if len(d["events"]) >= 800:
        raise ValueError()
    payload = event["payload"]
    if event["type"] == "check.started":
        i = payload["check_id"]
        p = d["plan"][i]
        if p["mode"] != "script" or p["skill_id"] != sid or i in d["checks"]:
            raise ValueError()
        d["started"][i] = True
    elif event["type"] == "check.result":
        accept(d, payload["check"], payload.get("findings", []), "script", sid)
    elif event["type"] == "artifact":
        a = Artifact.model_validate(payload)
        if (
            not a.id.startswith(sid + ".")
            or a.id in d["artifacts"]
            or len(d["artifacts"]) >= 12
        ):
            raise ValueError()
        d["artifacts"][a.id] = dict(
            id=a.id, name=a.name, bytes=len(a.text.encode()), media_type="text/plain"
        )
    else:
        raise ValueError()
    d["events"][key] = digest
    return True


def finish(d, answer):
    d["delivered"] = True
    if not d["plan"]:
        d["legacy"] = answer
        return
    try:
        data = json.loads(answer[answer.index("{") : answer.rindex("}") + 1])
        ff = data.get("findings", [])
        if not isinstance(ff, list) or len(ff) > 600:
            raise ValueError()
        for no, c in enumerate(data.get("checks", [])):
            if no >= 300:
                raise ValueError()
            try:
                # Some providers mirror the script envelope on every model
                # check. Only normalize the location of the findings array.
                c = dict(c)
                nested = c.pop("findings", [])
                linked = [
                    f
                    for f in ff
                    if isinstance(f, dict) and f.get("check_ids") == [c["check_id"]]
                ]
                if not isinstance(nested, list) or (
                    linked and nested and linked != nested
                ):
                    raise ValueError("conflicting findings")
                accept(d, c, linked or nested, "model")
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                reason = {
                    "file": "材料编号不匹配",
                    "page": "页码冲突或越界",
                    "scope": "检查项未登记或重复",
                    "evidence": "缺少证据",
                }.get(str(exc), "字段或引用无效")
                warn(d, f"模型第 {no + 1} 条检查未通过校验（{reason}）")
        if any(
            not isinstance(f, dict) or d["findings"].get(f.get("id")) != f for f in ff
        ):
            warn(d, "有无效的发现引用")
        e = Expert.model_validate(data["expert"])
        if len(set(e.priority_ids)) != len(e.priority_ids) or any(
            i not in d["findings"] for i in e.priority_ids
        ):
            raise ValueError()
        if d["findings"] and e.judgment == "no_issue_found":
            raise ValueError()
        d["expert"] = e.model_dump()
    except (ValueError, AttributeError, KeyError, TypeError, RecursionError):
        warn(d, "简报格式或引用异常，已保留有效记录")
        if not answer.lstrip().startswith(("{", "```")):
            d["legacy"] = answer


def card(d):
    plan = d["plan"]
    counts = dict(
        applicable=len(plan),
        assessed=0,
        definite=0,
        uncertain=0,
        gaps=0,
        excluded=0,
        missing=0,
    )
    live = []
    for i, p in plan.items():
        s = d["checks"].get(i, {}).get("status")
        if not s:
            counts["missing"] += 1
            if i in d["started"]:
                live.append(p["label"])
        if s == "not_applicable" and not p["required"]:
            counts["excluded"] += 1
            counts["applicable"] -= 1
        elif s in ASSESSED:
            counts["assessed"] += 1
            counts["uncertain"] += int(s == "uncertain")
            counts["definite"] += int(s != "uncertain")
        elif p["required"]:
            counts["gaps"] += 1
    priority = (d["expert"] or {}).get("priority_ids", [])
    issues = sorted(
        d["findings"].values(),
        key=lambda f: (
            ["high", "medium", "low"].index(f["impact"]),
            f["id"] not in priority,
        ),
    )
    return dict(
        **counts,
        planned=len(plan),
        high=sum(f["impact"] == "high" for f in issues),
        total=len(issues),
        top=issues[:3],
        live=live[:2] if not d["delivered"] else [],
        expert=d["expert"],
        warnings=d["warnings"],
        delivered=d["delivered"],
        rev=d["rev"],
        legacy=d["legacy"][:240],
        files=len(d["artifacts"]),
    )


def brief(d):
    if not d["plan"]:
        return d["legacy"]
    c = card(d)
    important = [
        f for f in d["findings"].values() if f["impact"] == "high" or f in c["top"]
    ]
    text = [(d["expert"] or {}).get("summary") or d["legacy"][:500] or "简报无效"]
    text.append(
        f"已评估 {c['assessed']}/{c['applicable']}，必做缺口 {c['gaps']}，待定 {c['uncertain']}。"
    )
    for f in important:
        check = d["checks"][f["check_ids"][0]]
        text.append(
            f"{f['id']} · {f['claim']}（{check['evidence'][0]['locator']}）建议：{f['action']}"
        )
    for i, p in d["plan"].items():
        x = d["checks"].get(i, {})
        if x.get("status") == "pass" and len(d["plan"]) <= 30:
            text.append(
                p["label"]
                + "："
                + x["basis"]
                + "（"
                + x["evidence"][0]["locator"]
                + "）"
            )
        if p["required"] and x.get("status") not in ("pass", "issue"):
            text.append(p["label"] + "：" + x.get("basis", "未交付"))
    if d["expert"]:
        text.extend(d["expert"]["limitations"] + [d["expert"]["next_step"]])
    return "\n".join(text + d["warnings"])
