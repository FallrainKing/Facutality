"""Validate Skill output only. No document parser, inferred findings or generated anchors."""

import fastjsonschema
from v3.contract.build_card import project, require
from .core import *

schemas = {
    name: fastjsonschema.compile(
        json.loads(
            (
                Path(__file__).parents[1] / "contract" / (name + ".schema.json")
            ).read_text()
        )
    )
    for name in ("paper", "review", "ruleset")
}


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate key")
    return data


def load(file, name):
    require(file.stat().st_size < 8 * 1024**2, "size")
    value = json.loads(file.read_text("utf-8-sig"), object_pairs_hook=unique)
    dump(value).encode()
    schemas[name](value)
    return value


def outputs(work, report, files):
    out = work / "output"
    card = {
        "type": "internal_review",
        "mode": "basic",
        "warnings": [],
        "coverage": "unknown",
    }
    source = None
    docs = {}
    for name in ("paper", "review"):
        f = out / (name + ".json")
        if not f.exists():
            continue
        try:
            doc = load(f, name)
            src = doc["source"]
            match = next(
                x
                for x in files
                if x["alias"] == src["file"] and x["sha"] == src["sha256"]
            )
            require(not source or source == src, "mismatch")
            if name == "paper":
                part = project(doc, None, None, report)
            else:
                ruleset = load(work / "skills/1/ruleset.json", "ruleset")
                part = project(None, doc, ruleset, report)
                for rule in doc["rules"]:
                    for artifact in rule.get("artifacts", []):
                        require(
                            (out / artifact).is_file()
                            and artifact
                            not in ("report.md", "paper.json", "review.json"),
                            "artifact",
                        )
                part["evidence"] = doc["evidence"]
                part["rules"] = doc["rules"]
                applicable = [
                    i for i in doc["rules"] if i["status"] != "not_applicable"
                ]
                part["coverage"] = (
                    "limited"
                    if part["open_required_rule_ids"]
                    or any(i["status"] != "verified" for i in applicable)
                    else ("declared" if applicable else "unknown")
                )
            source = src
            docs[name] = doc
            card.update(part, mode="enhanced", attachment=match["id"])
        except Exception as e:
            card["warnings"].append(name + ".json 未通过校验 · " + type(e).__name__)
    return card, docs


def publish(c, row, work, result):
    j = row["id"]
    files = rows(
        c,
        """select a.id,a.alias,a.sha from attachments a join posts p on p.id=a.post join versions v on v.submission=p.submission and v.num=p.version where v.id=%s and p.kind='upload' and a.domain=%s""",
        row["version_id"],
        row["domain"],
    )
    card, docs = outputs(work, result["formal"], files)
    meta = None
    if "paper" in docs:
        p = docs["paper"]
        meta = uid()
        run(
            c,
            "insert into paper_metadata values(%s,%s,%s,%s,%s,1,%s,%s,%s,NULL,NULL,%s)",
            meta,
            j,
            row["version_id"],
            row["domain"],
            card["attachment"],
            p["title"],
            p["abstract"],
            dump(p),
            now(),
        )
        for i, a in enumerate(p["affiliations"]):
            run(
                c,
                "insert into paper_affiliations values(%s,%s,%s,%s)",
                meta,
                a["id"],
                i,
                a["name"],
            )
        for i, a in enumerate(p["authors"]):
            run(
                c,
                "insert into paper_authors values(%s,%s,%s,%s)",
                meta,
                a["id"],
                i,
                a["name"],
            )
            for org in a["affiliation_ids"]:
                run(
                    c,
                    "insert into paper_author_affiliations values(%s,%s,%s)",
                    meta,
                    a["id"],
                    org,
                )
    for k in ("findings", "rules", "evidence"):
        for item in card.get(k, []):
            run(
                c,
                "insert into review_" + k + " values(%s,%s,%s)",
                j,
                item["id"],
                dump(item),
            )
    run(
        c,
        "insert into review_results values(%s,%s,%s,%s,%s,%s,%s)",
        j,
        meta,
        card.get("summary"),
        card["coverage"],
        hashstr(result["formal"]),
        dump(card),
        dump(docs.get("review")),
    )
    event(
        c,
        j,
        "Skill 交付 · " + (" / ".join(docs) or "普通报告"),
        warnings=card["warnings"],
        coverage=card["coverage"],
    )
