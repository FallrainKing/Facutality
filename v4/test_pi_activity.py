"""Exercise a real Pi session with deterministic provider responses, no production room."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pi_bridge as bridge


class Actions(list):
    caption = ""


class PiActivity(unittest.TestCase):
    @unittest.skipUnless(Path("/opt/pi/seat.mjs").exists(), "needs the Pi worker")
    def test_summary_defers_interruption_and_publishes_safe_activity(self):
        p = dict(name="chair", role="moderator", id="chair", model="demo",
                 modelRev=1, skills=[], vision=False)
        flow = SimpleNamespace(r="test", host=p, people=[], owner="test")
        public = MagicMock(id="chair", people={"chair":"chair"})
        public.name = "chair"
        public.private = False
        public.pin.side_effect = lambda key,value: value
        public.context.side_effect = [("", 0), ("NEW-QUESTION", 1)]
        public.call.return_value = "[]"
        requests = []

        def model(*args, **kw):
            requests.append(args[2])
            answer = "final"
            if len(requests) == 1:
                answer = Actions([dict(id="meeting", name="read_meeting", arguments={})])
            return answer, 10, "test", dict(input=8, output=2)

        with tempfile.TemporaryDirectory() as temp, patch.object(
            bridge, "Path", lambda *args: Path(temp)
        ), patch.object(bridge.meeting, "Minutes", return_value=public), patch.multiple(
            bridge, tx=MagicMock(), one=MagicMock(return_value=dict(n=0)),
            gate=MagicMock(), invoke=model, trace=MagicMock(), emit=MagicMock()
        ):
            text = bridge.run_seat(flow, p, "job", "summary",
                dict(model="demo", context=32000, limit=500), "summarize", {}, [])
            self.assertEqual(text, "final")
            self.assertNotIn("NEW-QUESTION", str(requests[1]))
            self.assertEqual(bridge.emit.call_args.args[2:5], ("pi.activity","chair","已查阅会议记录"))
            self.assertNotIn("NEW-QUESTION", str(bridge.emit.call_args))

    def test_phase_tools(self):
        for step in ("review-a", "dialog-1", "summary", "cross1", "follow"):
            names = {t["name"] for t in bridge.seat_tools(step, None)}
            self.assertIn("read_public", names)
            self.assertFalse(names.intersection({"exec", "write"}))
            seat = MagicMock()
            seat.available.return_value = ["fetch", "read"]
            names = {t["name"] for t in bridge.seat_tools(step, seat)}
            self.assertIn("fetch", names)
            self.assertNotIn("read_public", names)

    @unittest.skipUnless(Path("/opt/pi/seat.mjs").exists(), "needs Pi")
    def test_long_prompt_read_through_pi(self):
        p = dict(name="A",role="review",id="a",model="demo",modelRev=1,skills=[],vision=False)
        flow = SimpleNamespace(r="test",host=dict(name="Chair",id="host"),people=[p],owner="test")
        raw="甲"*65000+"MIDPOINT"+"乙"*(131072-65008)
        received=[]
        def model(*args, **kw):
            received.append(str(args[2]))
            if len(received)==1:
                answer=Actions([dict(id="chunk",name="read_task",arguments={"source":"task","offset":65000})])
            else: answer="delivered"
            return answer,10,"test",dict(input=8,output=2)
        with tempfile.TemporaryDirectory() as temp, patch.object(bridge,"Path",lambda *a:Path(temp)), patch.multiple(
            bridge,tx=MagicMock(),one=MagicMock(return_value=dict(n=0)),gate=MagicMock(),invoke=model,trace=MagicMock(),emit=MagicMock()
        ),patch.object(bridge.meeting,"gate",MagicMock()):
            answer=bridge.run_seat(flow,p,"job","review-a",dict(model="demo",context=131072,limit=16384),raw,{},[])
            self.assertEqual(answer,"delivered")
            self.assertNotIn("MIDPOINT",received[0])
            self.assertIn("MIDPOINT",received[1])
