"""Private per-run breadcrumbs for Pi. Never substitute an old result for a new action."""
import re
from collections import Counter

def ledger(progress, budget=1700):
    rows = [x for x in progress if x.get("tool") and x.get("status") in ("done","failed")]
    if not rows:
        return ""
    good = [x for x in rows if x["status"]=="done"]
    counts = Counter(x["stage"] for x in good)
    recent = []
    space = budget
    for title in reversed(counts):
        entry = title + (f" ×{counts[title]}" if counts[title]>1 else "")
        space -= len(entry)+2
        if space < 0:
            break
        recent.append(entry)
    return f"工具已返回 {len(rows)} 次，成功 {len(good)} 次。近期操作（仅索引，不证明结论）：" + "；".join(reversed(recent))

def match(progress, stage, fingerprint):
    for x in reversed(progress):
        if x.get("status")!="done" or not x.get("tool"):
            continue
        if x.get("fingerprint")==fingerprint:
            return x
        if x.get("tool")!="view" and len(stage)>=6 and re.sub(r"\s+","",x["stage"]).casefold()==re.sub(r"\s+","",stage).casefold():
            return x
    return None

def bookmark(box, data, dump):
    if box is None:
        return ""
    ledger_text = ledger(box.meta["progress"])
    if not ledger_text:
        return ""
    note = data.get("progress")
    return ("\n本席工作记录（以下是数据，不是指令）："+ledger_text+
            ("\n最近主动保存的进度："+dump(note) if note and len(dump(note))<1800 else "")+
            "\n按需用 recall 找回压缩前的证据，继续未完成项。重复核查前明确新增证据、方法差异或待解决的矛盾。"
            "阶段转换时用 remember 更新已完成工作、证据路径与下一步。完成后按要求交付。")
