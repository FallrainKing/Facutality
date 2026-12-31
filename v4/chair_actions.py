"""Stage-scoped Pi tools. Only the Flow releases committed actions."""
import re
from db import tx, dump, emit, one, rows, json
from meeting_context import tool
import chair


def tools(flow, p, step):
    if p["id"] != flow.host["id"]:
        return []
    addr = ("string", "名单中的专家编号", True)
    if step == "plan":
        return [tool("assign_task", "登记一位专家的任务，集齐后统一分派。", expert_id=addr,
                     task=("string","独立任务全文",True))]
    if re.fullmatch("route[0-9]+", step):
        return [tool("request_review","登记本轮一项交叉核查。",expert_id=addr,
                     question=("string","复核问题全文",True)),
                tool("speak","发表普通说明，不触发分派。",content=("string","公开发言",True))]
    return []


def records(c, room, step):
    items = rows(c,"select body,meta from timeline where room=%s and kind='chair.action' "
                 "and json_unquote(json_extract(meta,'$.step'))=%s order by seq", room, step)
    return [dict(json.loads(i["meta"]), text=i["body"]) for i in items]


def call(flow, step, name, args):
    with tx() as c:
        state = one(c,"select status from rooms where id=%s for update",flow.r)
        if state["status"] != "running":
            return "本场已暂停或结束，未登记"
        if name == "speak":
            if not chair.valid(args.get("content")):
                return "请提供发言正文"
            if not one(c,"select seq from timeline where room=%s and kind='speech' and actor=%s and body=%s",
                       flow.r,flow.host["name"],args["content"]):
                emit(c,flow.r,"speech",flow.host["name"],args["content"],speaker=flow.host["id"],intent="notice")
            return "已发表"
        item = chair.action(name,args,flow.people)
        if not item:
            return "未登记，请按名单填写准确的专家编号和完整正文"
        saved = {v["expert_id"]:v["text"] for v in records(c,flow.r,step)}
        key = item["expert_id"]
        if key in saved or (step != "plan" and saved):
            return "已登记，勿重复调用或变更，继续其余任务或直接结束"
        emit(c,flow.r,"chair.action",flow.host["name"],item["text"],step=step,expert_id=key,name=item["name"])
        if step == "plan":
            missing = [p["name"] for p in flow.people if p["id"] not in saved and p["id"]!=key]
            if missing:
                return dump(dict(registered=item["name"], remaining=missing))
        return "已登记完毕。请直接给出简短的公开发言结束，不再调用工具。"
