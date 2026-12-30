"""Opt-in, rollback-only integration checks for the deployed schema. No model calls."""
import contextlib, io, json, os, tempfile, unittest, zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import db, contracts, deliveries as dl, meeting_context as mc, runner, review_api, meeting_feed, pi_bridge, tool_worker
from db import one, rows, run, uid, dump

class Review52(unittest.TestCase):
    def test_stream(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(tool_worker,'ROOT',Path(tmp).resolve()):
            (tool_worker.ROOT/'job').mkdir()
            out=tool_worker.execute(dict(argv=['python','-c','print("x"*610000+"MIDDLE"+"y"*620000)']))
            self.assertTrue(out['truncated'])
            self.assertIn("MIDDLE",tool_worker.read(dict(path=out["stdout_path"],offset=610000,limit=6))["text"])

    def test_access(self):
        for step in ['review-a','review-b','repair-c','plan']:
            names={t["name"] for t in pi_bridge.seat_tools(step,None)}
            self.assertFalse(names & {'read_meeting','read_report','read_summary'})
            self.assertEqual('speak' in names,step.startswith("review-"))

    @unittest.skipUnless(os.getenv("FAC_TEST_ROLLBACK")=="1","requires current schema")
    def test_roundtrip(self):
        c=db.engine.connect()
        trans=c.begin()
        self.addCleanup(c.close)
        self.addCleanup(trans.rollback)
        @contextlib.contextmanager
        def scoped():
            yield c
        for module in [mc,runner,dl]:
            active=patch.object(module,'tx',scoped)
            active.start()
            self.addCleanup(active.stop)
            if hasattr(module,'gate'):
                active=patch.object(module,'gate',lambda r:None)
                active.start()
                self.addCleanup(active.stop)
        r=uid()
        host,a,b,late=[dict(id=uid(),name=name,skills=[]) for name in ["Chair","A","B","Late"]]
        flow=SimpleNamespace(r=r,people=[a,b,late],host=host,notes={},consume=lambda **kw:None)
        run(c,"insert into rooms (id,owner,status,snap,files) values(%s,%s,'running',%s,%s)",r,uid(),dump(dict(experts=[a,b,late])),dump([dict(id='f',name='Doc')]))
        run(c,"insert into review_gates(room,stage) values(%s,'independent')",r)
        source=mc.Minutes(flow,a,'review-a')
        def issue(i):
            return source.call('speak',dict(content="question "+str(i),target="B" if i%2 else "Late",
                intent="notice" if i%3==0 else "question"),str(i))
        for i in range(65):
            self.assertEqual(issue(i),issue(i))
        self.assertEqual(one(c,'select count(*) n from discussion where room=%s',r)['n'],65)
        for p in (a,b,late):
            d=contracts.initial(p,[])
            dl.deliver(r,p,d,"secret"+p["name"])
            self.assertTrue(dl.sealed(c,r))
            for step in ("review-b","repair-b"):
                receiver=mc.Minutes(flow,b,step)
                self.assertEqual(receiver.context(0),("",0))
                self.assertEqual(receiver.read(0),[])
                self.assertNotIn("secret",receiver.call("read_report",{"name_of_expert":"A"},"1"))
            self.assertNotIn("secret",dump(dl.project(dl.summaries(c,r),True)))
        self.assertFalse(one(c,"select seq from timeline where room=%s and kind in ('speech','review')",r))
        runner.Round.publish(flow)
        runner.Round.publish(flow)
        handled=[]
        def respond(p,step,prompt):
            handled.append((p["id"],int(step.split("-")[1])))
            return 'ok'
        flow.ask=respond
        for _ in range(2):runner.Round.directed(flow)
        events=rows(c,"select * from discussion where room=%s order by ticket",r)
        self.assertEqual([(x['recipient'],x['published']) for x in events if x['intent']=='question'],handled)
        self.assertEqual(len(handled),43)
        self.assertTrue(all(x['state']==('closed' if x['intent']=='notice' else 'answered') for x in events))
        self.assertEqual(len({x['answer'] for x in events if x['answer']}),43)
        chair=mc.Minutes(flow,host,'summary')
        data,last=chair.context(0)
        combined=chair.sources.get("minutes",data.split("\n",1)[1])
        self.assertEqual(len(json.loads(combined)),111)
        self.assertEqual(chair.context(last),("",last))
        print("queue: 65 unique / 22 notices / 43 answers / 111 ordered messages; two passes")
        for n in (500,501,769,6001,12001,131071,131072):
            txt=("甲a🧭\n"*n)[:n-1]+"末"
            data=meeting_feed.ag.RunAgentInput(thread_id='t',run_id='i',messages=[dict(id='u',role='user',content=txt)],
                forwarded_props=dict(action=dict(op='say',cmd=uid())))
            self.assertEqual(meeting_feed._command(data)["text"],txt)
            run(c,'update rooms set goal=%s where id=%s',txt,r)
            room=one(c,"select * from rooms where id=%s",r)
            self.assertEqual(room['goal'],txt)
            d=contracts.initial(a,[dict(id="f",pages=1)])
            d["plan"]["a.one"]=dict(mode="model",required=True,skill_id="a",check_id="a.one",label="Test",skill="Test")
            check=dict(check_id="a.one",status="pass",basis=txt,evidence=[dict(file_id="f",locator="摘要",quote=txt,observation=txt)])
            expert=dict(judgment="no_issue_found",summary=txt,priority_ids=[],limitations=[txt],next_step=txt)
            raw=dump(dict(checks=[check],expert=expert,findings=[]))
            contracts.finish(d,raw)
            self.assertEqual(d["warnings"],[])
            dl.save(c,r,a["id"],d,'fixture')
            result=review_api.bundle(c,room,1,a["id"])
            with zipfile.ZipFile(io.BytesIO(result.body)) as z:
                record=json.loads(z.read("expert-1/records.json"))
                self.assertEqual(record["checks"][0]["basis"],txt)
                self.assertEqual(record["expert"],expert)
                self.assertEqual(record["checks"][0]["evidence"][0]["quote"],txt)
            print('characters',n,'bytes',len(txt.encode()),'goal / command / evidence / ZIP OK')
        for v in (1,2):
            run(c,'insert into outputs values(%s,%s,%s,%s)',r,v,txt+str(v),db.now())
        for v in (2,1):
            offset=0
            joined=''
            while offset is not None:
                page=json.loads(chair.call('read_summary',dict(offset=offset,version=v),"read"))
                joined+=page['text']
                offset=page["next"]
            self.assertEqual(joined,txt+str(v))
        print("two versions paged through final marker")

    def test_only_bad_check_repaired(self):
        p=dict(id="p",name="Expert",skills=[])
        d=contracts.initial(p,[dict(id="doc",pages=1)])
        d["plan"]={i:dict(mode="model",required=True,skill_id="s",check_id=i,label=i,skill="S") for i in ["s.keep","s.fix"]}
        keep=dict(check_id="s.keep",status="pass",basis="a"*769,evidence=[dict(file_id="doc",locator="title",observation="x")])
        bad=keep|dict(check_id="s.fix",status="uncertain")
        finding=dict(id="item",check_ids=["s.fix"],claim="review",impact="medium",action="verify")
        expert=dict(judgment="needs_review",summary="check",priority_ids=["item"],limitations=[],next_step="verify")
        original=dump(dict(checks=[keep,bad],findings=[finding],expert=expert))
        def fix(err):
            self.assertEqual(err["missing"],["s.fix"])
            self.assertTrue(err["required_summary"])
            return dump(dict(checks=[bad|dict(status="issue")],findings=[finding],expert=expert))
        with patch.object(dl,"tx"),patch.object(dl,"save"),patch.object(dl,"sealed",return_value=True),patch.object(dl,"emit"):
            dl.deliver("r",p,d,original,fix)
        self.assertEqual(d["checks"]["s.keep"],keep)
        self.assertEqual(d["warnings"],[])
        self.assertEqual(d["expert"],expert)
        self.assertTrue(d["correction"]["initial_warnings"])
        self.assertEqual(json.loads(original)["checks"][1]["status"],"uncertain")
