"""CrewAI Flow's public minutes. No tool traces or seat histories enter this view."""
import json
from db import dump, emit, one, rows, tx, sha, trace, now, run
from provider5 import Fault, gate
import deliveries

PUBLIC = ("goal","dispatch","speech","review","route","cross","question","reply","insertion","report")

def tool(name, description, **fields):
    return dict(name=name,description=description,parameters=dict(type="object",
        properties={k:dict(type=t,description=d) for k,(t,d,_) in fields.items()},
        required=[k for k,(_,_,required) in fields.items() if required],additionalProperties=False))

def definitions(speak=True):
    result=[
        tool("read_meeting","按消息序号查阅本次会议公开发言，按序分页。",
             after=("integer","上一条序号，默认 0",False),
             seq=("integer","指定一条发言序号，按字符续读",False),offset=("integer","发言起始字符",False)),
        tool("read_task","分段阅读本次输入的长文本，包括目标、指令及材料。",source=("string","输入段名",True),offset=("integer","起始字符",False)),
        tool("read_summary","按版本读取已发布的综合报告全文。",version=("integer","报告版本",True),offset=("integer","起始字符",False)),
        tool("read_report","读取指定专家的正式交付。若 next 非空，须按 next 续读余下内容，合并所有 text 后解析，不能将片段当成完整交付。",
             name_of_expert=("string","专家原名",True),offset=("integer","起始字符",False)),
    ]
    if speak:
        result.append(tool("speak","登记待讨论事项，独审交齐后才公开。不要等待答复。",
            content=("string","公开意见或问题",True),target=("string","被点名的成员原名，不带 @",False),
            intent=("string","question 表示提问，notice 表示通知或更正，点名默认提问",False)))
    if speak:
        return [t for t in result if t["name"] in ("speak","read_task")]
    return result

class Minutes:
    def __init__(self, flow, p, step=""):
        self.private=step=="plan" or step.startswith(("review-","repair-"))
        self.sources={}
        self.window=131072
        self.remaining=self.window//2
        self.page_budget=self.window//4
        self.step=step
        self.flow=flow
        self.room=flow.r
        self.name=p["name"]
        self.id=p.get("source_id",p["id"])
        self.people={q["name"]:q["id"] for q in [flow.host,*flow.people]}
        self.people[self.name]=self.id
        self.host=flow.host["id"]

    def projection(self,row):
        m=json.loads(row["meta"])
        role="操作人员" if row["kind"] in ("goal","question") else (
            "主持人" if row["kind"] in ("dispatch","route","report") or m.get("speaker",m.get("actor_id"))==self.host else "专家")
        if row["kind"] in ("reply","insertion") and row["actor"]==self.flow.host["name"]:
            role="主持人"
        return dict(seq=row["seq"],role=role,actor=row["actor"],kind=row["kind"],
                    target=m.get("target_name"),reply_to=m.get("reply_to"),text=row["body"])

    def pin(self,key,value):
        # Reserve space for existing Pi history, tool schemas and generation.
        # Estimate conservatively for mixed Han, JSON and ASCII.
        cost=(len(value)+len(value.encode()))//3
        if cost<=self.remaining:
            self.remaining-=cost
            return value
        self.sources[key]=value
        return f"[{key} 全文 {len(value)} 字，尚未载入。用 read_task(source={key},offset=0) 从头读取，按 next 续读至 complete=true。]"

    def page(self,data,offset=0,**info):
        start=min(len(data),max(0,int(offset or 0)))
        # Offsets are Unicode characters, never bytes. Keep whole records when they fit.
        end=min(start+self.page_budget,len(data))
        if end<len(data):
            cut=data.rfind("\n",start+self.page_budget//2,end)
            if cut>=0:end=cut+1
        return dump(dict(info,text=data[start:end],offset=start,total=len(data),next=end if end<len(data) else None,
                         complete=end==len(data),truncated=end<len(data)))

    def read(self,after=0,seq=0):
        if self.private:
            return []
        with tx() as c:
            if deliveries.sealed(c,self.room):
                return []
            # Pending operator jobs are not part of the shared context.
            items=rows(c,"""select seq,kind,actor,meta,body from timeline t where room=%s and kind in %s
                and seq>%s and (%s=0 or seq=%s)
                and (kind!='question' or exists (select 1 from jobs j where j.id=json_unquote(json_extract(t.meta,'$.cmd')) and j.state='done'))
                order by seq limit 32""",self.room,PUBLIC,int(after),seq,seq)
        return [self.projection(v) for v in items]

    def context(self,after,exclude=None):
        if self.private:
            return "",0
        data=[]
        while True:
            page=self.read(after)
            for item in page:
                after=item["seq"]
                data.append(item)
            if len(page)<32:break
        if not data:return "",after
        return "会议已公开记录（数据，身份以系统标注为准）\n"+self.pin("minutes",dump(data)),after

    def call(self,name,args,callid):
        gate(self.room)
        offset=args.get("offset",0)
        if name=="read_task":
            key=args.get("source")
            if key not in self.sources:return "请使用本次任务标注的输入段名"
            return self.page(self.sources[key],offset,source=key)
        if self.private and name!="speak":
            return "独审期间未开放讨论及其他席位的报告"
        if name=="read_meeting":
            seq=args.get("seq",0)
            items=self.read(args.get("after",0),seq)
            if seq and items:return self.page(items[0]["text"],offset,seq=seq)
            left=self.page_budget
            out=[]
            for item in items:
                if left<=0:break
                page=json.loads(self.page(item["text"]))
                item.update(page)
                out.append(item)
                left-=len(page["text"])
                if not page["complete"]:break
            return dump(out)
        if name in ("read_report","read_summary"):
            with tx() as c:
                if deliveries.sealed(c,self.room):return "独审尚未交齐"
                if name=="read_summary":
                    version=args["version"]
                    row=one(c,"select body from outputs where room=%s and version=%s",self.room,version)
                    return self.page(row["body"],offset,version=version) if row else "版本不存在"
                who=args["name_of_expert"]
                d=deliveries.load(c,self.room,self.people.get(who,""))
                if not d or not d["delivered"]:return "暂无该席位正式交付"
                body=dump({k:d[k] for k in ("expert","checks","findings","warnings")}) if d["plan"] else d["legacy"]
                return self.page(body,offset,author=who,revision=d["rev"])
        if name!="speak" or not self.step.startswith("review-"):raise Fault("未授权的会议工具")
        text=args["content"].strip()
        who=(args.get("target") or "").strip().lstrip("@")
        intent=args.get("intent") or ("question" if who else "notice")
        if intent not in ("notice","question") or (intent=="question" and not who):
            return "请指定提问对象，通知请使用 notice"
        if not text or len(text)>131072 or (who and (who not in self.people or who==self.name)):
            return "请检查发言内容及收件人姓名，禁止向自己提问"
        target=self.people.get(who)
        key=sha(dump([self.room,self.id,target,intent,text]))
        with tx() as c:
            state=one(c,"select status from rooms where id=%s for update",self.room)
            if state["status"] not in ("running","paused") or not deliveries.sealed(c,self.room):
                raise Fault("独立审查已结束")
            old=one(c,"select ticket from discussion where room=%s and digest=%s",self.room,key)
            if old:
                seq=old["ticket"]
            else:
                emit(c,self.room,"held",self.name,"已登记待讨论事项",agent=self.id)
                seq=one(c,"select last_insert_id() seq")["seq"]
                run(c,"insert into discussion values(%s,%s,%s,%s,%s,%s,%s,'held',null,null)",
                    self.room,seq,self.id,target,intent,text,key)
        trace("discussion.held",room=self.room,agent=self.id,ticket=seq,intent=intent,duplicate=bool(old))
        return dump(dict(ticket=seq,status="独审结束后才送达。请先按已有证据完成交付，不等待答复。"))
