"""Offline AG-UI integration tests. No DB, model, browser, or real material."""
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from ag_ui.core import RunAgentInput
from fastapi import HTTPException


spec = importlib.util.spec_from_file_location("meeting_fixture", Path(__file__).with_name("meeting_feed.py"))
feed = importlib.util.module_from_spec(spec)
db = types.ModuleType("db")
for name in ("check", "one", "require", "room", "rows", "tx", "user", "trace"):
    setattr(db, name, Mock())
db.dump = json.dumps


def required(condition):
    if not condition:
        raise HTTPException(422, "invalid")


db.require = required
with patch.dict(sys.modules, db=db):
    spec.loader.exec_module(feed)


def item(seq, kind, body="", **meta):
    return dict(seq=seq, kind=kind, body=body, actor="Test", meta=meta, ts=seq * 100)


def events(head, items, changes, counts, steps):
    return [json.loads(feed.ENCODER.encode(e)[6:])
            for e in feed._project(head, items, changes, counts, steps)]


def input_data(props, messages=None):
    return RunAgentInput(thread_id="thread", run_id="run", messages=messages or [],
                         forwarded_props=props)


class MeetingTests(unittest.IsolatedAsyncioTestCase):
    head = dict(more=False, status="running", seq=2, version=1)

    def test_delivery_reconnect_and_interleaved_steps(self):
        steps = {}
        ev = events(self.head, [item(1,"model.start",step="review",call="x"),
                                item(2,"model.start",step="review",call="y")], {}, {}, steps)
        self.assertEqual(len(steps), 2)
        self.assertNotEqual(ev[0]["stepName"], ev[1]["stepName"])
        ev = events(self.head, [item(3,"model.end",step="review",call="y")], {}, {}, steps)
        self.assertEqual(ev[0]["type"], "STEP_FINISHED")
        self.assertEqual(list(steps), ["x"])
        ev = events(self.head, [item(4,"model.end",step="review",call="x")], {}, {}, {})
        self.assertEqual([e["type"] for e in ev], ["STEP_STARTED","STEP_FINISHED","STATE_DELTA"])
        self.assertTrue(ev[0]["metadata"]["resumed"])
        ev = events(dict(self.head,status="stopped"), [], {}, {}, steps)
        self.assertTrue(ev[0]["metadata"]["detached"])
        self.assertFalse(steps)

    def test_progress_suffix_tool_and_long_message(self):
        message = "A" * 2399
        counts = {"run": 3}
        change = {"native": [dict(id="run",progress=[0,1,2,3,4])],
                  "reports":[dict(version=1, body="data")]}
        ev = events(self.head, [item(5,"native.progress",tool="read",action_id="a",status="done"),
                               item(6,"reply",message)], change, counts, {})
        self.assertEqual([e["type"] for e in ev[:4]],
                         ["TOOL_CALL_START","TOOL_CALL_ARGS","TOOL_CALL_END","TOOL_CALL_RESULT"])
        self.assertEqual(json.loads(ev[3]["content"]), {"actor":"Test","ok":True})
        self.assertEqual("".join(e["delta"] for e in ev if e["type"]=="TEXT_MESSAGE_CONTENT"),message)
        self.assertEqual(ev[-2]["name"], "report.available")
        batch=ev[-1]["delta"][0]["value"]
        self.assertEqual(batch["native"][0]["progress"], [3,4])
        self.assertEqual(batch["events"][-1]["body"], "")
        self.assertEqual(batch["events"][-1]["messageId"], "meeting-6")
        self.assertEqual(counts["run"], 5)

    def test_deny_replay_as_command_and_ignore_identity_fields(self):
        opts = {"op":"say","cmd":"a"*24,"owner":"not-trusted","role":"root"}
        data = input_data({"action":opts}, [{"role":"user","id":"q","content":"hello"}])
        self.assertEqual(feed._command(data),{"cmd":"a"*24,"op":"say","text":"hello"})
        for wrong in ({"op":"stop","cmd":"a"*24}, {"op":"say","cmd":"short"}):
            data.forwarded_props={"action":wrong}
            with self.assertRaises(HTTPException):
                feed._command(data)
        with self.assertRaises(HTTPException):
            feed._command(input_data({"action":opts}))

    async def test_long_session_never_signals_premature_completion(self):
        request = types.SimpleNamespace(cookies={},is_disconnected=AsyncMock(return_value=False))
        data = input_data({"after":12})
        samples = [(dict(self.head, seq=12,status="paused"),[],{})]*255
        samples.append((dict(self.head,seq=13,status="complete"),[item(13,"report","ok")],{}))
        with patch.object(feed,"run_in_threadpool", AsyncMock(side_effect=samples)) as call, \
                patch.object(feed.asyncio,"sleep",AsyncMock()):
            frames = [json.loads(e[6:]) async for e in feed._subscription(request,"r",data)
                      if e.startswith("data: ")]
        self.assertEqual(call.await_count,256)
        self.assertEqual(call.await_args_list[0].args[3],12)
        self.assertEqual([f["type"] for f in frames].count("RUN_FINISHED"),1)
        self.assertEqual(frames[-1]["result"]["status"],"complete")

    async def test_revocation_and_disconnect(self):
        request = types.SimpleNamespace(cookies={},is_disconnected=AsyncMock(return_value=False))
        data = input_data({})
        with patch.object(feed,"run_in_threadpool", AsyncMock(side_effect=HTTPException(403))):
            frames = [json.loads(e[6:]) async for e in feed._subscription(request,"r",data)]
        self.assertEqual(frames[-1]["type"], "RUN_ERROR")
        self.assertEqual(frames[-1]["code"], "ACCESS")
        request.is_disconnected.return_value=True
        frames = [json.loads(e[6:]) async for e in feed._subscription(request,"r",data)]
        self.assertNotIn("RUN_FINISHED",[f["type"] for f in frames])

    def test_shared_projection_hides_provider_receipts(self):
        def one(c, sql, *args):
            if "select status" in sql:
                return dict(owner="owner",status="running",version=1,updated=1)
            if "coalesce" in sql:
                return dict(n=1)
            raise AssertionError(sql)
        def rows(c,sql,*args):
            if "from timeline" in sql:
                return [dict(item(4,"model.end"),meta=json.dumps(dict(call="test",request="private")))]
            if "from calls" in sql:
                return [dict(id="test",receipt="private",details=json.dumps(dict(input=33,key="secret")))]
            raise AssertionError(sql)
        with patch.object(feed,"one",one), patch.object(feed,"rows",rows), patch.dict(sys.modules, db=db, deliveries=Mock(sealed=lambda *_:False)):
            snapshot=feed._fields(None,"r",{"id":"reader"},3,1,{"revision":1})
        self.assertNotIn("secret",json.dumps(snapshot))
        self.assertNotIn("private",json.dumps(snapshot))
        self.assertIn("33",json.dumps(snapshot))


if __name__ == "__main__":
    unittest.main()
