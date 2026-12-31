import unittest
import chair

TEAM=[dict(name="A", id="1", role="method"),dict(name="B",id="2",role="data")]


class TestChair(unittest.TestCase):
    def test_partial(self):
        tasks,gaps,note,_=chair.plan('{"A":"check method"}</｜｜DSML｜｜ calls>',TEAM,{})
        self.assertEqual(tasks["1"],"check method")
        self.assertEqual(gaps,["B"])
        self.assertIn("data", tasks["2"])
        self.assertFalse(note)

    def test_quotes(self):
        result,_,mode=chair.route('{"name":"B","question":"Check "a:b" again."}',TEAM,None)
        self.assertEqual(mode,"quoted")
        self.assertEqual(result["text"],'Check "a:b" again.')
        self.assertEqual(result["expert_id"],"2")

    def test_invalid(self):
        for raw in ('ask @B','{"name":"Unknown","question":"x"}', '{"name":"A","name":"B","question":"x"}',
                    '{"name":"A","question":"x","other":"y"}', '{"name":"A","question":2}',
                    '{"name":"A","question":"x"}{}','{not-json}', '{"name":"B","question":""}'):
            self.assertEqual(chair.route(raw,TEAM,None),(None,raw,"pending"))
        self.assertEqual(chair.route("{}",TEAM,None)[2],"skip")

    def test_saved(self):
        tasks,gaps,_,_=chair.plan('{"A":"other","B":"check"}',TEAM,{"1":"saved"})
        self.assertEqual(tasks,{"1":"saved","2":"check"})
        self.assertFalse(gaps)
        action=chair.action("request_review",dict(expert_id="1",question="verify"),TEAM)
        self.assertEqual(chair.route("请核查",TEAM,action),(action,"请核查","native"))
        self.assertIsNone(chair.action("assign_task",dict(expert_id="chair",task="t"),TEAM))

    def test_no_action_from_quoted_example(self):
        raw='Do NOT send {"name":"B","question":"question"}'
        self.assertEqual(chair.route(raw,TEAM,None),(None,raw,"pending"))

    def test_extra_key_keeps_known_assignment(self):
        tasks,gaps,_,_=chair.plan('{"A":"valid","Unknown":"other"}',TEAM,{})
        self.assertEqual(tasks["1"],"valid")
        self.assertEqual(gaps,["B"])
        self.assertEqual(set(tasks),{"1","2"})

    def test_fence(self):
        obj, note, _=chair.decode('```json\n{"A":"xyz"}\n```')
        self.assertEqual(obj,{"A":"xyz"})
        self.assertFalse(note)
