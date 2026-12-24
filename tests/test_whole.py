from app.whole import match, citations, packet_body, group
from app.depth import coverage
from app.db import hashstr


def test_code_quote():
    assert match("with open(f, 'r')", "with open(f, ’r’) as fp:")
    assert not match("return n + 99", "return n + 19")
    assert not match("return n == 99", "return n != 99")
    assert not match("", "")


def test_joint_evidence_and_cached_anchors():
    idx = {
        "01.pdf": [
            dict(page=1, text="Score 89 percent"),
            dict(page=2, text="2", blank=True),
        ],
        "02.xlsx": [dict(page=1, text="Score 88 percent", sheet="Test")],
    }
    tasks = []
    for i, (f, n) in enumerate([("01.pdf", 1), ("01.pdf", 2), ("02.xlsx", 1)], 1):
        text = idx[f][n - 1]["text"]
        tasks.append(
            (
                dict(
                    unit="原文" + str(i),
                    kind="原文",
                    file=f,
                    pages=[n],
                    answer="cached" if i == 1 else None,
                    receipt={"quote": text} if i == 1 else {},
                    lo=0,
                    hi=len(text),
                    digest=hashstr(text),
                ),
                text,
            )
        )
    packets = list(group(tasks, idx, 10000, 8192))
    assert len(packets) == 1
    packet = packet_body(packets[0], "")
    assert (
        "Score 88" in packet
        and "Score 89" in packet
        and "Test" in packet
        and "R2 " not in packet
    )
    assert "\nR3\n" in packet
    result = coverage(idx, [x[0] for x in tasks])
    assert (result["read"], result["pending"], result["blank"]) == (1, 1, 1)
    assert citations("R3|Score 88 percent\n差异需核对口径。") == (
        {"R3": "Score 88 percent"},
        "差异需核对口径。",
    )
