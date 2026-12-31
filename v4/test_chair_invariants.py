"""Finite checks of the real chair resolver. No I/O or model requests."""
import itertools
import json
import unittest
import chair


class Invariants(unittest.TestCase):
    def test_bounded(self):
        count = 0
        for n in (1,2,3):
            team = [dict(id=str(i),name=f"E{i}",role=f"Role{i}") for i in range(n)]
            ids = {p["id"] for p in team}
            for flags in itertools.product(range(4),repeat=n):
                saved = {str(i):f"saved{i}" for i,b in enumerate(flags) if b & 1}
                legacy = {f"E{i}":f"legacy{i}" for i,b in enumerate(flags) if b & 2}
                for raw in (json.dumps(legacy), json.dumps(legacy|{"outsider":"bad"}),
                            "ordinary @E0 speech", "{broken", "", "[]"):
                    tasks,missing,note,_ = chair.plan(raw,team,saved)
                    self.assertEqual(set(tasks),ids)
                    self.assertTrue(all(t.strip() for t in tasks.values()))
                    self.assertTrue(all(tasks[k]==v for k,v in saved.items()))
                    self.assertEqual(tasks,chair.plan(raw,team,saved)[0])
                    self.assertNotIn("bad",tasks.values())
                    count+=1
            for p,addr,q in itertools.product([None,*team],["E0","E1","E2","outside","",None],["",None,"one",0,[]]):
                saved = None if p is None else dict(expert_id=p["id"],name=p["name"],text="done")
                raw = json.dumps(dict(name=addr,question=q))
                for text in (raw,"Do not send "+raw,raw+raw,"@E0", "{}", "not JSON"):
                    choice,note,mode=chair.route(text,team,saved)
                    if saved:
                        self.assertEqual(choice,saved)
                    elif text==raw and addr in [x["name"] for x in team] and q=="one":
                        self.assertIn(choice["expert_id"],ids)
                    else:
                        self.assertIsNone(choice)
                        self.assertEqual(mode,"skip" if text=="{}" else "pending")
                        if mode=="pending":
                            self.assertEqual(note,text)
                    count+=1
        print(f"Checked {count} finite cases")
