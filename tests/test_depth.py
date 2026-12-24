from app.inventory import inventory, totals
from app.depth import quote, coverage, split
from app.db import hashstr


def test_all_ranges_required():
    text = "中abc\n长文本" * 5000
    parts = list(split(text, 2048))
    assert "".join(t for _, _, t in parts) == text
    idx = {"01.pdf": [dict(page=1, text=text)]}
    rs = [
        dict(
            kind="原文",
            answer="verified",
            receipt={"quote": part[:12]},
            digest=hashstr(part),
            file="01.pdf",
            lo=start,
            hi=end,
            pages=[1],
        )
        for start, end, part in parts
    ]
    assert coverage(idx, rs)["read"] == 1
    assert coverage(idx, rs[:1] + rs[2:])["read"] == 0
    rs[-1]["digest"] = "mismatch"
    assert coverage(idx, rs)["read"] == 0
    assert not quote("摘录：来自其他页的捏造摘录\n审查：" + "测试" * 30, text)
    assert quote("摘录：中abc 长文本中abc\n审查：" + "测试" * 30, text)


def test_objects():
    idx = {
        "01.pdf": [
            dict(
                page=1,
                text="Figure 3 shows contrast\nFigure 3 | Data\nTable 1 | Data\nResults [1–2]\n",
            ),
            dict(
                page=2,
                text="References\n[1] Lee, A. 2024. doi: 10.1093/\nNAR/30.1.207.\n[2] Lu 2023.\n2024. Conference.\n2",
            ),
        ]
    }
    items, _ = inventory(idx)
    assert len([x for x in items if x["kind"] == "图片"]) == 1
    refs = [x for x in items if x["kind"] == "文献"]
    assert len(refs) == 2 and "10.1093/nar/30.1.207" in refs[0]["body"]
    assert all("引用页 1" in x["body"] for x in refs)


def test_totals():
    s = totals("A\n2\n10\n20.0%\nB\n2\n10\n21%\nTotal\n4\n20\n20%")
    assert s.count("吻合") == 4 and s.count("待核") == 1


def test_grounds_every_page():
    from app.depth import bundles

    index = {
        "01.pdf": [dict(page=n, text=("文本" + str(n)) * 2600) for n in range(1, 6)]
    }
    blocks = list(bundles(index, 12000))
    assert {n for _, ns, _ in blocks for n in ns} == set(range(1, 6))
    for n in range(1, 6):
        assert sum(text.count("文本" + str(n)) for _, _, text in blocks) >= 2598
    assert max(len(text.encode()) for _, _, text in blocks) <= 12000


def test_grouped_percentages_and_matrix_deltas():
    from app.inventory import numeric_evidence

    text = (
        "Phase 1\nPhase 2\nrow A\nrow B\n1\n3\n2\n4\nfor Alpha (2/20) and Beta (9/30)"
    )
    result = numeric_evidence(text)
    assert result.count("末减首 +2") == 2 and "1.50→3.50" in result
    assert "10.0%" in result and "30.0%" in result and "11/50" not in result
