"""End-to-end CrewAI flow with deterministic provider responses, isolated MySQL only."""
from os import environ
from threading import Barrier
from unittest.mock import patch

import api
import governance
import agent_tools
import provider5
import runner
from db import init, tx, uid, run, rows, one, now, dump, json


def fixture():
    # No production data and no external model calls.
    assert environ.get("F5_DISPOSABLE") == "1", "disposable database only"
    init()
    ident = uid()
    u = dict(id=ident, lvl=1, level=1, display="test", space=ident)
    with tx() as c:
        run(c, "insert into members(id,name,display,pw,lvl,parent,prefs,ts) "
               "values(%s,%s,%s,'!',1,%s,'{}',%s)", ident, ident, ident, ident, now())
        governance.membership(c)

    def add(kind, title, **data):
        return api.save(dict(kind=kind, name=title, data=data, key="fixture"), u)["id"]

    model = add("model", "Mock", url="https://fixture.invalid", model="demo", protocol="chat")
    sk = add("skill", "Skill", prompt="Observe a structured fixture")
    chair, a, b = [add("expert", name, role="test", skills=[sk]) for name in ("Chair", "Alpha", "Beta")]
    team = add("team", "Panel", host=chair, experts=[a, b], parallel=2, rounds=2)
    start = uid()
    room = api.start_room(team, "Test", start, [], model, "[]", u)["id"]
    sync = Barrier(2, timeout=15)
    seen = []

    def reply(_profile, _key, messages):
        prompt = dump(messages)
        seen.append(prompt)
        if "逐一对团队" in prompt:
            answer = dump({"Alpha": "topic-a", "Beta": "topic-b"})
        elif "请自行核查" in prompt:
            sync.wait()
            if "topic-a" in prompt:
                assert prompt.count("inline-marker") == 1
                answer = "alpha-result"
            else:
                assert "topic-b" in prompt and "inline-marker" not in prompt
                answer = "beta-result"
        elif "主持人交叉" in prompt or "选一个需要交叉" in prompt:
            assert "alpha-result" in prompt and "beta-result" in prompt
            answer = dump({"name": "Beta", "question": "cross-check"})
        elif "根据原文及他人" in prompt:
            assert "cross-check" in prompt
            answer = "cross-result"
        elif "针对已有报告" in prompt:
            assert "full-result" in prompt
            if "follow-two" in prompt:
                assert "follow-one" in prompt and "first-reply" in prompt
                answer = "second-reply"
            else:
                answer = "first-reply"
        else:
            assert "cross-result" in prompt
            answer = "full-result"
        return answer, "demo", 7, uid(), dict(input=5, output=2)

    def command(text, target):
        cmd = uid()
        x = dict(cmd=cmd, op="say", text=text, target=target, connection=model)
        assert api.command(room, x, u)["ok"]
        assert api.command(room, x, u)["duplicate"]
        return cmd

    def execute(job):
        with tx() as c:
            j = one(c, "select * from jobs where id=%s", job)
            r = one(c, "select * from rooms where id=%s", room)
        f = runner.Round()
        f.setup(r, j)
        if job == start:
            f.kickoff()
            if f.fail:
                raise f.fail
        else:
            f.follow(r)

    with patch.object(provider5, "request", reply), patch.object(agent_tools, "Workspace"), \
            patch.object(agent_tools.Toolbox, "harvest"):
        command("inline-marker", a)
        execute(start)
        execute(command("follow-one", chair))
        execute(command("follow-two", chair))
    with tx() as c:
        log = rows(c, "select * from timeline where room=%s order by seq", room)
        events = [e["kind"] for e in log]
        assert events.count("review") == 2 and events.count("insertion") == 1, events
        assert events.count("route") == events.count("cross") == events.count("report") == 1, events
        assert [e["body"] for e in log if e["kind"] == "reply"] == ["first-reply", "second-reply"]
        assert len(seen) == 8, len(seen)
        assert all(json.loads(x["details"])["framework"] == "CrewAI" for x in
                   rows(c, "select details from calls where room=%s", room))
        assert one(c, "select version from rooms where id=%s", room)["version"] == 1
    print("PASS native flow, concurrent agents, targeted insertion, cross review, report and follow-up history")


if __name__ == "__main__":
    fixture()
