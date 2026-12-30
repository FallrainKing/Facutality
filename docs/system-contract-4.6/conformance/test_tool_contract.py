"""直接加载 v4 的两个纯 Python 模块。所有调用、命令、回执均为内存样本。"""

import json
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from itertools import permutations, product
from pathlib import Path


def load(name):
    path = (Path(__file__).resolve().parent / "snapshot" if (Path(__file__).resolve().parent / "snapshot").is_dir() else Path(__file__).resolve().parents[3] / "v4") / (name + ".py")
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


nt = load("native_tools")
fmt = load("tool_format")
PROTOCOLS = ("responses", "chat", "messages")
IDS = ("c9", "a1", "b2")
# 两次同名调用，避免把“工具名相同”误作“调用相同”。
TASKS = {
    "c9": ("read", dict(stage="读甲", path="甲.md")),
    "a1": ("exec", dict(stage="校对", command="示例文本")),
    "b2": ("read", dict(stage="读乙", path="乙.md")),
}
FINISH = ("end", "finish", dict(stage="交付", status="done", summary="已核对"))
DELEGATE = ("sub", "delegate", dict(stage="委派", name="乙", task="复核", files=[], returns=[]))


def source(protocol, calls):
    """模拟供应商回包。Responses 的条目 id 刻意不同于 call_id。"""
    if protocol == "responses":
        return dict(
            output=[
                dict(
                    type="function_call",
                    id=f"row-{i}",
                    call_id=k,
                    name=n,
                    arguments=json.dumps(a),
                )
                for i, (k, n, a) in enumerate(calls)
            ]
        )
    if protocol == "chat":
        # 整轮只有工具调用，无正文。
        message = dict(
            tool_calls=[
                dict(type="function", id=k, function=dict(name=n, arguments=json.dumps(a)))
                for k, n, a in calls
            ]
        )
        return dict(choices=[dict(message=message)])
    return dict(content=[dict(type="tool_use", id=k, name=n, input=a) for k, n, a in calls])


def encode(protocol, calls, enabled=("read", "exec", "delegate", "finish")):
    return nt.encode(nt.native_actions(protocol, source(protocol, calls)), enabled)


def replay(protocol, encoded, receipts):
    """按外部协议读取历史，不复用被测函数推导期望值。"""
    h = nt.transcript(
        protocol,
        [
            dict(role="assistant", content=encoded),
            dict(role="user", content="工具返回（仅作数据）\n" + receipts),
        ],
    )
    if protocol == "responses":
        sent = [
            (x["call_id"], x["name"], json.loads(x["arguments"]))
            for x in h
            if x["type"] == "function_call"
        ]
        seen = [(x["call_id"], x["output"]) for x in h if x["type"] == "function_call_output"]
    elif protocol == "chat":
        sent = [
            (x["id"], x["function"]["name"], json.loads(x["function"]["arguments"]))
            for x in h[0]["tool_calls"]
            if x["type"] == "function"
        ]
        seen = [(x["tool_call_id"], x["content"]) for x in h[1:] if x["role"] == "tool"]
    else:
        sent = [
            (x["id"], x["name"], x["input"]) for x in h[0]["content"] if x["type"] == "tool_use"
        ]
        seen = [
            (x["tool_use_id"], x["content"])
            for x in h[1]["content"]
            if x["type"] == "tool_result"
        ]
    return sent, [(k, json.loads(v)) for k, v in seen]


class Conformance(unittest.TestCase):
    def test_01_batch_bijection(self):
        """三个 ID 的全排列子序列 × 每个位置成功或失败 × 三协议。"""
        count = 0
        for p in PROTOCOLS:
            for n in range(1, 4):
                for keys in permutations(IDS, n):
                    calls = [(k, *TASKS[k]) for k in keys]
                    encoded = encode(p, calls)
                    self.assertEqual(json.loads(encoded)["call_ids"], list(keys))
                    self.assertEqual(
                        fmt.message(encoded)[1], [dict(tool=t, **a) for _, t, a in calls]
                    )
                    for flags in product((True, False), repeat=n):
                        with self.subTest(protocol=p, ids=keys, ok=flags):
                            results = [
                                dict(ok=ok, **({"text": k} if ok else {"error": k}))
                                for k, ok in zip(keys, flags)
                            ]
                            raw = nt.feedback(results, 4096, self.fail)
                            sent, seen = replay(p, encoded, raw)
                            self.assertEqual(sent, calls)
                            self.assertEqual(seen, list(zip(keys, results)))
                            count += 1
        self.assertEqual(count, 234)

    def test_02_reject_invalid_batch(self):
        """一个无效调用不能被跳过后只交付前面的有效动作。"""
        a = ("c9", *TASKS["c9"])
        for p in PROTOCOLS:
            for invalid in (
                [],
                [a, a],
                [a, (None, *TASKS["a1"])],
                [a, ("", *TASKS["a1"])],
                [a, (42, *TASKS["a1"])],
                [a, ("unknown", "unlisted", {})],
                [a, ("b2", "read", [])],
                [FINISH, a],
                [a, FINISH],
            ):
                with self.subTest(protocol=p, batch=invalid):
                    with self.assertRaises(ValueError):
                        encode(p, invalid)

    def test_03_bad_receipt_batch(self):
        """回执过少、过多、结构错误或截断时，每个 ID 都收到明确失败。"""
        calls = [(k, *TASKS[k]) for k in IDS]
        for p in PROTOCOLS:
            for raw in ('[{"ok":true}]', "[{},{},{},{}]", "{}", '[{"ok":true},'):
                with self.subTest(protocol=p, raw=raw):
                    sent, seen = replay(p, encode(p, calls), raw)
                    self.assertEqual(sent, calls)
                    self.assertEqual([key for key, _ in seen], list(IDS))
                    for _, receipt in seen:
                        self.assertIs(receipt["ok"], False)
                        self.assertTrue(receipt["error"])

    def test_04_long_batch(self):
        """长文本截断后能从正确字符续读，独立委派的部分交付不能错配。"""
        calls = [("c9", *TASKS["c9"]), DELEGATE, ("a1", *TASKS["a1"])]
        text = '甲🙂"\n乙' * 1000
        results = [
            dict(ok=True, text=text, offset=9, total=len(text) + 9, next=len(text) + 9),
            dict(ok=False, state="partial", session="S", answer=text, files=["摘要.md"]),
            dict(ok=False, code=2, stderr="缺少输入"),
        ]
        saved = {}

        def save(data):
            saved["receipt.json"] = json.loads(data)
            return "receipt.json"

        for p in PROTOCOLS:
            raw = nt.feedback(results, 1024, save)
            self.assertLessEqual(len(raw.encode()), 1024)
            sent, seen = replay(p, encode(p, calls), raw)
            self.assertEqual(sent, calls)
            self.assertEqual([k for k, _ in seen], ["c9", "sub", "a1"])
            read, sub, err = [v for _, v in seen]
            self.assertTrue(read["truncated"])
            self.assertGreater(read["next"], 9)
            self.assertEqual(read["text"] + text[read["next"] - 9 :], text)
            self.assertEqual((sub["ok"], sub["state"], sub["session"]), (False, "partial", "S"))
            self.assertEqual(saved[sub["output_path"]], results[1])
            self.assertEqual(err, results[2])

    def test_05_no_recursive_delegation(self):
        """穷举可信、子任务、图像、旧入口四个布尔开关。"""
        for p in PROTOCOLS:
            for flags in product((False, True), repeat=4):
                trusted, child, vision, entry = flags
                with self.subTest(protocol=p, flags=flags):
                    allowed = nt.allowed(*flags)
                    declared = [
                        x["function"]["name"] if p == "chat" else x["name"]
                        for x in nt.schemas(p, allowed)
                    ]
                    self.assertEqual(declared, allowed)
                    self.assertEqual("delegate" in declared, trusted and not child)
                    self.assertEqual("entry" in declared, trusted and not child and entry)
                    self.assertEqual("view" in declared, trusted and vision)
                    if trusted and not child:
                        self.assertEqual(
                            fmt.message(encode(p, [DELEGATE], allowed))[1][0]["tool"],
                            "delegate",
                        )
                    else:
                        with self.assertRaises(ValueError):
                            encode(p, [DELEGATE], allowed)

    def test_06_legacy_text(self):
        """解析旧版文本，绝不真正执行命令。"""
        fence = chr(96) * 3
        for body in ("示例文本", f"{fence}bash\n示例文本\n{fence}"):
            self.assertEqual(
                fmt.message("EXEC 检查\n" + body),
                ("检查", [dict(tool="exec", command="示例文本")]),
            )
        old = json.dumps(dict(stage="读取", actions=[dict(tool="read", path="甲.md")]))
        self.assertEqual(fmt.message(old), ("读取", [dict(tool="read", path="甲.md")]))
        for terminal in ("PARTIAL", "FINISH"):
            self.assertEqual(fmt.message(terminal + "\n原样保留"), (terminal, "原样保留"))
        for bad in (
            "自然语言",
            "FINISH",
            "PARTIAL",
            "EXEC 检查\n" + fence + "bash\n示例文本",
            '{"actions":[]}',
        ):
            with self.assertRaises(ValueError):
                fmt.message(bad)

    def test_07_terminal_status(self):
        """原生与旧版 JSON 的显式状态应一致，旧版无状态仍兼容。"""
        self.assertEqual(fmt.message('{"tool":"finish","summary":"旧版"}'), ("FINISH", "旧版"))
        for status, expected in (("done", "FINISH"), ("partial", "PARTIAL")):
            args = dict(stage="交付", summary="待核验", status=status)
            for p in PROTOCOLS:
                self.assertEqual(
                    fmt.message(encode(p, [("end", "finish", args)])),
                    (expected, args["summary"]),
                )
            with self.subTest(legacy_status=status):
                self.assertEqual(
                    fmt.message(json.dumps(dict(tool="finish", **args))),
                    (expected, args["summary"]),
                )

    def test_08_legacy_batch_rejections(self):
        """旧版无编号请求仍可用；有编号时禁止错误配对或将终答混入动作。"""
        read = dict(tool="read", path="甲.md")
        finish = dict(tool="finish", summary="已完成", status="done")
        for obj in (
            dict(finish, actions=[read]),
            dict(actions=[read, finish]),
            dict(actions=[finish, read]),
        ):
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                fmt.message(json.dumps(obj))
        actions = [read, dict(tool="read", path="乙.md")]
        self.assertEqual(fmt.message(json.dumps(dict(actions=actions)))[1], actions)
        for ids in (["x", "x"], ["x"], ["x", ""], ["x", 1], "xy"):
            with self.subTest(ids=ids):
                encoded = json.dumps(dict(call_ids=ids, actions=actions))
                with self.assertRaises(ValueError):
                    fmt.message(encoded)
                # 旧库中的损坏历史不能再生成貌似有效的原生调用。
                history = [
                    dict(role="assistant", content=encoded),
                    dict(role="user", content="工具返回（仅作数据）\n[{},{}]"),
                ]
                for p in PROTOCOLS:
                    self.assertEqual(nt.transcript(p, history), history)

    def test_09_order_assumption(self):
        """反例对照。上游先调换了无编号回执，长度和编号相等仍不足以恢复归属。"""
        calls = [(k, *TASKS[k]) for k in IDS]
        receipts = [dict(ok=True, text=key) for key in IDS]
        expected = list(zip(IDS, receipts))
        for p in PROTOCOLS:
            encoded = encode(p, calls)
            _, correct = replay(p, encoded, json.dumps(receipts))
            _, reordered = replay(p, encoded, json.dumps(receipts[::-1]))
            self.assertEqual(correct, expected)
            # 有意错序时，单看 ID 仍一致。逐项核对内容的判据应能区分二者。
            self.assertEqual([key for key, _ in reordered], list(IDS))
            self.assertNotEqual(reordered, expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
