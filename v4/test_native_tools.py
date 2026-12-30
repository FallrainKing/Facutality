"""Check CrewAI's actual tool-call conversion at the SDK boundary."""

import json
import unittest
from unittest.mock import patch

import httpx
from crewai.utilities.agent_utils import build_tool_calls_assistant_message

from test_provider5 import module


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.adapter = module()
        self.config = dict(
            model="sample",
            limit=256,
            _tools=[
                dict(
                    type="function",
                    function=dict(
                        name="read",
                        description="Read",
                        parameters=dict(
                            type="object", properties=dict(path=dict(type="string"))
                        ),
                    ),
                )
            ],
        )

    def request(self, protocol, body, messages=()):
        response = httpx.Response(200, json=body)
        with patch.object(self.adapter, "_complete", return_value=response):
            return self.adapter.request(
                self.config | {"protocol": protocol}, "", list(messages)
            )

    def test_tool_only(self):
        for extra in ({}, {"content": None}):
            native = dict(
                type="function",
                id="cx",
                function=dict(name="read", arguments='{"path":"a"}'),
            )
            result = self.request(
                "chat",
                dict(
                    choices=[dict(message=dict(tool_calls=[native], **extra))],
                    usage=dict(prompt_tokens=2, completion_tokens=3),
                    id="reply",
                ),
            )
            self.assertEqual(result[0], [native])
            self.assertEqual(result[2:4], (5, "reply"))
            self.assertEqual(result[4]["function_calls"], 1)

    def test_correlated_batch(self):
        block = [
            dict(
                type="function_call",
                id="fc-" + item,
                call_id="tool-" + item,
                name="read",
                arguments=json.dumps({"path": item}),
            )
            for item in ("a", "b")
        ]
        calls, *_, usage = self.request("responses", {"output": block})
        message, reported = build_tool_calls_assistant_message(calls)
        self.assertEqual([call["id"] for call in reported], ["tool-a", "tool-b"])
        self.assertEqual(usage["tool_call_ids"], ["tool-a", "tool-b"])
        self.assertEqual(
            json.loads(message["tool_calls"][1]["function"]["arguments"]), {"path": "b"}
        )
        history = [message] + [
            dict(role="tool", tool_call_id=x["id"], content="ok") for x in reported
        ]
        with self.assertRaises(self.adapter.Fault):
            self.request("responses", {"output": block}, history)
        with self.assertRaises(self.adapter.Fault):
            self.request("responses", {"output": [block[0], block[0]]})

    def test_missing_tool_id_or_no_tools_available(self):
        item = dict(type="tool_use", name="read", input={"path": "a"})
        with self.assertRaises(self.adapter.Fault):
            self.request("messages", {"content": [item]})
        self.config["_tools"] = []
        with self.assertRaises(self.adapter.Fault):
            self.request("messages", {"content": [item | {"id": "cx"}]})

    def test_connection_and_output_validation(self):
        for status, expected in (
            (307, "重定向"),
            (401, "401"),
            (429, "429"),
            (502, "502"),
        ):
            response = httpx.Response(status, text="private")
            with patch.object(self.adapter, "_complete", return_value=response):
                with self.assertRaisesRegex(self.adapter.Fault, expected) as result:
                    self.adapter.request(self.config | {"protocol": "chat"}, "", [])
                self.assertNotIn("private", str(result.exception))
        with self.assertRaises(self.adapter.Fault):
            self.request("responses", dict(status="incomplete"))


if __name__ == "__main__":
    unittest.main()
