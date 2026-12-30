"""Team settings, sharing and execution without a database or model provider."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch


def require(ok, message="invalid", code=422):
    if not ok:
        raise ValueError(message)
    return ok


def offline_modules():
    db = SimpleNamespace(
        require=require,
        check=require,
        tx=nullcontext,
        json=json,
        dump=json.dumps,
        one=Mock(return_value=None),
        rows=Mock(return_value=[]),
        run=Mock(),
        emit=Mock(),
        trace=Mock(),
        now=Mock(),
        uid=Mock(),
        asset=None,
        create=None,
        sha=Mock(return_value="digest"),
    )
    flow = SimpleNamespace(Flow=object, listen=lambda *_: lambda f: f)
    flow.start = flow.listen
    stubs = {
        "db": db,
        "provider5": Mock(),
        "round_agents": Mock(),
        "contracts": SimpleNamespace(manifest=lambda _: None),
        "skill_packages": SimpleNamespace(execution_skill=None, unpack=None),
        "fastapi": SimpleNamespace(APIRouter=None, Response=None),
        "crewai": SimpleNamespace(Agent=object, BaseLLM=object),
        "crewai.flow.flow": flow,
        "deliveries": SimpleNamespace(
            begin=lambda *_: {"delivered": False}, deliver=lambda *args: args[-1]
        ),
    }
    for name in ("spaces", "notices", "agent_tools", "legacy_events", "httpx"):
        stubs[name] = SimpleNamespace()
    with patch.dict(sys.modules, stubs), patch("logging.getLogger"):
        for name in ("governance", "resources", "plaza", "runner"):
            sys.modules.pop(name, None)
        import governance
        import plaza
        import resources
        import runner

        return governance, resources, plaza, runner


governance, resources, plaza, runner = offline_modules()


class TeamTests(TestCase):
    def setUp(self):
        self.people = [f"reviewer{i}" for i in range(12)]
        self.resolve = Mock()
        self.enterContext(patch.object(governance, "resolve", self.resolve))

    def clean(self, **settings):
        data = {"host": "chair", "experts": self.people} | settings
        return resources.clean(None, "owner", "team", {"data": data})

    def test_defaults_and_references(self):
        team = self.clean()
        self.assertEqual((team["rounds"], team["parallel"]), (3, 5))
        self.assertEqual(team["experts"], self.people)
        self.assertEqual(
            [call.args[2:] for call in self.resolve.call_args_list],
            [(name, "expert") for name in self.people + ["chair"]],
        )
        self.assertEqual(self.clean(rounds="1", parallel="17")["parallel"], 17)

    def test_invalid_settings(self):
        for key in ("rounds", "parallel"):
            for value in (0, -1, True, None, 1.5, "", "0", "1.5", [], {}):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.clean(**{key: value})
        for experts in ([], ["a", "a"], ["chair"], ["a", None], "a"):
            with self.subTest(experts=experts), self.assertRaises(ValueError):
                self.clean(experts=experts)

    def test_release_install_and_snapshot(self):
        team = self.clean(rounds=20, parallel=1000)
        assets = {}

        def create(c, owner, kind, name, data):
            assets[name] = {"kind": kind, "name": name, "rev": 1, "data": data}
            return name

        create(None, "owner", "team", "team", team)
        create(None, "owner", "skill", "skill", {"prompt": "review"})
        for name in self.people + ["chair"]:
            create(None, "owner", "expert", name, {"role": name, "skills": ["skill"]})
        with patch.object(plaza, "asset", lambda c, owner, key, kind: assets[key]):
            body = plaza.package(None, "owner", "team")
        assets.clear()
        with (
            patch.object(
                plaza, "public", return_value={"body": body, "digest": "digest"}
            ),
            patch.object(plaza, "create", create),
        ):
            key = plaza.install(None, "reader", "release")
        self.assertEqual(assets[key]["data"], team)
        self.resolve.return_value = assets[key]
        with (
            patch.object(governance, "one", return_value={"prefs": "{}"}),
            patch.object(governance, "profile", lambda c, o, i: {"name": i}),
            patch.object(governance, "bind", lambda c, o, p, *_: p),
        ):
            snap = governance.snapshot(None, "reader", key)
        self.assertEqual([p["name"] for p in snap["experts"]], self.people)
        self.assertEqual((snap["rounds"], snap["parallel"]), (20, 1000))

    def test_review_workers_and_rounds(self):
        meeting = runner.Round()
        meeting.host = {"name": "chair"}
        meeting.r, meeting.files = "room", []
        meeting.people = [{"id": name, "name": name} for name in self.people]
        meeting.tasks = {name: "review" for name in self.people}
        meeting.ask = lambda p, *_: p["name"]
        for parallel, workers in ((7, 7), (1000, len(self.people))):
            meeting.t = self.clean(rounds=8, parallel=parallel)
            with (
                patch.object(runner, "gate"),
                patch.object(
                    runner, "ThreadPoolExecutor", wraps=ThreadPoolExecutor
                ) as pool,
            ):
                meeting._independent()
            pool.assert_called_once_with(max_workers=workers)
            self.assertEqual(list(meeting.notes), self.people)
            self.assertEqual(meeting.t["parallel"], parallel)

        meeting.consume = Mock()
        route = json.dumps({"name": self.people[0], "question": "check"})
        meeting.ask = Mock(side_effect=[route, "reply"] * 7)
        meeting._exchange()
        self.assertEqual(meeting.notes["交叉核查7"]["答复"], "reply")
        meeting.ask = Mock(return_value="{}")
        meeting._exchange()
        meeting.ask.assert_called_once()


if __name__ == "__main__":
    main()
