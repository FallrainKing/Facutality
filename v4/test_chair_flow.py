"""Replay scheduling and manual handoff inside a rollback-only transaction."""
import contextlib
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import db
import api
import runner
import chair_actions, meeting_context
from db import uid, run, rows, one, dump


@unittest.skipUnless(os.getenv("FAC_TEST_ROLLBACK")=="1","needs current schema")
class ChairFlow(unittest.TestCase):
    def setUp(self):
        c = self.c = db.engine.connect()
        trans = c.begin()
        self.addCleanup(c.close)
        self.addCleanup(trans.rollback)

        @contextlib.contextmanager
        def scoped():
            yield c

        for mod in (api,runner,chair_actions,meeting_context):
            mock = patch.object(mod,"tx",scoped)
            mock.start()
            self.addCleanup(mock.stop)
        host, a, b = [dict(id=uid(),name=k,role=k,skills=[]) for k in ("chair","A","B")]
        room=uid()
        self.f = runner.Round()
        self.f.r, self.f.host, self.f.people = room, host, [a,b]
        self.f.t = dict(host=host,experts=[a,b],rounds=2)
        self.f.notes = {}
        run(c,"insert into rooms(id,owner,status,snap,files) values(%s,%s,'running',%s,'[]')",
            room,uid(),dump(self.f.t))

    def events(self, kind):
        return rows(self.c,"select * from timeline where room=%s and kind=%s",self.f.r,kind)

    def test_ledger(self):
        f=self.f
        a,b=f.people
        self.assertFalse(chair_actions.tools(f,a,"plan"))
        self.assertFalse(chair_actions.tools(f,f.host,"summary"))
        for p in (a,a,b):
            chair_actions.call(f,"plan","assign_task",dict(expert_id=p['id'],task=p['name']+" task"))
        self.assertEqual(len(self.events("chair.action")),2)
        with patch.object(runner.Round,"ask",return_value="all set"),patch.object(runner,"gate"):
            f._plan()
            f._plan()
        self.assertEqual(len(self.events("dispatch")),1)
        self.assertEqual(len(self.events("speech")),1)
        self.assertEqual(f.tasks[b["id"]],"B task")
        for p in (a,b):
            chair_actions.call(f,"route1","request_review",dict(expert_id=p['id'],question="first"))
        self.assertEqual(len(self.events("chair.action")),3)

    def test_degrade(self):
        f=self.f
        run(self.c,"insert into review_gates(room,stage) values(%s,'discussion')",f.r)
        body = "Please check @A or @B"
        with patch.object(runner.Round,"publish"),patch.object(runner.Round,"directed"),patch.object(
                runner.Round,"consume"),patch.object(runner.Round,"ask",side_effect=[body,"summary"]),patch.object(
                runner.Round,"finish") as finish:
            f._exchange()
            f._summary()
            self.assertIn("未执行",finish.call_args.args[0])
        self.assertEqual(self.events("chair.pending")[0]["body"],body)
        self.assertFalse(self.events("route"))
        self.assertFalse(self.events("cross"))
        pending=self.events("chair.pending")[0]["seq"]
        room=one(self.c,"select * from rooms where id=%s",f.r)
        room.update(status="complete",version=1)
        def prepare(c,a,x,files,kind):
            return dict(x,actor="A",model="fixture",skills=[],attachments=[])
        def submit(target,seq):
            return api.command(f.r,dict(op="supplement",cmd=uid(),text="verify",target=target,
                                       pending=seq,version=1),dict(display="owner"))
        target=f.people[0]["id"]
        with patch.object(api,"room",return_value=room),patch.object(api.governance,"prepare",prepare):
            for bad,seq in [(uid(),pending),(target,pending+1)]:
                with self.assertRaises(api.HTTPException):
                    submit(bad,seq)
            self.assertTrue(submit(target,pending)["ok"])
            with self.assertRaises(api.HTTPException):
                submit(target,pending)
        self.assertEqual(len(self.events("question")),1)

    def test_pi_review_tool_and_context(self):
        """Real Pi tool roundtrip with in-memory model replies and rollback-only minutes."""
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import pi_bridge
        if not Path("/opt/pi/seat.mjs").exists():
            self.skipTest("requires Pi")
        f=self.f
        f.owner=uid()
        host=f.host
        host.update(model="mock",modelRev=1,skills=[])
        candidate=f.people[0]
        marker="ONLY-ONE-EXPERT-OPINION"
        db.emit(self.c,f.r,"review",candidate["name"],marker,agent=candidate["id"])
        calls=[]
        class Actions(list):
            caption=""
        def mock(*args,**kwargs):
            calls.append(args[2])
            if len(calls)==1:
                answer=Actions([dict(id="test",name="request_review",
                    arguments='{"expert_id":"'+candidate["id"]+'","question":"Check "weighted" result"}')])
            else:
                answer="Review requested"
            return answer,22,uid(),dict(input=11,output=11)
        def ask(agent,step,prompt,*args):
            if step=="cross1":
                self.assertEqual(agent["id"],candidate["id"])
                self.assertIn("weighted", prompt)
                return "checked"
            return pi_bridge.run_seat(f,agent,uid(),step,dict(model="mock",context=64000,limit=800),prompt,{},[])
        with TemporaryDirectory() as temp, patch.object(pi_bridge,"Path",lambda *args:Path(temp)),patch.multiple(
                pi_bridge,tx=runner.tx,gate=lambda _:None,invoke=mock),patch.object(
                runner.Round,"ask",side_effect=ask),patch.object(runner.Round,"publish"),patch.object(
                runner.Round,"directed"),patch.object(runner.Round,"consume"):
            f._exchange()
        self.assertEqual(len(calls),2)
        self.assertEqual(dump(calls[0]).count(marker),1)
        self.assertEqual(len(self.events("chair.action")),1)
        self.assertEqual(self.events("route")[0]["body"],'@A Check "weighted" result')
        self.assertEqual(len(self.events("cross")),1)

    def test_crew_kickoff_to_persisted_report(self):
        """Real Flow + SQL. Stand in for expensive expert work and LLM responses."""
        import deliveries, contracts
        f=self.f
        f.j={"id":uid()}
        run(self.c,"insert into review_gates(room,stage) values(%s,'independent')",f.r)
        run(self.c,"insert into jobs values(%s,%s,'start','{}','working',%s)",f.j['id'],f.r,db.now())
        def independent():
            f.notes={}
            for p in f.people:
                d=contracts.initial(p,[])
                deliveries.deliver(f.r,p,d,"review "+p["name"])
                f.notes[p["name"]]="review "+p["name"]
        for mod in (deliveries,):
            fake=patch.object(mod,'tx',runner.tx)
            fake.start()
            self.addCleanup(fake.stop)
        def invoke(agent,step,*args):
            return dict(plan='{"A":"method"}</｜｜DSML｜｜ calls>',route1="Please ask @A or @B",summary="summary")[step]
        with patch.object(runner.Round,"ask",side_effect=invoke),patch.object(
                runner.Round,"_independent",side_effect=independent),patch.object(
                runner,"gate"),patch.object(runner.notices,"room_event"):
            f.fail=None
            f.kickoff()
            if f.fail:raise f.fail
        self.assertEqual(len(self.events("dispatch")),1)
        self.assertEqual(len(self.events("review")),2)
        self.assertEqual(len(self.events("chair.pending")),1)
        self.assertFalse(self.events("route"))
        self.assertEqual(len(self.events("report")),1)
        self.assertIn("未执行",one(self.c,"select body from outputs where room=%s",f.r)["body"])
        self.assertEqual(one(self.c,"select status from rooms where id=%s",f.r)["status"],"complete")
        self.assertEqual(one(self.c,"select state from jobs where room=%s",f.r)["state"],"done")
