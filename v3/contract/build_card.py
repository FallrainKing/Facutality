"""Reference projection for a trusted platform adapter. Python 3.9+, standard library.
Run JSON Schema validation first. Never expose internal_review to level-2 accounts.
"""

from collections import Counter
import argparse
import hashlib
import json
import math
from pathlib import Path
import re

FIELDS = ("title", "authors", "affiliations", "abstract")
RULE_STATUS = ("verified", "partial", "blocked", "not_run", "not_applicable")
CATEGORIES = ("confirmed_error", "risk", "clarification", "other")


def require(value, message):
    if not value:
        raise ValueError(message)


def index(items):
    result = {item["id"]: item for item in items}
    require(len(result) == len(items), "duplicate ID")
    return result


def tally(items, key, options):
    counts = Counter(x[key] for x in items)
    require(set(counts) <= set(options), "invalid " + key)
    return {key: counts[key] for key in options}


def project(p, r, ruleset, report, pdf=None, page_count=None):
    require(report.strip(), "empty report")
    card = {"type": "internal_review", "schema_version": "1.1"}
    if p is None and r is None:
        return dict(card, mode="basic")
    for doc in (p, r):
        if doc is not None:
            require(doc["schema_version"] == "1.1", "wrong schema version")
    source = (p if p is not None else r)["source"]
    card["source"] = source
    if p is not None and r is not None:
        require(p["source"] == r["source"], "paper and review do not match")
    if pdf:
        with Path(pdf).open("rb") as stream:
            h = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1048576), b""):
                h.update(chunk)
        require(h.hexdigest() == source["sha256"], "wrong manuscript digest")
    if p is not None:
        index(p["authors"])
        units = index(p["affiliations"])
        for a in p["authors"]:
            require(set(a["affiliation_ids"]) <= units.keys(), "unknown affiliation")
            require(
                len(a["affiliation_ids"]) == len(set(a["affiliation_ids"])),
                "duplicate affiliation",
            )
        pending = []
        for field in FIELDS:
            src = p["provenance"][field]
            if src["status"] != "found":
                pending.append(field)
                require(src["note"], "explain missing or uncertain field")
            if src["status"] in ("missing", "withheld", "unreadable"):
                require(
                    p[field] == ([] if field in ("authors", "affiliations") else None),
                    "unavailable field has value",
                )
            if src["status"] == "found" or p[field]:
                require(
                    p[field] and src["pages"] and src["method"] != "none",
                    "source required",
                )
            require(
                all(
                    1 <= n and (not page_count or n <= page_count) for n in src["pages"]
                ),
                "metadata page",
            )
        if (
            p["authors"]
            and units
            and any(not a["affiliation_ids"] for a in p["authors"])
        ):
            require(
                "affiliations" in pending, "unresolved author to affiliation mapping"
            )
        card.update(paper={k: p[k] for k in FIELDS}, fields_to_check=pending)
    if r is None:
        return card
    require(
        ruleset is not None and r["ruleset_version"] == ruleset["ruleset_version"],
        "missing or wrong ruleset",
    )
    evidence = index(r["evidence"])
    for e in evidence.values():
        require(
            all(e[k] == source[k] for k in ("sha256", "file")), "wrong evidence file"
        )
        require(
            1 <= e["page"] and (not page_count or e["page"] <= page_count),
            "evidence page",
        )
        for x, y, w, h in e.get("rects", []):
            require(
                all(math.isfinite(v) for v in (x, y, w, h))
                and x >= 0
                and y >= 0
                and w > 0
                and h > 0
                and x + w <= 1
                and y + h <= 1,
                "bad evidence rectangle",
            )
    declared = index(ruleset["rules"])
    actual = index(r["rules"])
    require(declared.keys() == actual.keys(), "missing or unexpected rule IDs")
    findings = index(r["findings"])
    for item in list(findings.values()) + list(actual.values()):
        require(set(item["evidence_ids"]) <= evidence.keys(), "unknown evidence ID")
    for item in actual.values():
        if item["status"] == "verified":
            require(
                item["evidence_ids"] or item.get("artifacts"),
                "verified without evidence",
            )
        for path in item.get("artifacts", []):
            require(
                re.fullmatch(r"[\w./-]+", path)
                and not {"..", ".", ""} & set(path.split("/")),
                "artifact path",
            )
    for item in findings.values():
        require(
            item["evidence_ids"] and set(item["rule_ids"]) <= declared.keys(),
            "finding linkage",
        )
    headings = re.findall(r"^##\s+Concern\s+([A-Za-z0-9_.-]+)(?=\s|｜|$)", report, re.M)
    require(sorted(headings) == sorted(findings), "report findings do not match")
    return {
        **card,
        "summary": r["summary"],
        "limitations": r["limitations"],
        "finding_counts": tally(r["findings"], "category", CATEGORIES),
        "rule_counts": tally(r["rules"], "status", RULE_STATUS),
        "open_required_rule_ids": [
            k
            for k, v in declared.items()
            if v["required"] and actual[k]["status"] != "verified"
        ],
        "findings": r["findings"],
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("output_dir", type=Path)
    ap.add_argument(
        "ruleset",
        type=Path,
        nargs="?",
        help="Use the frozen ruleset, not a model-generated list",
    )
    ap.add_argument("--pdf", type=Path)
    ap.add_argument("--pages", type=int)
    args = ap.parse_args()

    def read(path):
        if path is None or not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8-sig"))

    report = (args.output_dir / "report.md").read_text(encoding="utf-8-sig")
    card = project(
        read(args.output_dir / "paper.json"),
        read(args.output_dir / "review.json"),
        read(args.ruleset),
        report,
        args.pdf,
        args.pages,
    )
    print(json.dumps(card, ensure_ascii=False, indent=2, allow_nan=False))
