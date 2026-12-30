"""Index optional structured attachments without executing or rewriting the source."""

from collections import Counter, defaultdict
from pathlib import Path
import json
import math
import re


def _text(value):
    if not isinstance(value, str) or not value.strip():
        return ""
    # JSON can contain an escaped, unpaired UTF-16 surrogate. Such strings
    # cannot be written to utf8mb4 or encoded in an HTTP response.
    return "" if re.search(r"[\ud800-\udfff]", value) else value


def _scalar(value):
    if type(value) is int or type(value) is float and math.isfinite(value):
        return str(value)
    return _text(value)


def _identifier(value):
    return bool(_text(value) and not re.search(r"[\x00-\x1f]", value))


def pointer(doc, path):
    """Resolve a JSON pointer to the original structure, never a filtered copy."""
    if (
        not _text(path)
        or not path.startswith("/")
        or re.search(r"~(?![01])|[\x00-\x1f]", path)
    ):
        raise ValueError("pointer")
    for key in path[1:].split("/"):
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(doc, list):
            if len(key) > len(str(len(doc))) or not re.fullmatch("0|[1-9][0-9]*", key):
                raise ValueError("index")
            doc = doc[int(key)]
        elif isinstance(doc, dict):
            doc = doc[key]
        else:
            raise ValueError("pointer")
    return doc


def _indexed(obj):
    if isinstance(obj, (tuple, list)):
        for index, row in enumerate(obj):
            if isinstance(row, dict):
                yield index, row


def records(obj):
    return [row for _, row in _indexed(obj)]


def _unique(rows):
    # Every reference is local to one attachment. Ambiguous IDs are unusable.
    counts = Counter(r["id"] for _, r in _indexed(rows) if _identifier(r.get("id")))
    return {
        i: r
        for i, r in _indexed(rows)
        if _identifier(r.get("id")) and counts[r["id"]] == 1
    }


def _refs(ids, allowed):
    if isinstance(ids, str):
        ids = [ids]
    if (
        not isinstance(ids, list)
        or not ids
        or not all(_identifier(i) and i in allowed for i in ids)
    ):
        return []
    return list(dict.fromkeys(ids))


def field_index(doc, ev, extras=()):
    """Only explicit record references and bindings can create a link."""
    if not isinstance(doc, dict) or not isinstance(ev, (dict, set, frozenset)):
        return []
    result = {}
    standard, ambiguous = set(), set()
    indexed = {k: _unique(doc.get(k)) for k in ("findings", "evidence", "rules")}
    errors = (IndexError, KeyError, ValueError, TypeError, OverflowError)

    def add(path, ids, label, derivation=""):
        refs = _refs(ids, ev)
        if not refs or path in ambiguous:
            return
        try:
            v = _scalar(pointer(doc, path))
        except errors:
            return
        if not v:
            return
        parent = ""
        m = re.match(r"^/(findings|rules|evidence)/([0-9]+)/", path)
        if m:
            kind, index = m.groups()
            if not isinstance(doc.get(kind), list):
                return
            entry = indexed[kind].get(int(index))
            if not entry:
                return
            if kind == "findings":
                parent = entry["id"]
                if path.endswith("/title") and entry.get("evidence_ids"):
                    if _refs(entry["evidence_ids"], ev) != refs:
                        return
            if kind == "evidence" and refs != [entry["id"]]:
                return
        # A user-supplied caption may replace the default. It cannot redirect
        # a title already associated with another set of validated evidence.
        if path in result and result[path]["evidence_ids"] != refs:
            if path not in standard:
                # Conflicting declarations have no deterministic target.
                result.pop(path)
                ambiguous.add(path)
            return
        fid = path[1:].replace("%", "%25").replace(".", "%2E").replace("/", ".")
        result[path] = dict(
            source=path,
            id=fid,
            label=_text(label) or path.rsplit("/", 1)[-1],
            value=v,
            finding_id=parent,
            evidence_ids=refs,
        )
        if _text(derivation):
            result[path]["derivation"] = derivation

    for section, key, lbl in [
        ("findings", "title", "问题"),
        ("evidence", "label", "原文依据"),
    ]:
        for n, row in indexed[section].items():
            if key in row:
                add(
                    f"/{section}/{n}/{key}",
                    row.get("id") if section == "evidence" else row.get("evidence_ids"),
                    lbl,
                )
    standard.update(result)
    for binding in records(doc.get("bindings")) + records(extras):
        path = binding.get("field", binding.get("source"))
        if not _text(path) or not path.startswith("/"):
            continue
        ref = binding.get("target", binding.get("evidence_ids"))
        label, derivation = binding.get("label"), binding.get("derivation")
        try:
            if "/*/" not in path:
                if "target" in binding and isinstance(ref, str) and ref not in ev:
                    prefix = path.rsplit("/", 1)[0]
                    row = pointer(doc, prefix) if prefix else doc
                    if isinstance(row, dict) and ref in row:
                        ref = row[ref]
                add(path, ref, label, derivation)
                continue
            prefix, suffix = path.split("/*/", 1)
            if not _text(ref) or "/*/" in "/" + suffix or not suffix:
                continue
            for n, row in _indexed(pointer(doc, prefix)):
                if ref in row:
                    add(f"{prefix}/{n}/{suffix}", row[ref], label, derivation)
        except errors:
            continue
    return list(result.values())


class _Sources:
    """Resolve all declared input identities together, including ambiguous names."""

    def __init__(self, inputs, aliases):
        self.files = {}
        self.names, self.aliases, self.hashes = (defaultdict(set) for _ in range(3))
        for i, f in _indexed(inputs):
            if not all(_text(f.get(k)) for k in ("id", "name", "hash")):
                continue
            key = f["id"]
            self.files[key] = f
            self.names[key].add(key)
            self.names[f["name"]].add(key)
            self.hashes[f["hash"].lower()].add(key)
            if i < len(aliases) and _text(aliases[i]):
                self.aliases[aliases[i]].add(key)
                self.names[aliases[i]].add(key)

    def match(self, spec):
        candidates = None
        for key in ("file_id", "file", "sha256", "hash"):
            if key not in spec:
                continue
            value = _text(spec[key])
            if not value:
                return set()
            if key in ("sha256", "hash"):
                matches = self.hashes.get(value.lower(), set())
            elif key == "file_id" and value in self.files:
                matches = {value}
            elif value.startswith(("/work/input/", "input/")):
                matches = self.aliases.get(value.split("input/", 1)[1], set())
            else:
                matches = self.names.get(value, set())
            candidates = matches if candidates is None else candidates & matches
        return candidates

    def resolve(self, row, source):
        declared = self.match(source)
        local = self.match(row)
        if declared is None:
            candidates = local
        elif local is None:
            candidates = declared
        else:
            candidates = declared & local
            # A report on a primary document may cite another input only
            # when that second file is identified and independently pinned.
            if (
                not candidates
                and len(declared) == 1
                and ("file" in source or "file_id" in source)
                and ("file" in row or "file_id" in row)
                and ("sha256" in row or "hash" in row)
            ):
                candidates = local
        if not candidates or len(candidates) != 1:
            return None
        return self.files[next(iter(candidates))]


def _boxes(raw):
    if not isinstance(raw, list):
        return []
    return [
        b
        for b in raw
        if isinstance(b, list)
        and len(b) == 4
        and all(type(n) in (float, int) and 0 <= n <= 1 for n in b)
        and min(b[2:]) > 0
        and b[0] + b[2] <= 1.000001
        and b[1] + b[3] <= 1.000001
    ]


def _evidence(doc, sources, prefix):
    source = doc.get("source")
    source = source if isinstance(source, dict) else {}
    result = {}
    for e in _unique(doc.get("evidence")).values():
        # Only evidence IDs travel as a URL path component. Rule and finding
        # identifiers can be descriptive labels in an arbitrary vocabulary.
        i = e["id"]
        if i in (".", "..") or not re.fullmatch(r"[\w.:-]+", i):
            continue
        target = sources.resolve(e, source)
        if not target or not target["name"].lower().endswith(".pdf"):
            continue
        if (
            type(e.get("page")) is not int
            or type(target.get("pages")) is not int
            or not 1 <= e["page"] <= target["pages"]
        ):
            continue
        result[i] = dict(
            id=prefix + i,
            file_id=target["id"],
            sha256=target["hash"],
            file=target["name"],
            page=e["page"],
            label=_text(e.get("label")) or i,
            quote=_text(e.get("quote")),
            rects=_boxes(e.get("rects")),
        )
    return result


def _unique_object(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("duplicate JSON key")
    return obj


def _safe_file(root, name):
    if Path(name).is_absolute():
        raise ValueError("invalid attachment")
    path = root / name
    if path.resolve() != path or not path.is_relative_to(root) or not path.is_file():
        raise ValueError("invalid attachment")
    return path


def _token(value):
    # The UI uses report status strings as keys and CSS classes.
    if not _text(value) or value in (
        "constructor",
        "__proto__",
        "prototype",
        "toString",
        "valueOf",
        "toLocaleString",
        "hasOwnProperty",
        "propertyIsEnumerable",
        "isPrototypeOf",
        "__defineGetter__",
        "__defineSetter__",
        "__lookupGetter__",
        "__lookupSetter__",
    ):
        return ""
    return value


def ingest(folder, files, inputs, aliases):
    sources = _Sources(inputs, aliases)
    data = dict(
        markdown="",
        findings=[],
        rules=[],
        fields=[],
        paper={},
        evidence=[],
        counts={},
        limitations=[],
        summary="",
    )
    docs, markdown, summaries = [], [], []
    root = Path(folder).resolve()
    for name in files:
        try:
            path = _safe_file(root, name)
            if path.suffix.lower() == ".md":
                markdown.append(path.read_text(encoding="utf-8-sig", errors="replace"))
            if path.suffix.lower() != ".json":
                continue
            obj = json.loads(
                path.read_text(encoding="utf-8-sig"),
                parse_constant=lambda _: None,
                object_pairs_hook=_unique_object,
            )
        except (
            OSError,
            UnicodeError,
            ValueError,
            TypeError,
            RecursionError,
            RuntimeError,
        ):
            continue
        if not isinstance(obj, dict):
            continue
        if _text(obj.get("title")) and isinstance(obj.get("authors"), list):
            # Preserve metadata and provenance only when they can be served
            # safely as UTF-8 JSON. Invalid optional metadata cannot erase a review.
            try:
                json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
                data["paper"] = obj
            except (ValueError, UnicodeError, RecursionError):
                pass
        if any(
            k in obj for k in ("evidence", "rules", "findings", "bindings", "summary")
        ):
            docs.append(obj)
    data["markdown"] = "\n\n".join(markdown)
    for n, doc in enumerate(docs):
        if _text(doc.get("summary")):
            summaries.append(doc["summary"])
        prefix = f"d{n}." if len(docs) > 1 else ""
        if isinstance(doc.get("limitations"), list):
            data["limitations"].extend(v for v in doc["limitations"] if _text(v))
        ev = _evidence(doc, sources, prefix)
        data["evidence"].extend(ev.values())
        for row in field_index(doc, ev):
            row["id"] = prefix + row["id"]
            if row["finding_id"]:
                row["finding_id"] = prefix + row["finding_id"]
            row["evidence_ids"] = [prefix + x for x in row["evidence_ids"]]
            data["fields"].append(row)
        rules = {
            v["id"]: v
            for v in _unique(doc.get("rules")).values()
            if _token(v.get("status"))
        }
        for code, rule in rules.items():
            data["rules"].append(
                dict(
                    id=prefix + code,
                    title=_text(rule.get("title")),
                    reason=_text(rule.get("reason")),
                    status=rule["status"],
                    required=rule.get("required") is True,
                    evidence_ids=[
                        prefix + x for x in _refs(rule.get("evidence_ids"), ev)
                    ],
                )
            )
        for row in _unique(doc.get("findings")).values():
            data["findings"].append(
                dict(
                    id=prefix + row["id"],
                    title=_scalar(row.get("title")) or row["id"],
                    category=_token(row.get("category")),
                    question=_text(row.get("question"))
                    or _text(row.get("description")),
                    rule_ids=[prefix + x for x in _refs(row.get("rule_ids"), rules)],
                    evidence_ids=[
                        prefix + x for x in _refs(row.get("evidence_ids"), ev)
                    ],
                )
            )
    data["summary"] = "\n".join(summaries)
    data["counts"] = dict(Counter(a["status"] for a in data["rules"]))
    return data
