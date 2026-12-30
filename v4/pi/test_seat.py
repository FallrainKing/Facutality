"""Offline Pi lifecycle checks. Run next to seat.mjs after npm ci."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest


class Seat(unittest.TestCase):
    def execute(self, directory, mode):
        events = []
        with subprocess.Popen(["node", str(Path(__file__).with_name("seat.mjs"))],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as sdk:
            def send(**body):
                print(json.dumps(body), file=sdk.stdin, flush=True)
            send(dir=directory, model="fixture", context=4096, limit=512,
                 tools=[dict(name="read", description="fixture",
                             parameters=dict(type="object", properties={}))],
                 system="test", prompt="continue", compact=mode=="manual", keep=100)
            used = False
            for line in sdk.stdout:
                e = json.loads(line)
                events.append(e)
                if e["type"] == "model":
                    q = e["payload"]
                    if mode == "fault":
                        send(id=e["id"], error="fixture error")
                        continue
                    n = 3300 if mode=="auto" and not q["compact"] else 60
                    answer = [dict(type="text", text="memo" if q["compact"] else "done")]
                    if mode in ("first", "auto") and not used and not q["compact"]:
                        answer = [dict(type="toolCall", id="check", name="read", arguments={})]
                        used = True
                    send(id=e["id"], receipt="fixture", content=answer,
                         usage=dict(input=n, output=12, totalTokens=n+12))
                elif e["type"] == "tool":
                    send(id=e["id"], text="record "*900)
            self.assertEqual(sdk.wait(timeout=6), int(mode=="fault"))
        self.assertEqual(events[0]["active"], ["read"])
        if mode != "fault":
            self.assertTrue(events[-1]["settled"])
            self.assertEqual(events[-1]["text"], "done")
        return events

    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first = self.execute(a, "first")
            second = self.execute(a, "manual")
            other = self.execute(b, "auto")
            self.assertEqual(first[0]["session"], second[0]["session"])
            self.assertNotEqual(first[0]["session"], other[0]["session"])
            self.assertEqual(first[-1]["entries"], second[0]["before"])
            self.assertEqual(other[0]["before"], 0)
            self.assertTrue(any(e.get("reason")=="manual" for e in second))
            self.assertTrue(any(e.get("reason")=="threshold" for e in other))
            self.assertFalse(any(e["type"]=="tool" for e in second))
            self.assertIn("memo", json.dumps([e for e in second
                if e["type"]=="model" and not e["payload"]["compact"]]))

    def test_failed_transport_is_not_a_delivery(self):
        with tempfile.TemporaryDirectory() as a:
            events = self.execute(a, "fault")
            self.assertEqual(events[-1]["type"], "failure")
            self.assertFalse(any(e["type"]=="final" for e in events))


if __name__ == "__main__":
    unittest.main()



class NativeImages(unittest.TestCase):
    def test_tool_pixels_and_reload(self):
        import base64,io
        from PIL import Image
        def png(color):
            buf=io.BytesIO()
            Image.new("RGB",(12,12),color).save(buf,format="PNG")
            return dict(type="image",data=base64.b64encode(buf.getvalue()).decode(),mimeType="image/png")
        with tempfile.TemporaryDirectory() as directory:
            for restored in [False,True]:
                with subprocess.Popen(["node", str(Path(__file__).with_name("seat.mjs"))],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,text=True) as sdk:
                    def send(**body):
                        print(json.dumps(body), file=sdk.stdin, flush=True)
                    send(dir=directory, model="fixture",context=131072,limit=8192,vision=True,
                         tools=[dict(name="view",description="fixture",parameters=dict(type="object",properties={}))],
                         system="test",prompt="compare")
                    turns=0
                    for line in sdk.stdout:
                        event=json.loads(line)
                        if event["type"]=="model":
                            images=[p for m in event["payload"]["messages"] if m["role"]=="toolResult"
                                    for p in m["content"] if p["type"]=="image"]
                            self.assertEqual(len(images),3 if restored else turns)
                            turns+=1
                            answer=[dict(type="text",text="done")] if restored or turns>3 else [
                                dict(type="toolCall",id=str(turns),name="view",arguments={})]
                            send(id=event["id"],content=answer,usage=dict(input=123,output=10,totalTokens=133))
                        elif event["type"]=="tool":
                            send(id=event["id"],text="receipt",images=[png(["red","blue","green"][turns-1])])
                    self.assertEqual(sdk.wait(timeout=6),0)
                    self.assertEqual(turns,1 if restored else 4)
