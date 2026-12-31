"""Verify return of a prior text result using the real Pi SDK, no provider."""
import json, subprocess, tempfile, unittest
from pathlib import Path


class RecallTests(unittest.TestCase):
    def test_recall_after_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            for run, first in [('first',True),('first',False),('second',False)]:
                with subprocess.Popen(["node",str(Path(__file__).with_name("seat.mjs"))],
                                      stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
                    def send(**kw):
                        print(json.dumps(kw),file=proc.stdin,flush=True)
                    send(dir=directory,run=run,model='fixture',context=4096,limit=400,system='test',
                         prompt='check',compact=not first,keep=128,
                         tools=[dict(name=n,description=n,parameters=dict(type="object",properties={}))
                                for n in ("exec","recall")])
                    requested=False
                    received=False
                    for line in proc.stdout:
                        e=json.loads(line)
                        if e["type"]=="model":
                            ans=[dict(type="text",text="saved memo")]
                            if not requested and not e["payload"]["compact"]:
                                requested=True
                                ans=[dict(type="toolCall",id="execute" if first else "find"+run,
                                          name="exec" if first else "recall",arguments={})]
                            send(id=e["id"],content=ans,receipt="demo",usage=dict(input=10,output=2,totalTokens=12))
                        elif e["type"]=="tool":
                            if not first:
                                self.assertEqual(e['prior']['matches'],int(run=='first'))
                                if run=='first':self.assertIn('saved evidence',e['prior']['text'])
                            send(id=e['id'],text="sample",indexed=first,stage="saved evidence")
                            received=True
                    self.assertTrue(received)
                    self.assertEqual(proc.wait(timeout=5),0)
