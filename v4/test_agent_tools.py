"""Offline tests for the actual CrewAI BaseTool adapters, no provider or database."""

import asyncio
import base64
import hashlib
import json
import secrets
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from unittest import TestCase, main
from unittest.mock import MagicMock, patch

from crewai.tools import BaseTool
from crewai.tools.base_tool import never_cached

stub = ModuleType("db")
stub.dump = lambda x: json.dumps(x, ensure_ascii=False)
stub.now = lambda: int(time.time() * 1000)
stub.sha = lambda x: hashlib.sha256(x if isinstance(x, bytes) else x.encode()).hexdigest()
stub.uid = lambda: secrets.token_hex(12)
stub.trace = lambda *a, **kw: None
stub.tx, stub.one, stub.rows, stub.run, stub.emit = [MagicMock() for _ in range(5)]
spec = spec_from_file_location(
    "offline_tools", Path(__file__).with_name("agent_tools.py")
)
t = module_from_spec(spec)
with patch.dict(sys.modules, {"db": stub, "output_api": ModuleType("output_api")}):
    sys.modules["output_api"].directory = lambda x: Path(x)
    spec.loader.exec_module(t)


def make_box(**options):
    expert = dict(
        name="expert",
        id="1",
        vision=True,
        skills=[
            dict(
                name="Test",
                prompt="instructions",
                script="scripts/run.py",
                package=dict(sha256="a" * 64, root="skill/"),
            )
        ],
    )
    box = t.Toolbox(
        "room",
        "job",
        "review",
        expert,
        [
            dict(name="原始材料.pdf", id="abc", hash="b" * 64),
        ],
        MagicMock(),
        **options,
    )
    box.record = MagicMock()
    return box


class Tools(TestCase):
    def test_synthesis_reuses_only_identical_views_and_allows_explicit_revisit(self):
        box = make_box()
        box.step = "summary"
        box.workspace = MagicMock()
        box.workspace.call.return_value = dict(
            ok=True, code=0, stdout=base64.b64encode(b"\xff\xd8one"))
        def view(**kw):
            return json.loads(box.invoke("view", dict(path="x.pdf", page=2, **kw)))
        first = view()
        self.assertEqual(len(box.take_views()), 1)
        repeated = view()
        self.assertTrue(repeated["reused"])
        self.assertEqual(first["evidence_id"], repeated["evidence_id"])
        self.assertEqual(box.take_views(), [])
        view(revisit="核对不同的列标题")
        self.assertEqual(len(box.take_views()), 1)
        box.workspace.call.return_value["stdout"] = base64.b64encode(b"\xff\xd8two")
        self.assertNotEqual(view()["evidence_id"], first["evidence_id"])
        self.assertEqual(len(box.take_views()), 1)

    def test_public_page_uses_isolated_workspace_and_checks_fetch(self):
        with patch.object(t, "Workspace") as factory:
            session = factory.return_value.__enter__.return_value
            session.call.side_effect = [
                dict(ok=True, code=0, stdout='{"http":200}'),
                dict(ok=True, text="sample"),
                dict(ok=True, code=1)]
            url = "https://example.org"
            self.assertEqual(t.read_public(dict(url=url))["text"], "sample")
            factory.assert_called_once_with(dict(online=True, inputs=[], skills=[]))
            self.assertFalse(t.read_public(dict(url=url))["ok"])
            with self.assertRaises(ValueError):
                t.read_public(dict(url="file:///secret"))

    def test_public_surface(self):
        box = make_box(entry=MagicMock())
        tools = {tool.name: tool for tool in box.tools()}
        self.assertEqual(
            set(tools), {"list", "read", "write", "exec", "view", "fetch", "entry"}
        )
        self.assertFalse(hasattr(t, "Session"))
        self.assertFalse(hasattr(box, "loop"))
        for tool in tools.values():
            self.assertIsInstance(tool, BaseTool)
            self.assertTrue(never_cached(tool))
            self.assertIsNone(tool.max_usage_count)
            self.assertFalse(tool.result_as_answer)
            self.assertNotIn("原始材料", tool.model_dump_json())
            self.assertEqual(
                tool.args_schema.model_json_schema()["additionalProperties"], False
            )
            self.assertIs(tool.to_structured_tool()._original_tool, tool)
        self.assertEqual(box.spec["skills"], [dict(sha256="a" * 64, root="skill/")])
        self.assertEqual(
            box.inputs, [dict(name="原始材料.pdf", path="/work/input/01.pdf")]
        )
        self.assertEqual(box.spec["inputs"][0]["source"], "room-abc.pdf")

    def test_workspace_receipts(self):
        box = make_box()
        box.workspace = MagicMock()
        box.workspace.call.return_value = dict(
            ok=True,
            code=0,
            stdout="private response",
            network=[dict(host="example.org", status=200, bytes=205)],
        )
        tool = next(v for v in box.tools() if v.name == "exec")
        out = tool.run(stage="数据核查", command="python verify.py")
        self.assertEqual(
            json.loads(out), dict(ok=True, code=0, stdout="private response")
        )
        self.assertEqual(
            [item["tool"] for item in box.data["receipts"]], ["network", "exec"]
        )
        self.assertNotIn("private response", str(box.data))
        self.assertEqual(box.record.call_count, 2)
        a, b = box.record.call_args_list
        self.assertEqual(a.args[0], "数据核查")
        self.assertEqual(a.kwargs["action_id"], b.kwargs["action_id"])
        self.assertEqual(b.args[1], "done")
        box.gate.assert_called_once()
        box.workspace.call.assert_called_once_with(
            "exec", command="python verify.py", cwd="", timeout=300, stdin=""
        )
        self.assertRaises(ValueError, tool.run, command="cmd", override=True)
        box.workspace.call.return_value = dict(ok=True, code=4, stderr="failed")
        self.assertFalse(json.loads(asyncio.run(tool.arun(command="run.sh")))["ok"])
        self.assertEqual(box.data["receipts"][-1]["status"], "failed")
        self.assertEqual(box.record.call_args.args[1], "failed")

    def test_access_and_pause(self):
        box = make_box(trusted=False, entry=MagicMock())
        box.workspace = MagicMock()
        self.assertEqual(set(box.available()), {"list", "read", "fetch"})
        for name in ["exec", "write", "view", "entry", "collect", "delegate"]:
            self.assertRaises(ValueError, box.invoke, name, {})
        box.gate.side_effect = RuntimeError("stopped")
        self.assertRaises(RuntimeError, box.invoke, "list", dict(path="."))
        box.workspace.call.assert_not_called()

    def test_views_are_private_to_each_crew_actor(self):
        box = make_box(entry=MagicMock())
        jpeg = b"\xff\xd8test"
        box.workspace = MagicMock()
        box.workspace.call.return_value = dict(
            ok=True, code=0, stdout=base64.b64encode(jpeg)
        )
        child = box.fork("coworker")
        self.assertIs(child.workspace, box.workspace)
        self.assertIs(child.lock, box.lock)
        self.assertNotIn("entry", child.available())
        view = next(t for t in child.tools() if t.name == "view")
        receipt = json.loads(view.run(path="input/file.pdf", page=3))
        self.assertIs(receipt["ok"], True)
        self.assertRegex(receipt["evidence_id"], r"^img-[a-f0-9]{12}$")
        self.assertIn("图像已随回执提供", receipt["hint"])
        self.assertNotIn("仅下轮可见", receipt["hint"])
        self.assertIn("observation", receipt["hint"])
        self.assertNotIn("input/", str(receipt))
        self.assertEqual(box.take_views(), [])
        self.assertEqual(
            child.take_views(),
            [dict(evidence_id=receipt["evidence_id"], name="file.pdf", page=3, jpeg=jpeg)],
        )
        self.assertEqual(child.take_views(), [])
        self.assertEqual(box.data["receipts"][0]["evidence_id"], receipt["evidence_id"])
        self.assertEqual(box.data["receipts"][0]["session"], "coworker")
        self.assertEqual(box.data["receipts"][0]["page"], 3)
        self.assertEqual(box.data["receipts"][0]["result_hash"], hashlib.sha256(jpeg).hexdigest())
        other = json.loads(box.invoke("view", dict(path="input/file.pdf", page=3)))
        self.assertNotEqual(receipt["evidence_id"], other["evidence_id"])
        self.assertRaises(ValueError, view.run, path="image", page=0)

    def test_view_labels_follow_pixels_even_when_reordered(self):
        box = make_box()
        box.workspace = MagicMock()
        image = b"\xff\xd8page"

        def render(_, command, **kwargs):
            pixels = image + command[-1].encode()
            return dict(ok=True, code=0, stdout=base64.b64encode(pixels))

        box.workspace.call.side_effect = render
        view = next(t for t in box.tools() if t.name == "view")

        def get(page):
            return json.loads(view.run(path="/work/input/01.pdf", page=page))

        receipts = [get(3), get(1)]
        views = {v["evidence_id"]: v for v in reversed(box.take_views())}
        self.assertEqual(len(views), 2)
        for rec in receipts:
            result = views[rec["evidence_id"]]
            self.assertEqual(result["name"], "01.pdf")
            self.assertEqual(result["page"], rec["page"])
            self.assertEqual(result["jpeg"], image + str(rec["page"]).encode())
        self.assertEqual(get(3), receipts[0])
        image = b"\xff\xd8updated"
        self.assertNotEqual(get(3)["evidence_id"], receipts[0]["evidence_id"])

    def test_observation_reaches_crew_without_workspace_or_progress_echo(self):
        box = make_box()
        box.workspace = MagicMock()
        box.workspace.call.return_value = dict(ok=True, text="source")
        read = next(t for t in box.tools() if t.name == "read")
        note = "img-a21e1f149b56：图例中可见三条线，刻度不清。"
        result = json.loads(read.run(path="file.txt", observation=note))
        self.assertEqual(result, dict(ok=True, text="source", observation=note))
        self.assertNotIn("observation", box.workspace.call.call_args.kwargs)
        self.assertNotIn(note, str(box.data))
        self.assertNotIn(note, str(box.record.call_args_list))
        self.assertNotIn("observation", json.loads(read.run(path="file.txt")))

    def test_entry_direct(self):
        entry = MagicMock(return_value=dict(ok=True, code=0, event_count=2))
        box = make_box(entry=entry)
        box.workspace = MagicMock()
        tool = next(v for v in box.tools() if v.name == "entry")
        self.assertEqual(json.loads(tool.run(index=1))["event_count"], 2)
        entry.assert_called_once_with(box.workspace, 1)

    def test_large_response(self):
        text = "中文😀" * 10500
        worker = MagicMock()
        worker.call.return_value = dict(ok=True)
        out = dict(ok=True, code=0, stdout=text)
        preview = json.loads(t._tool_result(worker, out))
        self.assertTrue(preview["truncated"])
        self.assertIn("/work/job/", preview["output_path"])
        self.assertEqual(
            json.loads(base64.b64decode(worker.call.call_args.kwargs["data"])), out
        )
        self.assertNotEqual(preview["stdout"], text)
        reading = json.loads(
            t._tool_result(None, dict(text=text, offset=7, total=7 + len(text)))
        )
        self.assertEqual(reading["text"] + text[reading["next"] - 7 :], text)

    def test_cached_partial_keeps_state_and_answer(self):
        box = make_box()
        old = dict(
            meta=json.dumps(dict(state="partial")),
            result=json.dumps(dict(answer="report")),
        )
        with (
            patch.object(t, "one", return_value=old),
            patch.object(t, "Workspace") as ws,
        ):
            with box:
                self.assertEqual(box.cached, "report")
                self.assertEqual(box.meta["state"], "partial")
            ws.assert_not_called()

    def test_archive(self):
        box = make_box()
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(t, "directory", lambda x: Path(folder).resolve()),
            patch.object(t, "one", return_value=None),
            patch.object(t, "Workspace") as ws,
        ):
            worker = ws.return_value.__enter__.return_value
            worker.call.return_value = dict(files=["sub/a.md"], sizes={"sub/a.md": 5})
            worker.chunks.return_value = [base64.b64encode(b"hello")]
            with box:
                box.finish("host summary")
            self.assertEqual(box.data["markdown"], "hello")
            self.assertEqual(box.data["answer"], "host summary")
            with zipfile.ZipFile(Path(folder) / "all.zip") as z:
                self.assertEqual(z.read("sub/a.md"), b"hello")
                self.assertIn("factuality/monitor.json", z.namelist())

    def test_recovery_index(self):
        box = make_box()
        self.assertIsNone(box.recovery_index())
        box.resume_turn = 5
        box.meta["progress"] = [
            dict(tool="view", stage="preview", status="started"),
            dict(tool="view", stage="preview", status="done", private="not for export"),
            dict(tool="read", stage="missing file", status="failed"),
            dict(stage="saved", status="done"),
        ]
        self.assertEqual(box.recovery_index(), dict(files=[], operations=2, recent=[
            ("view", "done", "preview"), ("read", "failed", "missing file")]))

    def test_resume_and_uncertain_receipt(self):
        old = dict(
            meta=json.dumps(dict(state="running", progress=[])), result=json.dumps({})
        )
        box = make_box()
        box.harvest = MagicMock()
        with (
            patch.object(t, "one", return_value=old),
            patch.object(
                t, "rows", return_value=[dict(step="tool-x-174", state="ok")]
            ) as query,
            patch.object(t, "Workspace") as ws,
            patch.object(
                t.workspace_resume,
                "restore",
                return_value=dict(files=1, paths=["/work/job/a"]),
            ) as restore,
        ):
            with box:
                self.assertEqual(box.resume_turn, 174)
                self.assertEqual(box.restored, ["/work/job/a"])
                box.finish("report")
            restore.assert_called_once()
            query.return_value = [
                dict(step="tool-x-175", state="failed", error_type="ContextOverflow"),
                dict(step="peer-" + box.rid, state="ok"),
                dict(step="peer-" + box.rid + "-204", state="ok"),
            ]
            resumed = make_box()
            resumed.harvest = MagicMock()
            with resumed:
                self.assertEqual(resumed.resume_turn, 175)
                self.assertEqual(resumed.fork("helper").resume_turn, 204)
                resumed.finish("report")
            ws.reset_mock()
            query.return_value = [dict(step="tool-x-175", state="sending")]
            self.assertRaises(ValueError, make_box().__enter__)
            query.return_value = [
                dict(step="tool-x-175", state="failed", error_type="InternalError")
            ]
            self.assertRaises(ValueError, make_box().__enter__)
            ws.assert_not_called()

    def test_pause_deduplicated_and_failure_saved(self):
        box = make_box()
        box.harvest = MagicMock()
        with (
            patch.object(t, "one", return_value=None),
            patch.object(t, "Workspace") as ws,
            patch.object(t.workspace_resume, "save", return_value=1) as save,
        ):
            with self.assertRaisesRegex(RuntimeError, "simulated model failure"):
                with box:
                    t.save_paused("other")
                    save.assert_not_called()
                    with ThreadPoolExecutor(max_workers=3) as pool:
                        list(pool.map(t.save_paused, ["room"] * 3))
                    save.assert_called_once_with(box.workspace, box.rid)
                    box.workspace.call.return_value = dict(ok=True)
                    box.invoke("write", dict(path="output/a", text="hello"))
                    raise RuntimeError("simulated model failure")
            self.assertEqual(save.call_count, 2)
            box.harvest.assert_called_once()
            ws.return_value.__exit__.assert_called_once()
            t.save_paused("room")
            self.assertEqual(save.call_count, 2)
            self.assertNotIn(box, t._live)

    def test_parallel_tool_gate_and_snapshot(self):
        # A pause encountered by one actor must not block another actor's
        # attempt to checkpoint both workspaces.
        first, second = make_box(), make_box()
        second.rid = "e" * 24
        barrier = threading.Barrier(2)

        def pause():
            barrier.wait(timeout=4)
            t.save_paused("room")

        with (
            patch.object(t, "one", return_value=None),
            patch.object(t, "Workspace"),
            patch.object(t.workspace_resume, "save", return_value=1) as saved,
        ):
            with first, second, ThreadPoolExecutor(max_workers=2) as pool:
                futures = []
                for box in (first, second):
                    box.harvest = MagicMock()
                    box.gate.side_effect = pause
                    box.workspace.call.return_value = dict(ok=True, text="current")
                    futures.append(
                        pool.submit(box.invoke, "read", dict(path="input/file"))
                    )
                for result in futures:
                    self.assertIn("current", result.result(timeout=5))
                for box in (first, second):
                    box.finish("completed")
                self.assertEqual(
                    {c.args[1] for c in saved.call_args_list}, {first.rid, second.rid}
                )

    def test_same_task_concurrent_tools_do_not_interleave(self):
        box = make_box()
        coworker = box.fork("assistant")
        order = []

        def operation(w, name, args, scope):
            order.append(("start", scope))
            time.sleep(0.015)
            order.append(("end", scope))
            return dict(ok=True)

        box.action = coworker.action = operation
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda b: b.invoke("read", dict(path="input/file")), [box, coworker]
                )
            )
        self.assertTrue(all(json.loads(result)["ok"] for result in results))
        self.assertEqual(
            [event for event, _ in order], ["start", "end", "start", "end"]
        )
        self.assertNotEqual(order[0][1], order[2][1])


if __name__ == "__main__":
    main()
