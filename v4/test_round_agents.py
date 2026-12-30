"""Verify that the running path depends on native CrewAI, even for plain skills."""
import sys, unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from crewai import BaseLLM
from test_agent_tools import make_box
with patch.dict(sys.modules, {"db": SimpleNamespace(trace=Mock())}):
    from round_agents import make_agent, run_agent, crew_skills

class Transport(BaseLLM):
    def supports_function_calling(self):
        return True
    def call(self, messages, tools=None, **kw):
        self.inputs.append((str(messages), str(tools)))
        if any(msg["role"]=="tool" for msg in messages):
            return "deliver"
        return [dict(id="one", type="function", function=dict(name="list",arguments='{"path":"/work/input"}'))]

class Runtime(unittest.TestCase):
    def test_real_agent_and_receipt(self):
        skill = dict(name="test",prompt="Do {not} lose this marker", package=True)
        p = dict(name="member",role="test",skills=[skill,dict(skill,package=False)])
        def provider():
            llm = Transport(model="fake")
            llm.inputs = []
            return llm
        llm = provider()
        box = make_box()
        box.workspace = Mock()
        box.workspace.call.return_value = dict(ok=True,files=["a.txt"])
        observe = Mock()
        agent = make_agent(p,llm,box,observer=observe)
        peer = make_agent(p,provider(),box.fork("helper"),helper=True)
        agent.tools.extend(agent.get_delegation_tools([peer]))
        self.assertEqual(len(agent.skills),2)
        self.assertEqual(run_agent(agent,"test","r","j","s"), "deliver")
        self.assertIn("Do {not} lose this marker",llm.inputs[0][0])
        self.assertIn("delegate_work_to_coworker",llm.inputs[0][1])
        self.assertIn("a.txt",llm.inputs[1][0])
        self.assertEqual(len(llm.inputs),2)
        self.assertEqual(observe.call_count,2)
        self.assertTrue(all(type(c.args[0].executor).__name__=="AgentExecutor" for c in observe.call_args_list))

    def test_empty_and_duplicate_titles(self):
        self.assertEqual(crew_skills([]),[])
        skills=crew_skills([dict(name="同名",prompt=str(i)) for i in range(66)])
        self.assertEqual(len({s.name for s in skills}),66)

class Handoff(unittest.TestCase):
    def test_native_final_tool_does_not_create_another_llm_turn(self):
        class Finished(BaseLLM):
            def supports_function_calling(self):
                return True

            def call(self, messages, tools=None, **kwargs):
                self.n += 1
                if self.n > 1:
                    raise AssertionError("CrewAI did not finish")
                return [dict(id="tool-a", type="function", function=dict(
                    name="finish", arguments='{"summary":"final text","status":"partial","stage":"report"}'))]

        llm = Finished(model="mock")
        llm.n = 0
        profile = dict(name="tester",role="review",skills=[])
        agent = make_agent(profile,llm,make_box(entry=Mock()),handoff=True)
        self.assertTrue(next(x for x in agent.tools if x.name=="finish").result_as_answer)
        self.assertEqual(run_agent(agent,"test","r","j","s"),"[[partial]]\nfinal text")
        self.assertEqual(llm.n,1)

    def test_no_handoff_for_coworker_or_plain_chat(self):
        profile = dict(name="tester", role="review", skills=[])
        for box,helper in [(make_box(entry=Mock()),True),(None,False),(make_box(),False)]:
            agent = make_agent(profile,Transport(model="test"),box,helper=helper,handoff=helper)
            self.assertNotIn("finish",[t.name for t in agent.tools])
