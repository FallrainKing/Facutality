"""Bundled native-reader Skill. Original files stay in the offline extractor."""

from pathlib import Path
from datetime import datetime, timezone
from .db import hashstr
from . import investigate as agent

BODY = (Path(__file__).parent / "builtin/native-reader/SKILL.md").read_text()
VERSION = hashstr(BODY)[:12]
GUIDE = BODY.split("---", 2)[-1].strip()
OFFICE = (".docx", ".pptx", ".ppt", ".xls")
DATA = (".xls", ".xlsx", ".csv", ".tsv")


def available(idx):
    return [
        f
        for f, ps in idx.items()
        if any(p["text"].strip() and not p.get("blank") for p in ps)
    ]


def fallback(idx):
    """Parsing alone supplies no script conclusions or statistics."""
    return dict(
        skill="native-reader",
        version=VERSION,
        created=datetime.now(timezone.utc).isoformat(),
        sources={f: {"status": "已读取"} for f in available(idx)},
        counts={},
        warnings=[],
        failed=[],
        findings=[],
    )


def supplement(j, raw, idx, full):
    sources = raw.setdefault("sources", {})
    supported = available(idx)
    native = []
    for f in supported:
        if (
            raw.get("skill") == "native-reader"
            or sources.get(f, {}).get("status") != "已读取"
        ):
            native.append(f)
            sources[f] = {"status": "已读取", "reader": "native-reader"}
    count = raw.setdefault("counts", {})
    if not count.get("text_characters"):
        count["text_characters"] = sum(
            len(p["text"]) for f in supported if f.endswith(".pdf") for p in idx[f]
        )
    warnings = raw.setdefault("warnings", [])
    if native:
        warnings.append(
            "原生解析补充了 "
            + "、".join(native)
            + "。仅确认取得文本，未将其计为脚本核验。"
        )
        if not full:
            warnings.append("本轮未做全篇联读，补充解析仅供定位。")
    if any(f.endswith(".ppt") for f in supported):
        warnings.append(
            "旧版 PPT 按文本记录组提取，可能含历史或隐藏内容。请回原稿核对实际幻灯片顺序。"
        )
    if any(f.endswith(".pptx") for f in supported):
        warnings.append(
            "PPTX 提取页面文字、表格、备注及可读图表缓存。图片和嵌入对象需回原稿复核。"
        )
    if any(f.endswith(".xlsx") for f in supported):
        warnings.append("保留公式与可用缓存值，未执行宏或重算工作簿。")
    missing = [f for f in idx if f not in supported]
    if missing:
        warnings.append("缺少可读正文，需人工复核：" + "、".join(missing))
    record = dict(
        name="native-reader",
        version=VERSION,
        files=[
            dict(file=f, parts=len(idx[f]), fallback=f in native) for f in supported
        ],
        missing=missing,
    )
    agent.trace(j, "原生材料解析 · native-reader", **record)
    return record


def screen_result(data):
    """A parser failure does not certify the script's checks."""
    import json

    try:
        raw = json.loads(data)
    except (ValueError, UnicodeError):
        return None
    if not isinstance(raw, dict) or not all(
        k in raw
        for k in (
            "skill",
            "version",
            "created",
            "failed",
            "sources",
            "counts",
            "findings",
        )
    ):
        return None
    if (
        not isinstance(raw["sources"], dict)
        or not isinstance(raw["counts"], dict)
        or not isinstance(raw["findings"], list)
        or not isinstance(raw.get("warnings", []), list)
    ):
        return None
    if not all(
        isinstance(x, dict) for x in list(raw["sources"].values()) + raw["findings"]
    ):
        return None
    return raw
