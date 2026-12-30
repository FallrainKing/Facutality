"""Offline regression: real Pi history, transport conversion and lossless text."""
from pathlib import Path
from types import SimpleNamespace
import base64, json, unittest, tempfile
from unittest.mock import patch
import httpx
import pi_bridge as bridge
import provider5
from meeting_context import Minutes

class History(unittest.TestCase):
    def setUp(self):
        self.p=dict(name="host",id="host")
        self.flow=SimpleNamespace(r="test",host=self.p,people=[])

    def test_text(self):
        m=Minutes(self.flow,self.p,"summary")
        raw="前"*12279+"中尾"
        self.assertEqual(m.pin("task",raw),raw)
        self.assertEqual(json.loads(m.page("字"*9937+"末"))["text"][-1],"末")
        raw=("a\n🧭字"*32767)+"END!"
        self.assertEqual(len(raw),131072)
        m.pin("other",raw)
        self.assertEqual(m.sources["other"],raw)
        chunks=[]
        offset=0
        while offset is not None:
            item=json.loads(m.page(raw,offset))
            chunks.append(item["text"])
            offset=item["next"]
            self.assertEqual(item["complete"],offset is None)
        self.assertEqual("".join(chunks),raw)
        m.read=lambda after:[dict(seq=2,text="中"*3650+"end")]
        self.assertIn("end",m.context(0)[0])

    def test_image_history(self):
        q=dict(messages=[dict(role="user",content="compare")])
        for i,page in enumerate([7,8,9,7]):
            q["messages"].extend([
                dict(role="assistant",content=[dict(type="toolCall",id=str(i),name="view",arguments={"page":page})]),
                dict(role="toolResult",toolCallId=str(i),content=[
                    dict(type="text",text=json.dumps(dict(evidence_id=str(page),page=page))),
                    bridge.pi_image(("page%d!"%page).encode())])])
        for protocol in ("responses","chat","messages"):
            audit=[]
            msg=bridge.messages(q,protocol,audit)
            self.assertEqual([v["page"] for v in audit],[7,8,9])
            bodies=[]
            def check(req):
                bodies.append(req.content)
                return httpx.Response(200,json={})
            suffix=dict(responses="responses",chat="chat/completions",messages="messages")[protocol]
            config=dict(protocol=protocol,model="fixture",limit=4096)
            with patch.object(provider5,"destination",return_value="https://example.invalid/v1/"+suffix),httpx.Client(transport=httpx.MockTransport(check)) as c:
                provider5._complete(config,"fixture",msg,c)
            for i in (7,8,9):
                self.assertEqual(bodies[0].count(base64.b64encode(("page%d!"%i).encode())),1,protocol)
