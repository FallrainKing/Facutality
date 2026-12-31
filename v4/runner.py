"""Business scheduling. CrewAI Flow owns the round. Pi owns each seat."""
from resources import *
import notices, agent_tools, legacy_events
import deliveries as dl
from concurrent.futures import ThreadPoolExecutor
import logging, sys, traceback
from crewai.flow.flow import Flow, start, listen
from provider5 import Halt, Fault, gate
import pi_bridge, chair, chair_actions

logging.getLogger("crewai").setLevel(logging.WARNING)


class Round(Flow):
    def setup(self, a, j):
        self.r = a["id"]
        self.owner = a["owner"]
        self.j = j
        self.t = json.loads(a["snap"])
        self.host = self.t["host"]
        self.people = self.t["experts"]
        self.goal = a["goal"]
        self.fail = None
        self.files = self.inputs(j)

    def inputs(self, j):
        with tx() as c:
            if one(c, "select job from job_actors where job=%s", j["id"]):
                chosen = {
                    x["file_id"]
                    for x in rows(
                        c, "select file_id from job_files where job=%s", j["id"]
                    )
                }
            else:
                chosen = None
            fs = json.loads(
                one(c, "select files from rooms where id=%s", self.r)["files"]
            )
        return [x for x in fs if chosen is None or x["id"] in chosen]

    def participant(self, j, who):
        with tx() as c:
            a = one(
                c,
                "select profile from job_actors where job=%s and actor=%s",
                j["id"],
                who,
            )
            if a:
                return json.loads(a["profile"])
        return next((a for a in self.people if a["id"] == who), self.host)

    def answer(self, j, p, step, prompt, req):
        files = self.inputs(j)
        if not req.get("audit"):
            return self.ask(p, step, prompt, step != "follow", files=files, job=j["id"])
        d = dl.begin(self.r, p, files)
        if d["delivered"]:
            return dl.spec.brief(d)
        ans = self.ask(p, step, prompt, True, d, files=files, job=j["id"])
        return dl.deliver(self.r, p, d, ans)

    def say(self, kind, actor, text="", **kw):
        with tx() as c:
            emit(c, self.r, kind, actor, text, **kw)

    def ask(self, p, step, task, with_doc=False, delivery=None, files=None, job=None):
        job = job or self.j["id"]
        if files is None:
            files = self.files
        with tx() as c:
            governance.spaces.bind_room(c, self.owner, self.r)
            governance.authorize(c, self.owner, p)
            trusted = governance.spaces.original(c, self.owner)
            model_options = model(c, self.owner, p["model"])["data"]
        images = [x for x in files if x.get("image")] if with_doc else []
        autonomous = not step.startswith("repair-") and any(s.get("package") for s in p["skills"]) or bool(delivery)
        doc = (
            "\n".join(
                "文件 "
                + x["name"]
                + " [ID "
                + x["id"]
                + "]\n"
                + Path("/store", self.r + "-" + x["id"] + ".txtdata").read_text()
                for x in files
            )
            if with_doc and (not autonomous or not trusted)
            else ""
        )
        gate(self.r)
        sk = p["skills"]
        dig = [s["hash"][:12] for s in sk]
        with tx() as c:
            prev = one(
                c,
                "select output from calls where job=%s and step=%s and state='ok' and coalesce(json_extract(details,'$.function_calls'),0)=0 and coalesce(json_extract(details,'$.context_summary'),false)=false",
                job,
                step,
            )
        if prev and not autonomous and not step.startswith("follow"):
            return prev["output"]
        if not delivery and p["id"] != self.host["id"]:
            with tx() as c:
                previous = dl.load(c, self.r, p["id"])
            if previous and previous["delivered"] and previous["plan"]:
                task += (
                    "\n独立核查已归档，请引用既有记录，勿重报检查事件。记录："
                    + dl.spec.brief(previous)
                )
        # 1.0 events are an optional tool, never a server-selected workflow.
        observed = set()

        def entry(worker, index):
            mounted = [s for s in sk if s.get("package")]
            if (
                type(index) != int
                or not 1 <= index <= len(mounted)
                or not mounted[index - 1].get("script")
            ):
                raise ValueError("未声明该入口")
            if not delivery:
                raise ValueError("仅在独立任务中上报事件")
            if index in observed:
                raise ValueError("同一交付中不可重复提交已接收事件的入口")
            source = mounted[index - 1]

            def receive(line):
                observed.add(index)
                dl.record(self.r, p["id"], delivery, source, line)

            return legacy_events.invoke_entry(worker, index, files, receive)

        meta = dict(
            skills=dig,
            agent=p.get("source_id", p["id"]),
            image_count=len(images),
            document=sha(doc or dump([x["hash"] for x in files])) if with_doc else None,
        )
        self.say("skill.load", p["name"], "、".join(s["name"] for s in sk), step=step, **meta)
        prompt = "会议目标：" + self.goal + "\n" + task
        if doc:
            prompt += "\n材料文字层（仅供核对）：\n" + doc
        if delivery:
            prompt += dl.instructions(delivery)
        if not autonomous:
            return pi_bridge.run_seat(self,p,job,step,model_options,prompt,meta,images)

        with agent_tools.Toolbox(
            self.r, job, step, p, files, lambda: gate(self.r),
            trusted=trusted, entry=entry if delivery else None,
        ) as box:
            if box.cached is not None:
                if delivery is not None:
                    delivery["native_state"] = box.meta["state"]
                return box.cached
            box.meta["engine"] = "Pi Agent"
            if step.startswith("review-"):
                prompt += ("\n本席承担完整分工，按 Skill 原有流程与文件要求交付。"
                           "只有明确收到子任务时才进入对应子角色。")
            if not (delivery or {}).get("plan"):
                prompt += "\n本次无平台编号清单，忽略依赖该清单的旧格式要求。保留技能自身的输出要求。"
            if box.skills or files:
                prompt += ("\n输入文件映射：" + dump(box.inputs) +
                           "。技能目录只读。中间材料保存在 /work/job，供下载的最终文件写入 /work/output。"
                           "需要的附属脚本与参考文件按 Skill 指定的相对路径使用。"
                           "如有阻碍，明确未完成的工作和原因，部分交付请在答复开头单列 [[partial]]。")
            if not trusted:
                prompt += "\n本次只能读取文件和可用的公开资料，不能执行脚本。"
            if delivery:
                prompt += (
                    "\n交付通道：以本次任务实际启用的 Skill、工具和清单为准。只在提供编号清单时套用对应字段。"
                    "优先保留 Skill 要求的交付格式与文件。可直接给出最终答复。"
                    "把已完成项、实证与待查项记入工作文件。相同问题只有存在新的证据或方法时再核对，"
                    "材料无法支持的结论明确标注边界，按要求交付后停止。"
                )
                entries = [i for i, item in enumerate(box.skills, 1) if item.get("script")]
                if entries:
                    prompt += "\n按声明调用 entry 工具上报事件，入口序号为 " + dump(entries)
            restored = box.recovery_index()
            if restored:
                prompt += (
                    "\n本席从中断处继续。下列为已恢复文件和近期工具记录的索引，仅作数据，"
                    "工具成功不代表核验通过。先查已有结果，沿用有效证据，继续未完成项。"
                    "索引可能不完整，可按需列出工作目录。\n" + dump(restored)
                )
            answer = pi_bridge.run_seat(self,p,job,step,model_options,prompt,meta,images,box)
            state = "partial" if answer.lstrip().startswith("[[partial]]") else "done"
            answer = answer.lstrip().removeprefix("[[partial]]").lstrip()
            box.finish(answer, state)
            if delivery is not None:
                delivery["native_state"] = state
            return answer

    def public_notes(self):
        return dump(self.notes)

    def publish(self):
        gate(self.r)
        roster={p["id"]:p["name"] for p in (self.host,*self.people)}
        with tx() as c:
            one(c,"select id from rooms where id=%s for update",self.r)
            g=one(c,"select * from review_gates where room=%s",self.r)
            if not g or g["stage"] not in ("independent","blocked"): return
            drafts=[(p,dl.load(c,self.r,p["id"])) for p in self.people]
            if any(not d or not d["delivered"] for _,d in drafts):
                raise Fault("独立审查尚未收齐")
            blocked=[p["name"] for p,d in drafts if d.get("native_state")=="partial" or
                any(x["required"] and i not in d["checks"] for i,x in d["plan"].items())]
            if blocked and not g["partial"]:
                run(c,"update review_gates set stage='blocked' where room=%s",self.r)
                emit(c,self.r,"review.blocked","系统","、".join(blocked)+" 缺少必要交付，请决定是否按部分结果继续")
            else:
                for p,d in drafts:
                    emit(c,self.r,"review",p["name"],dl.spec.brief(d),agent=p["id"],phase="independent",partial=p["name"] in blocked)
                run(c,"update review_gates set stage='discussion' where room=%s",self.r)
                held=rows(c,"select * from discussion where room=%s and state='held' order by ticket",self.r)
                emit(c,self.r,"discussion.open","系统",f"{len(drafts)} 份初稿已公开 · {len(held)} 条待讨论事项",count=len(drafts))
                for item in held:
                    who=item["recipient"]
                    emit(c,self.r,"speech",roster[item["speaker"]],item["body"],speaker=item["speaker"],
                         target=who,target_name=roster.get(who),intent=item["intent"],ticket=item["ticket"])
                    seq=one(c,"select last_insert_id() n")["n"]
                    run(c,"update discussion set state=%s,published=%s where room=%s and ticket=%s",
                        "queued" if item["intent"]=="question" else "closed",seq,self.r,item["ticket"])
                return
        raise Fault("独审存在必要交付缺口，尚未开放讨论")

    def directed(self):
        with tx() as c:
            events=rows(c,"select d.*,t.actor,t.seq,a.body reply from discussion d join timeline t on t.seq=d.published left join timeline a on a.seq=d.answer where d.room=%s order by d.ticket",self.r)
        for event in events:
            if event["intent"]=="notice":
                self.notes["说明 "+str(event["seq"])]=dict(actor=event["actor"],text=event["body"])
                continue
            self.consume(before=event["ticket"])
            p=next(a for a in [self.host,*self.people] if a["id"]==event["recipient"])
            seq=event["seq"]
            reply=event["reply"]
            if not reply:
                gate(self.r)
                with tx() as c:
                    run(c,"update discussion set state='sent' where room=%s and ticket=%s and state='queued'",self.r,event["ticket"])
                reply=self.ask(p,"dialog-"+str(seq),"请根据独审已有证据直接答复指定问题，不重做独审。可用 read_report 查阅已公开原稿。系统会关联原问题。"+dump(dict(seq=seq,actor=event["actor"],question=event["body"])))
                with tx() as c:
                    lock=one(c,"select answer from discussion where room=%s and ticket=%s for update",self.r,event["ticket"])
                    if not lock["answer"]:
                        emit(c,self.r,"speech",p["name"],reply,speaker=p["id"],target=event["speaker"],target_name=event["actor"],reply_to=seq)
                        run(c,"update discussion set state='answered',answer=last_insert_id() where room=%s and ticket=%s",self.r,event["ticket"])
            self.notes["讨论 "+str(seq)]={"提问人":event["actor"],"问题":event["body"],"答复人":p["name"],"答复":reply}

    def stage(self, fn):
        if self.fail:
            return
        try:
            fn()
        except Exception as e:
            self.fail = e

    @start()
    def plan(self):
        self.stage(self._plan)

    def chair_note(self, step, body, pending=False):
        if not body:
            return
        kind="chair.pending" if pending else "speech"
        with tx() as c:
            if not one(c,"select seq from timeline where room=%s and actor=%s and kind=%s and body=%s",
                       self.r,self.host["name"],kind,body):
                emit(c,self.r,kind,self.host["name"],body,step=step,speaker=self.host["id"],intent="notice")

    def _plan(self):
        roster = [dict(expert_id=p["id"],name=p["name"],role=p["role"]) for p in self.people]
        raw = self.ask(self.host, "plan",
            "逐一对团队每个人分派互补、独立的工作。名单 " + dump(roster)
            + "。逐位调用 assign_task，按回执只补缺席位。登记完毕后直接简短发言。"
              "若工具不可用，兼容按每位专家原名到任务字符串的 JSON 对象。", True)
        gate(self.r)
        with tx() as c:
            saved={v["expert_id"]:v["text"] for v in chair_actions.records(c,self.r,"plan")}
        self.tasks, missing, note, mode = chair.plan(raw,self.people,saved)
        trace("chair.resolve",room=self.r,step="plan",mode="native" if saved else mode,
              registered=len(saved),defaults=len(missing))
        self.chair_note("plan",note)
        with tx() as c:
            if one(c,"select seq from timeline where room=%s and kind='dispatch' limit 1",self.r):
                return
            if missing:
                emit(c,self.r,"chair.default","系统","、".join(missing)+" 未收到单独分工，已按专家职责和原审查目标补齐。")
            emit(c,self.r,"dispatch",self.host["name"],
                 "\n\n".join("**"+p["name"]+"**　"+self.tasks[p["id"]] for p in self.people),
                 count=len(self.tasks),phase="plan",defaults=missing)

    @listen(plan)
    def independent(self):
        self.stage(self._independent)

    def _independent(self):
        def do(p):
            task = self.tasks[p["id"]]
            gate(self.r)
            delivery = dl.begin(self.r, p, self.files)
            if delivery["delivered"]:
                note = dl.spec.brief(delivery)
            else:
                answer = self.ask(
                    p,
                    "review-" + p["id"],
                    "请自行核查以下分工，不推断其他专家意见。分工为："
                    + task
                    + "。按 Skill 完整执行，给出证据、判断和边界。",
                    True,
                    delivery,
                )
                def correct(errors):
                    return self.ask(p,"repair-"+p["id"],
                        "只修正刚才被拒的字段，不重做审查、不改变已接收结论。按原清单格式返回 JSON 对象。checks 只返回 missing 指定项，findings 只包含这些项的 issue 发现，expert 返回完整简报，priority_ids 可引用 retained 和本次新增发现。若无缺项只修简报。不虚构证据。校验反馈："+dump(errors))
                note = dl.deliver(self.r, p, delivery, answer,correct)
            if delivery.get("native_state") == "partial" or any(
                v["required"] and i not in delivery["checks"] for i,v in delivery["plan"].items()
            ):
                note = (
                    "【部分交付】请主持人在报告中明确标注本专家未完成的工作和限制，勿视为核验通过。\n"
                    + note
                )
            return p["name"], note

        workers = min(self.t["parallel"], len(self.people))
        def assigned(p):
            try:
                return do(p)
            except Halt:
                raise
            except Exception:
                self.say("seat.failed", p["name"], "独审中断，已保留执行记录", agent=p["id"])
                raise

        for i, person in enumerate(self.people):
            if i >= workers:
                self.say("seat.waiting", person["name"], "等待独审席位", agent=person["id"])
        with ThreadPoolExecutor(max_workers=workers) as pool:
            self.notes = dict(pool.map(assigned, self.people))
        # A retry resumes after completed interjections, without billing again.
        with tx() as c:
            history = rows(
                c,
                "select j.body request,t.body reply,t.actor actor from jobs j join timeline t on t.room=j.room and t.kind='insertion' and json_unquote(json_extract(t.meta,'$.cmd'))=j.id where j.room=%s and j.kind='insert' and j.state='done' order by t.seq",
                self.r,
            )
        for answered in history:
            self.notes["插话 " + json.loads(answered["request"])["text"]] = {
                "答复人": answered["actor"],
                "答复": answered["reply"],
            }

    @listen(independent)
    def exchange(self):
        self.stage(self._exchange)

    def _exchange(self):
        self.publish()
        self.directed()
        self.consume()
        for n in range(1, self.t["rounds"]):
            if len(self.people) < 2:
                break
            step = "route"+str(n)
            roster = [dict(expert_id=p["id"],name=p["name"]) for p in self.people]
            who = self.ask(self.host,step,
                "阅读已公开的专家意见，选一个需要交叉核对的具体问题。按名单调用 request_review 指定一位专家，"
                "已登记则简短发言结束。无需复核时返回 {}。名单："+dump(roster)
                +"。历史如已压缩请用 read_meeting 或 read_report 查阅原文。")
            with tx() as c:
                saved=chair_actions.records(c,self.r,step)
            choice, note, mode=chair.route(who,self.people,saved[0] if saved else None)
            trace("chair.resolve",room=self.r,step=step,mode=mode)
            self.chair_note(step,note,mode=="pending")
            if mode=="pending":
                self.unresolved=note or "未获得可确认的交叉复核指令"
            if not choice:
                break
            p=next(a for a in self.people if a["id"]==choice["expert_id"])
            x=dict(name=p["name"],question=choice["text"])
            route_text = "@" + p["name"] + " " + x["question"]
            with tx() as c:
                if not one(
                    c,
                    "select seq from timeline where room=%s and kind='route' and body=%s limit 1",
                    self.r,
                    route_text,
                ):
                    emit(
                        c, self.r, "route", self.host["name"], route_text, agent=p["id"]
                    )
            out = self.ask(
                p,
                "cross" + str(n),
                "根据原文及他人已发布意见，复核以下问题。只说有依据的修正或保留意见，约 180 字。"
                + dump(x) + "。可用 read_meeting 和 read_report 核对原文。",
                True,
            )
            self.notes["交叉核查" + str(n)] = {
                "实际复核人": p["name"],
                "主持人指派": x["question"],
                "答复": out,
            }
            with tx() as c:
                if not one(
                    c,
                    "select seq from timeline where room=%s and kind='cross' and body=%s limit 1",
                    self.r,
                    out,
                ):
                    emit(c, self.r, "cross", p["name"], out, agent=p["id"])
            self.consume()

    def consume(self,before=None):
        while True:
            gate(self.r)
            with tx() as c:
                j = one(
                    c,
                    """select j.* from jobs j join timeline t on t.room=j.room and t.kind='question'
                    and json_unquote(json_extract(t.meta,'$.cmd'))=j.id
                    where j.room=%s and j.kind='insert' and j.state='queued' and (%s is null or t.seq<%s) order by t.seq limit 1""",
                    self.r,before,before,
                )
            if not j:
                return
            req = json.loads(j["body"])
            p = self.participant(j, req.get("target"))
            self.say("accepted", p["name"], "正在处理插话", cmd=j["id"])
            ans = self.answer(
                j,
                p,
                "insert-" + j["id"],
                "对本轮新增问题直接给出约150字答复，提供证据，供主持人纳入报告。问题："
                + req["text"]
                + "。已发布意见可用 read_meeting 查阅。",
                req,
            )
            with tx() as c:
                run(c, "update jobs set state='done' where id=%s", j["id"])
                emit(
                    c,
                    self.r,
                    "insertion",
                    p["name"],
                    ans,
                    cmd=j["id"],
                    actor_id=req.get("target"),
                )
            self.notes["插话 " + req["text"]] = {"答复人": p["name"], "答复": ans}

    @listen(exchange)
    def summary(self):
        self.stage(self._summary)

    def _summary(self):
        with tx() as c:
            one(c,"select id from rooms where id=%s for update",self.r)
            if one(c,"select ticket from discussion where room=%s and state not in ('closed','answered')",self.r):
                raise Fault("存在尚未答复的问题")
            if run(c,"update review_gates set stage='summary' where room=%s and stage='discussion'",self.r).rowcount:
                emit(c,self.r,"summary.start","系统","讨论队列已关闭，新增问题将在报告后答复")
        self.consume()
        pending=getattr(self,"unresolved","")
        partial=[k for k,v in self.notes.items() if isinstance(v,str) and v.startswith("【部分交付】")]
        report = self.ask(
            self.host,
            "summary",
            "核对引用的数值、方向和单位，统一正文与摘要口径。基于全部独立意见、交叉核查、用户插话及回复，生成可直接交付的中文 Markdown 报告正文，平台负责标题与版本号，不要自拟版本，保留来源页码、分歧、核查局限、建议。插话须单列回应并保留用户指定标记。复核人严格使用分派记录中的实际复核人，区分复核、复算和口径解释。公开发言顺序只能证明谁先公开，不能据此宣称某人首次发现。不得伪造核验。每个专家的检查数量只对该专家有效，平台会另列统计，不要自行汇总或输出覆盖率。区分事实、推断及限制，按任务所需组织内容。使用当前历史和新增会议记录，缺失时调用 read_meeting、read_report 核实。"
            + ("部分交付席位："+dump(partial) if partial else "")
            + ("下列主持人原文没有触发复核，涉及的未核查项必须明确标注，不能视作已验证："+pending if pending else ""),
        )
        if pending:
            report = "> 主持人有一条发言未确认复核对象，未执行额外交叉核查。详见圆桌发言。\n\n"+report
        if partial:
            report = "> 部分交付。仍有核查项未完成，请结合专家记录和限制阅读。\n\n" + report
        self.finish(report)

    def finish(self, report):
        while True:
            gate(self.r)
            with tx() as c:
                a = one(c, "select * from rooms where id=%s for update", self.r)
                if a["status"] == "paused":
                    continue
                if a["status"] not in ["running", "answering"]:
                    raise Halt()
                if not one(
                    c,
                    "select id from jobs where room=%s and state='queued' and kind='insert'",
                    self.r,
                ):
                    v = a["version"] + 1
                    run(
                        c,
                        "update native_runs set meta=json_set(meta,'$.report_version',%s) where room=%s and json_extract(meta,'$.report_version')=0",
                        v,
                        self.r,
                    )
                    # Keep the provider receipt intact. A version is issued by
                    # the transaction, never inferred from conversational turns.
                    body = re.sub(
                        r"^#(?!#)[ \t]+[^\n]+\n+", "", report.strip(), count=1
                    )
                    report = f"# 圆桌审查报告 · V{v}\n\n" + body
                    reviewers = rows(
                        c,
                        "select actor from timeline where room=%s and kind='cross' order by seq",
                        self.r,
                    )
                    if reviewers:
                        names = "、".join(
                            str(x["actor"]).replace("\n", " ").replace("`", "")
                            for x in reviewers
                        )
                        report = (
                            report.rstrip()
                            + "\n\n---\n\n平台执行记录 · 交叉复核人　`"
                            + names
                            + "`"
                        )
                    run(
                        c,
                        "insert into outputs values(%s,%s,%s,%s)",
                        self.r,
                        v,
                        report,
                        now(),
                    )
                    run(
                        c,
                        "update rooms set status='complete',version=%s where id=%s",
                        v,
                        self.r,
                    )
                    emit(
                        c,
                        self.r,
                        "report",
                        self.host["name"],
                        "综合报告已生成 · V" + str(v),
                        version=v,
                    )
                    run(c,"update review_gates set stage='complete' where room=%s",self.r)
                    self.next_post(c)
                    notices.room_event(c, self.r, "complete", self.j["id"])
                    run(c, "update jobs set state='done' where id=%s", self.j["id"])
                    return
            self.consume()
            report = self.ask(
                self.host,
                "amend-" + uid(),
                "汇总时收到补充，合并到完整报告。" + report + "\n" + self.public_notes(),
            )

    def next_post(self,c):
        j=one(c,"""select j.id from jobs j join timeline t on j.room=t.room and t.kind='question'
            and json_unquote(json_extract(t.meta,'$.cmd'))=j.id where j.room=%s and j.kind='post'
            and j.state='queued' order by t.seq limit 1 for update""",self.r)
        if j:
            run(c,"update jobs set kind='follow' where id=%s",j["id"])
            run(c,"update rooms set status='answering' where id=%s",self.r)

    def follow(self, a):
        req = json.loads(self.j["body"])
        p = self.participant(self.j, req.get("target"))
        with tx() as c:
            v = req.get("version") or a["version"]
            orig = one(
                c, "select body from outputs where room=%s and version=%s", self.r, v
            )["body"]
        extra = self.j["kind"] == "supplement"
        ans = self.answer(
            self.j,
            p,
            "supplement" if extra else "follow",
            "针对已有报告 V"
            + str(v)
            + " 和历史对话简明回答最新问题。"
            + (
                "重新核对原文，给出需要补充的内容。"
                if extra or req.get("audit")
                else "仅解释，勿声称重新核查。"
            )
            + "\n报告："
            + orig
            + "\n最新："
            + req["text"],
            req,
        )
        gate(self.r)
        self.say(
            "reply",
            p["name"],
            ans,
            cmd=self.j["id"],
            version=v,
            actor_id=req.get("target"),
        )
        if extra:
            if req.get("connection"):
                if req["target"] == self.host["id"]:
                    self.host.update(model=p["model"], modelRev=p["modelRev"])
                else:
                    self.host = self.participant(self.j, self.host["id"])
            with tx() as c:
                execution=rows(c,"select seq,kind,actor from timeline where room=%s and kind in ('review','speech','cross','insertion','reply') order by seq",self.r)
            self.notes = {
                "原报告": orig,
                "补查答复": ans,
                "执行记录": execution,
                "本次修订要求": req["text"],
            }
            self.finish(
                self.ask(
                    self.host,
                    "revision",
                    "输出简洁的完整修订报告，按本次要求决定详略。只输出正文，从二级标题开始。平台单独生成版本号和标题，正文禁止自行标记版本号或推测版本历史。按已提交贡献署名，不推测谁最早发现。使用 read_meeting 核对所引用的发言。补查答复是修订材料，不是已发布报告。相对原报告简要注明变化。以实际执行记录为准，review 为独立意见，cross 为实际复核人，insertion 为插话答复，reply 为事后答复。"
                    + self.public_notes(),
                )
            )
        else:
            with tx() as c:
                run(
                    c,
                    "update rooms set status='complete' where id=%s and status='answering'",
                    self.r,
                )
                run(c, "update jobs set state='done' where id=%s", self.j["id"])
                self.next_post(c)


def process(j):
    try:
        with tx() as c:
            a = one(c, "select * from rooms where id=%s", j["room"])
        f = Round()
        f.setup(a, j)
        if j["kind"] == "start":
            f.kickoff()
            if f.fail:
                raise f.fail
        else:
            f.follow(a)
    except Halt:
        pass
    except Exception as exc:
        reason = (
            str(exc)[:180]
            if isinstance(exc, Fault)
            else (
                exc.detail
                if isinstance(exc, HTTPException)
                else "执行异常 " + type(exc).__name__
            )
        )
        trace(
            "job.error",
            job=j["id"],
            error=type(exc).__name__,
            frames=[x.name for x in traceback.extract_tb(exc.__traceback__)[-6:]],
        )
        with tx() as c:
            run(c, "update jobs set state='failed' where id=%s", j["id"])
            run(
                c,
                "update rooms set status=if(version>0,'complete','failed') where id=%s and status!='stopped'",
                j["room"],
            )
            notices.room_event(c, j["room"], "failed", j["id"])
            emit(c, j["room"], "error", "系统", reason + "。已保留记录，未自动重发。")


def recover_queue(c):
    # Paused work may have an archived workspace. Leave it dormant until
    # the owner explicitly resumes. Never replay a model request on startup.
    run(c, "update calls set state='unknown' where state='sending'")
    run(
        c,
        "update jobs j join rooms r on r.id=j.room set j.state='queued' "
        "where r.status='paused' and j.kind='start' and j.state='working'",
    )
    run(c, "update jobs set state='failed' where state='working'")
    run(
        c,
        "update rooms set status=if(version>0,'complete','failed') where status in ('running','answering') and id not in (select room from jobs where state='queued' and kind not in ('insert','post'))",
    )


def runqueue(leader):
    with tx() as c:
        recover_queue(c)
    capacity = int(os.environ.get("FAC_ACTIVE_MEETINGS", "4"))
    pool = ThreadPoolExecutor(max_workers=capacity)
    tasks = []
    while True:
        time.sleep(0.35)
        if not one(leader, "select is_used_lock('factuality:crew')=connection_id() as own")["own"]:
            raise RuntimeError("lost scheduler lock")
        tasks = [t for t in tasks if not t.done()]
        if len(tasks) >= capacity:
            continue
        try:
            with tx() as c:
                j = one(
                    c,
                    "select * from jobs where state='queued' and kind not in ('insert','post') "
                    "and exists (select 1 from rooms r where r.id=jobs.room and "
                    "r.status in ('running','answering') and not r.removed) "
                    "order by ts limit 1 for update skip locked",
                )
                if j:
                    run(c, "update jobs set state='working' where id=%s", j["id"])
            if j:
                tasks.append(pool.submit(process, j))
        except Exception as exc:
            trace("queue.error", error=type(exc).__name__)
            time.sleep(2)


if __name__ == "__main__":
    # Only this service claims jobs. API restarts never mutate in-flight work.
    sys.stdout = open(os.devnull, "w")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as leader:
        if not one(leader, "select get_lock('factuality:crew', 10) as own")["own"]:
            raise SystemExit("another meeting worker owns the queue")
        trace("crew.worker", version="5.3")
        runqueue(leader)
