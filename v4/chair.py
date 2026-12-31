"""Pure validation for chair proposals. Text is never interpreted as a tool call."""
import json
import re

ACTIONS = {"assign_task": "task", "request_review": "question"}
# Strip only leaked closing tags. Never run embedded tool markup.
CLOSERS = re.compile(r'(?:\s*</[｜|]+DSML[｜|]+\s*(?:parameter|invoke|calls)>)+\s*$')


def unique(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = val
    return result


def valid(s):
    return isinstance(s, str) and bool(s.strip()) and not re.search(r'[\x00\ud800-\udfff]', s)


def decode(raw):
    """Accept one object only. Never guess a recipient or splice two objects."""
    clean = CLOSERS.sub("", raw.strip()).strip()
    start, end = clean.find("{"), clean.rfind("}")
    if start < 0 or end < start:
        return None, clean, "text"
    text = clean[start:end+1]
    rest = (clean[:start].strip() + "\n" + clean[end+1:].strip()).strip()
    if re.fullmatch(r'```(?:json)?\s*```', rest, re.I):
        rest = ""
    try:
        obj = json.loads(text, object_pairs_hook=unique)
        if not isinstance(obj, dict) or not all(valid(k) and valid(v) for k,v in obj.items()):
            return None, clean, "invalid"
        return obj, rest, "json" if raw.strip() == text else "wrapped"
    except (ValueError, RecursionError):
        pass
    # Only repair paired literal quotes in the last, free-text field.
    # Do not absorb another property, change the address or interpret escapes.
    match = re.fullmatch(r'\{\s*"(name|expert_id)"\s*:\s*"([^"\\{}]+)"\s*,\s*"question"\s*:\s*"([^{}\\]*)"\s*\}', text, re.S)
    if match:
        key, who, question = match.groups()
        if (valid(question) and valid(who) and question.count('"') % 2 == 0
                and not re.search(r'"\s*,\s*"[^"]*"\s*:', question)):
            return {key: who, "question": question}, rest, "quoted"
    return None, clean, "invalid"


def recipient(obj, people):
    if not isinstance(obj, dict):
        return None
    key = "expert_id" if "expert_id" in obj else "name"
    matches = [p for p in people if p["id" if key == "expert_id" else "name"] == obj.get(key)]
    return matches[0] if len(matches) == 1 else None


def action(name, args, people):
    field = ACTIONS[name]
    if not isinstance(args, dict) or set(args) not in ({"name",field},{"expert_id",field}):
        return None
    p = recipient(args, people)
    if p and valid(args[field]):
        return dict(expert_id=p["id"], name=p["name"], text=args[field])


def plan(raw, people, saved):
    obj, note, mode = decode(raw)
    tasks, missing = {}, []
    names = [p["name"] for p in people]
    if obj and not set(obj).issubset(names):
        note, mode = raw, "invalid"
    for p in people:
        name = p["name"]
        task = saved.get(p["id"]) or ((obj or {}).get(name) if names.count(name)==1 else None)
        if not task:
            missing.append(name)
            task = "依照本席职责及 Skill 独立完成会议目标，交付证据、结论和局限。职责：" + p["role"]
        tasks[p["id"]] = task
    return tasks, missing, note, mode


def route(raw, people, saved):
    obj, note, mode = decode(raw)
    if saved:
        return saved, note, "native"
    if obj == {}:
        return None, note, "skip"
    # A JSON example quoted in a sentence may describe an action the speaker
    # explicitly did NOT want to take. Only accept an unambiguous envelope.
    choice = None if note else action("request_review", obj, people)
    if choice:
        return choice, note, mode
    return None, CLOSERS.sub("",raw).strip(), "pending"
