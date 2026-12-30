"""Regression: the real CrewAI executor must own each tool turn.

Only the remote model transport and isolated workspace are simulated.
"""

import json
import unittest
from unittest.mock import MagicMock

from crewai import Agent, BaseLLM
from crewai.tools.agent_tools.agent_tools import AgentTools

from test_agent_tools import make_box


class NativeExecution(unittest.TestCase):
    def test_native_delegation_receipt_and_private_history(self):
        calls = []

        class Provider(BaseLLM):
            def supports_function_calling(self):
                return True

            def call(self, messages, **kwargs):
                calls.append((self.model, messages))
                if any(x["role"] == "tool" for x in messages):
                    return self.model + " OK"
                if self.model == "delegate":
                    return [
                        dict(
                            id="r1",
                            type="function",
                            function=dict(
                                name="read",
                                arguments=json.dumps(dict(path="input/file.txt")),
                            ),
                        )
                    ]
                return [
                    dict(
                        id="d1",
                        type="function",
                        function=dict(
                            name="delegate_work_to_coworker",
                            arguments=json.dumps(
                                dict(
                                    coworker="校对助手",
                                    task="review",
                                    context="read file",
                                )
                            ),
                        ),
                    )
                ]

        box = make_box()
        box.workspace = MagicMock()
        box.workspace.call.return_value = dict(ok=True, text="private evidence")
        peer = box.fork("校对助手")
        child = Agent(
            role="校对助手",
            goal="review",
            backstory="review",
            llm=Provider(model="delegate"),
            tools=peer.tools(),
            cache=False,
            max_retry_limit=0,
            allow_delegation=False,
        )
        expert = Agent(
            role="专家",
            goal="review",
            backstory="review",
            llm=Provider(model="main"),
            tools=box.tools() + AgentTools([child]).tools(),
            cache=False,
            max_retry_limit=0,
            allow_delegation=True,
        )
        self.assertEqual(expert.kickoff("Review a file").raw, "main OK")
        self.assertEqual(
            [x[0] for x in calls], ["main", "delegate", "delegate", "main"]
        )
        self.assertIn("private evidence", str(calls[2][1]))
        self.assertNotIn("private evidence", str(calls[3][1]))
        self.assertIn("delegate OK", str(calls[3][1]))
        box.workspace.call.assert_called_once()
        self.assertEqual(box.data["receipts"][0]["session"], "校对助手")

    def test_framework_round_trip(self):
        requests = []

        class Provider(BaseLLM):
            def supports_function_calling(self):
                return True

            def call(self, messages, tools=None, **kwargs):
                requests.append((messages, tools))
                if len(requests) == 1:
                    return [
                        dict(
                            id="read1",
                            type="function",
                            function=dict(
                                name="read",
                                arguments=json.dumps(dict(path="input/report.txt")),
                            ),
                        )
                    ]
                return "reviewed"

        box = make_box()
        box.workspace = MagicMock()
        box.workspace.call.return_value = dict(ok=True, text="unique workspace value")
        expert = Agent(
            role="Reviewer",
            goal="Inspect a file",
            backstory="Reviewer",
            llm=Provider(model="offline"),
            tools=box.tools(),
            cache=False,
            max_retry_limit=0,
        )
        answer = expert.kickoff("Read the document").raw
        self.assertEqual(answer, "reviewed")
        self.assertEqual(len(requests), 2)
        self.assertIn("read", {t["function"]["name"] for t in requests[0][1]})
        results = [m for m in requests[-1][0] if m["role"] == "tool"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["tool_call_id"], "read1")
        self.assertIn("unique workspace value", results[0]["content"])
        box.workspace.call.assert_called_once_with(
            "read", path="input/report.txt", offset=0, limit=6000
        )
        self.assertEqual(len(box.data["receipts"]), 1)
        self.assertEqual(box.data["receipts"][0]["status"], "done")


if __name__ == "__main__":
    unittest.main()
