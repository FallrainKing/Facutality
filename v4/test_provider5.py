"""Offline probes with CrewAI's real agent and native SDKs, no external calls."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from importlib import util
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from crewai import Agent
from crewai.tools import tool
from crewai.utilities.exceptions.context_window_exceeding_exception import (
    LLMContextLengthExceededError,
)
import httpx


def module():
    # The live db module requires deployment secrets even on import.
    stubs = SimpleNamespace(
        dump=json.dumps,
        json=json,
        base64=base64,
        Path=Path,
        destination=lambda d: (
            "https://test.invalid/custom/v1/"
            + {
                "chat": "chat/completions",
                "responses": "responses",
                "messages": "messages",
            }[d["protocol"]]
        ),
        require=lambda ok, why: None if ok else (_ for _ in ()).throw(ValueError(why)),
        HTTPException=RuntimeError,
        uid=lambda: "call",
        now=lambda: 1,
        sha=lambda _: "hash",
        one=Mock(return_value=None),
        tx=nullcontext,
        time=Mock(),
        governance=Mock(),
        model=Mock(),
        asset=lambda *_: {"data": {}},
        check=Mock(),
        run=Mock(),
        emit=Mock(),
        cipher=Mock(),
    )
    spec = util.spec_from_file_location(
        "isolated_provider", Path(__file__).with_name("provider5.py")
    )
    provider = util.module_from_spec(spec)
    with patch.dict(sys.modules, resources=stubs):
        spec.loader.exec_module(provider)
    provider.cipher.decrypt.return_value = b"test-key"
    return provider


class MeteredAgent(unittest.TestCase):
    def setUp(self):
        self.provider = module()
        self.provider.gate = Mock()
        self.config = dict(
            protocol="responses",
            model="model-test",
            context=128000,
            limit=4096,
            vision=True,
            auto=True,
        )
        self.provider.model.return_value = dict(data=self.config, rev=1, cred="opaque")
        self.received = []
        self.view = []
        self.seen = []
        self.problem = None
        client = httpx.Client
        factory = lambda **kw: client(**(kw | dict(transport=httpx.MockTransport(self.handler))))
        # SDKs type-check their client against the original class.
        self.enterContext(
            patch.object(
                self.provider,
                "httpx",
                SimpleNamespace(**(vars(httpx) | dict(Client=factory))),
            )
        )
        self.gateway = self.provider.Gateway(
            "o",
            "room",
            "j",
            "tool-abc",
            dict(name="Reviewer", model="model", modelRev=1, vision=True),
            {},
            context=128000,
            model_name="model-test",
            take_views=self.views,
        )

    def views(self):
        result = self.view.copy()
        self.view.clear()
        return result

    def handler(self, req):
        request = json.loads(req.content)
        self.received.append(request)
        if self.problem:
            return httpx.Response(self.problem[0], json={"error": self.problem[1]})
        args = '{"n":2}'
        p = self.config["protocol"]
        first = len(self.received) == 1
        call = {"id": "call-one", "name": "sample", "arguments": args}
        obj = dict(
            id="reply-id",
            model="model-real",
            usage=dict(input_tokens=4, output_tokens=6),
        )
        if p == "responses":
            obj.update(
                output=[
                    {
                        "type": "function_call",
                        **call,
                        "id": "fc-id",
                        "call_id": "call-one",
                    }
                ]
                if first
                else [
                    dict(
                        type="message", content=[dict(type="output_text", text="Done.")]
                    )
                ]
            )
        if p == "chat":
            obj.update(
                choices=[
                    dict(
                        message={
                            "tool_calls": [
                                dict(
                                    id="call-one",
                                    type="function",
                                    function={"name": "sample", "arguments": args},
                                )
                            ]
                        }
                        if first
                        else {"content": "Done."}
                    )
                ]
            )
        if p == "messages":
            obj.update(
                content=[
                    dict(type="tool_use", id="call-one", name="sample", input={"n": 2})
                ]
                if first
                else [dict(type="text", text="Done.")]
            )
        return httpx.Response(200, json=obj)

    def check_agent(self, protocol):
        self.config["protocol"] = protocol

        @tool("sample")
        def work(n: int, offset: int = 1) -> str:
            """Add one to the provided number."""
            self.seen.append(n)
            self.view.append(b"samplejpeg")
            return str(n + offset)

        agent = Agent(
            role="Reviewer",
            goal="Inspect",
            backstory="Review",
            llm=self.gateway,
            tools=[work],
            allow_delegation=False,
            max_retry_limit=0,
            verbose=False,
        )
        answer = agent.kickoff("Run sample once.")
        self.assertEqual(answer.raw, "Done.")
        self.assertEqual(self.seen, [2])
        self.assertEqual(len(self.received), 2)
        self.assertTrue(self.received[0]["tools"])
        schema = self.received[0]["tools"][0]
        fn = schema.get("function", schema)
        self.assertFalse(fn.get("strict"))
        self.assertEqual(
            fn.get("parameters", fn.get("input_schema"))["required"], ["n"]
        )
        if protocol == "responses":
            self.assertNotIn("instructions", self.received[0])
            self.assertEqual(self.received[0]["input"][0]["role"], "system")
            self.assertFalse(self.received[0]["store"])
            self.assertFalse(self.received[0]["stream"])
        body = json.dumps(self.received[1], ensure_ascii=False)
        self.assertIn("call-one", body)
        self.assertNotIn("fc-id", body)
        self.assertIn("c2FtcGxlanBlZw==", body)
        self.assertEqual(self.gateway.get_token_usage_summary().total_tokens, 20)
        self.assertEqual(self.provider.run.call_count, 4)
        first = self.provider.run.call_args_list[1].args
        self.assertEqual(first[3:5], ("model-real", 10))
        self.assertEqual(first[-3], "reply-id")
        self.assertEqual(json.loads(first[-2])["tool_call_ids"], ["call-one"])
        self.assertEqual(self.provider.run.call_args_list[2].args[6], "tool-abc-2")

    def test_chat(self):
        self.check_agent("chat")

    def test_responses(self):
        self.check_agent("responses")

    def test_messages(self):
        self.check_agent("messages")

    def test_crew_delegates_and_returns_the_native_tool_receipt(self):
        from test_agent_tools import make_box, stub

        with patch.dict(sys.modules, db=stub):
            import round_agents

        box = make_box()
        box.workspace = Mock()
        box.workspace.call.return_value = {"ok": True, "code": 0, "stdout": "receipt"}
        profile = dict(box.p, role="Reviewer", model="model", modelRev=1)
        peer = box.fork("协作助手")
        gateway = self.provider.Gateway(
            "owner",
            "room",
            "job",
            "peer-abc",
            profile,
            {},
            context=128000,
            model_name="model-test",
            take_views=peer.take_views,
        )
        agent = round_agents.make_agent(profile, self.gateway, box)
        helper = round_agents.make_agent(profile, gateway, peer, helper=True)
        agent.tools.extend(agent.get_delegation_tools([helper]))

        def delegated_call(req):
            turn = len(self.received)
            self.received.append(json.loads(req.content))
            if turn == 0:
                method, args = (
                    "delegate_work_to_coworker",
                    {
                        "coworker": helper.role,
                        "context": "fixture",
                        "task": "Check evidence",
                    },
                )
            elif turn == 1:
                method, args = "exec", {"command": "echo evidence"}
            if turn < 2:
                message = dict(
                    type="function_call",
                    call_id=f"call-{turn}",
                    name=method,
                    arguments=json.dumps(args),
                )
            else:
                message = dict(
                    type="message",
                    content=[
                        dict(
                            type="output_text",
                            text="helper answer" if turn == 2 else "done",
                        )
                    ],
                )
            return httpx.Response(
                200, json=dict(id=f"receipt-{turn}", output=[message])
            )

        self.handler = delegated_call
        result = round_agents.run_agent(agent, "Delegate", "room", "job", "review")
        self.assertEqual(result, "done")
        self.assertEqual(len(self.received), 4)
        self.assertIn("<skills>", self.received[0]["input"][0]["content"])
        self.assertNotIn(
            "delegate_work_to_coworker", [t["name"] for t in self.received[1]["tools"]]
        )
        self.assertEqual(self.received[2]["input"][-1]["call_id"], "call-1")
        self.assertIn("receipt", self.received[2]["input"][-1]["output"])
        self.assertEqual(self.received[3]["input"][-1]["call_id"], "call-0")
        self.assertEqual(self.received[3]["input"][-1]["output"], "helper answer")

    def test_context_rejected(self):
        self.problem = (400, "context_length_exceeded")
        with self.assertRaises(LLMContextLengthExceededError):
            self.gateway.call("inspect")
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.provider.run.call_args.args[2], "failed")

    def _framework_context_case(self, permanent=False):
        """A missed provider limit must enter CrewAI's own summarizer."""
        runs = []

        @tool("sample")
        def work(n: int) -> str:
            """Produce a traceable tool receipt."""
            runs.append(n)
            self.view.append(b"once")
            return "evidence " * 500

        normal = self.handler

        def respond(req):
            data = json.loads(req.content)
            if len(self.received) > 8:
                # Only a broken regression could reach this fake-server guard.
                return httpx.Response(422, json={"error": "fixture exhausted"})
            if not self.received:
                return normal(req)
            self.received.append(data)
            summary = not data.get("tools")
            if not summary and (permanent or len(self.received) == 2):
                return httpx.Response(
                    400, json={"error": {"code": "context_length_exceeded"}}
                )
            reply = "<summary>kept</summary>" if summary else "finished"
            text = dict(type="output_text", text=reply)
            return httpx.Response(
                200,
                json=dict(id="reply", output=[dict(type="message", content=[text])]),
            )

        self.handler = respond
        agent = Agent(
            role="r",
            goal="test",
            backstory="expert",
            llm=self.gateway,
            tools=[work],
            respect_context_window=True,
            max_retry_limit=0,
            verbose=False,
        )
        if permanent:
            with self.assertRaisesRegex(self.provider.Fault, "摘要后输入未缩短"):
                agent.kickoff("inspect")
        else:
            self.assertEqual(agent.kickoff("inspect").raw, "finished")
        self.assertEqual(runs, [2])
        queued = [
            json.loads(c.args[-2])
            for c in self.provider.run.call_args_list
            if "insert into calls" in c.args[1]
        ]
        self.assertEqual(
            [item["context_summary"] for item in queued],
            [False, False, True, False] + ([True, False] if permanent else []),
        )
        self.assertEqual([item["image_count"] for item in queued[:4]], [0, 1, 0, 1])
        self.assertIn("evidence", json.dumps(self.received[2]))
        self.assertIn("kept", json.dumps(self.received[3]))

    def test_reactive_context_summary_can_finish(self):
        self._framework_context_case()

    def test_no_progress_after_context_rejection(self):
        self._framework_context_case(permanent=True)

    def test_parallel_request_ordinals(self):
        overlap = threading.Barrier(4, timeout=10)

        def on_start(*args, **kwargs):
            overlap.wait()

        # No tools in summary calls. Pre-fill the fixture's first (tool) result.
        self.received.append({})
        with patch.object(self.provider.Gateway, "_emit_call_started_event", on_start):
            with ThreadPoolExecutor(4) as pool:
                replies = list(pool.map(self.gateway.call, ["a", "b", "c", "d"]))
        self.assertEqual(replies, ["Done."] * 4)
        pairs = [
            (call.args[6], json.loads(call.args[-2])["turn"])
            for call in self.provider.run.call_args_list
            if "insert into calls" in call.args[1]
        ]
        self.assertEqual(sorted(pairs), [(f"tool-abc-{i}", i) for i in range(1, 5)])

    def test_pause_snapshot_once(self):
        provider = module()
        tools = SimpleNamespace(save_paused=Mock())
        provider.one.side_effect = [
            {"status": "paused"},
            {"status": "paused"},
            {"status": "running"},
        ]
        with patch.dict(sys.modules, agent_tools=tools):
            provider.gate("room")
        tools.save_paused.assert_called_once_with("room")
        self.assertEqual(provider.time.sleep.call_count, 2)

    def test_private_diagnosis(self):
        self.problem = (400, "Invalid schema for input_schema PRIVATE_VALUE")
        with self.assertRaisesRegex(self.provider.Fault, "工具参数") as error:
            self.gateway.call("inspect")
        self.assertNotIn("PRIVATE_VALUE", str(error.exception))
        self.assertNotIn("PRIVATE_VALUE", str(self.provider.run.call_args))
        self.assertEqual(len(self.received), 1)

    def test_no_reissue_429(self):
        self.problem = (429, "rate limit exceeded")
        with self.assertRaisesRegex(self.provider.Fault, "429"):
            self.gateway.call("inspect")
        self.assertEqual(len(self.received), 1)

    def test_no_replay_recorded_tool(self):
        self.provider.one.return_value = {
            "state": "ok",
            "details": '{"function_calls":1}',
        }
        with self.assertRaises(self.provider.Fault):
            self.gateway.call("inspect")
        self.assertEqual(self.received, [])


class CompanionText(unittest.TestCase):
    """A tool call and its visible evidence must survive subsequent calls."""

    def run_protocol(self, protocol):
        from test_agent_tools import stub
        with patch.dict(sys.modules, db=stub):
            import round_agents

        fixture = MeteredAgent()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.config["protocol"] = protocol
        bodies = fixture.received

        @tool("sample")
        def sample(n: int) -> str:
            """Record an observation for the next step."""
            if n == 1:
                fixture.view.extend([
                    dict(name="b.jpg",page=4,evidence_id="img-b",jpeg=b"firstpixels"),
                    dict(name="a.jpg",page=2,evidence_id="img-a",jpeg=b"otherpixels"),
                ])
            return "tool-receipt-" + str(n)

        def send(req):
            bodies.append(json.loads(req.content))
            n = len(bodies)
            assert n <= 3
            caption = "public-finding" if n == 2 else ("done" if n == 3 else "")
            cid = "opaque-call-" + str(n)
            args = {"n": n}
            out = dict(id=str(n),model="mock",usage=dict(input_tokens=5,output_tokens=3))
            if protocol == "responses":
                out["output"] = ([dict(type="message",content=[dict(type="output_text",text=caption)])] if caption else [])
                if n < 3:
                    out["output"].append(dict(type="function_call",name="sample",
                                              call_id=cid,id="fc_"+str(n),arguments=json.dumps(args)))
            elif protocol == "chat":
                msg = dict(content=caption)
                if n < 3:
                    msg["tool_calls"] = [dict(id=cid,type="function",function=dict(name="sample",arguments=json.dumps(args)))]
                out["choices"] = [dict(message=msg)]
            else:
                out["content"] = [dict(type="text", text=caption)] if caption else []
                if n < 3:
                    out["content"].append(dict(type="tool_use",id=cid,name="sample",input=args))
            return httpx.Response(200, json=out)

        real_client = httpx.Client
        def factory(**kwargs):
            return real_client(**(kwargs | dict(transport=httpx.MockTransport(send))))
        fixture.provider.httpx.Client = factory
        agent = round_agents.make_agent({"name":"test","role":"test","skills":[]}, fixture.gateway)
        agent.tools = [sample]
        self.assertEqual(agent.kickoff("initial-task").raw,"done")
        self.assertEqual(len(bodies), 3)
        second, third = [json.dumps(m, ensure_ascii=False) for m in bodies[1:]]
        self.assertLess(second.index("img-b"),second.index(base64.b64encode(b"firstpixels").decode()))
        self.assertLess(second.index("img-a"),second.index(base64.b64encode(b"otherpixels").decode()))
        self.assertIn("tool-receipt-1",third)
        self.assertIn("tool-receipt-2",third)
        self.assertIn("initial-task",third)
        self.assertNotIn(base64.b64encode(b"firstpixels").decode(),third)
        self.assertEqual(third.count("public-finding"),1)
        self.assertIsNone(fixture.gateway._pending_caption)

    def test_responses(self):
        self.run_protocol("responses")

    def test_chat(self):
        self.run_protocol("chat")

    def test_messages(self):
        self.run_protocol("messages")

    def test_native_preflight_uses_matching_provider_usage(self):
        fixture = MeteredAgent()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        g = fixture.gateway
        tools = [{"type":"function","function":{"name":"test"}}]
        history = [{"role":"tool","tool_call_id":"call-x","content":"evidence"}]
        g._metered_input = ("call-x",117000)
        self.assertTrue(g.is_context_window_overflowing_threshold(history,tools))
        self.assertFalse(g.is_context_window_overflowing_threshold("summary",tools))
        self.assertFalse(g.is_context_window_overflowing_threshold(history,[]))
        history[0]["tool_call_id"] = "other"
        self.assertFalse(g.is_context_window_overflowing_threshold(history,tools))
        self.assertEqual(fixture.received,[])

    def test_foreign_tool_id(self):
        fixture = MeteredAgent()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.gateway._pending_caption = (("call-a",),"finding")
        history = [{"role":"assistant","content":None,"tool_calls":[{"id":"call-b"}]}]
        fixture.gateway.complete_tool_message(history)
        self.assertIsNone(history[0]["content"])
        self.assertIsNone(fixture.gateway._pending_caption)


if __name__ == "__main__":
    unittest.main()
