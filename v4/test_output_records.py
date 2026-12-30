"""Offline checks for report indexing. No model, network, application or database."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from output_records import field_index, ingest, pointer


def source(key, name, pages=4):
    return dict(id=key, name=name, hash=sha256(key.encode()).hexdigest(), pages=pages)


A, B = source("A", "paper.pdf"), source("B", "supplement.pdf")
ALIASES = ["01.pdf", "02.pdf"]


class IndexTests(TestCase):
    def parse(self, docs, inputs=None, aliases=None):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, doc in docs.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(doc, bytes):
                    path.write_bytes(doc)
                else:
                    path.write_text(json.dumps(doc), encoding="utf-8")
            result = ingest(root, list(docs), inputs or [A, B], aliases or ALIASES)
        # The HTTP response and the SQL JSON column both require valid UTF-8.
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return result

    def test_indices_keep_original_positions(self):
        doc = dict(
            source=dict(file="01.pdf", sha256=A["hash"]),
            evidence=[None, "broken", dict(id="E", label="12", page=3)],
            findings=[False, dict(id="F", title="12", evidence_ids=["E"])],
            custom=[True, [], dict(value=12, links=["E"])],
            bindings=[
                None,
                dict(source="/custom/*/value", target="links", label="input"),
            ],
        )
        result = self.parse({"report.json": doc})
        self.assertEqual(
            [x["source"] for x in result["fields"]],
            ["/findings/1/title", "/evidence/2/label", "/custom/2/value"],
        )
        self.assertEqual(result["fields"][0]["finding_id"], "F")
        self.assertEqual([x["value"] for x in result["fields"]], ["12"] * 3)
        self.assertEqual(result["evidence"][0]["page"], 3)

    def test_multiple_skills_local_ids_and_cross_pdf_evidence(self):
        def review(which):
            return dict(
                rules=[dict(id="R", status="custom", evidence_ids=["E"])],
                evidence=[dict(id="E", file=which, page=1)],
                findings=[
                    dict(id="F", title="same title", evidence_ids=["E"], rule_ids=["R"])
                ],
            )

        out = self.parse(
            {"first/run.json": review("01.pdf"), "second/run.json": review("02.pdf")}
        )
        self.assertEqual(out["counts"], {"custom": 2})
        for n, expected in enumerate((A, B)):
            prefix = f"d{n}."
            evidence = out["evidence"][n]
            self.assertEqual(evidence["file_id"], expected["id"])
            self.assertEqual(evidence["sha256"], expected["hash"])
            self.assertEqual(out["findings"][n]["rule_ids"], [prefix + "R"])
            self.assertEqual(out["fields"][n]["finding_id"], prefix + "F")
            for kind in ("fields", "findings", "rules"):
                self.assertEqual(out[kind][n]["evidence_ids"], [prefix + "E"])

    def test_hash_must_match_when_multiple_inputs(self):
        doc = dict(
            source={"file": "/work/input/01.pdf", "sha256": A["hash"]},
            evidence=[
                dict(id="primary", page=2),
                dict(id="other", page=2, file_id="B", sha256=B["hash"].upper()),
                dict(id="wrong", page=2, file="01.pdf", sha256=B["hash"]),
                dict(id="conflict", page=2, file_id="B", file="01.pdf"),
                dict(id="blank", page=2, sha256=""),
                dict(id="unknown", page=2, file="missing.pdf"),
            ],
        )
        out = self.parse({"review.json": doc})
        self.assertEqual(
            [(e["id"], e["file_id"]) for e in out["evidence"]],
            [("primary", "A"), ("other", "B")],
        )
        doc["source"]["sha256"] = B["hash"]
        self.assertFalse(self.parse({"review.json": doc})["evidence"])

    def test_duplicate_file_names_require_disambiguation(self):
        same = dict(B, name=A["name"])
        doc = dict(
            evidence=[
                dict(id="a", file="paper.pdf", page=1),
                dict(id="b", file="paper.pdf", page=2, sha256=B["hash"]),
                dict(id="c", file_id="A", page=3),
                dict(id="d", file="input/02.pdf", page=4),
            ]
        )
        out = self.parse({"review.json": doc}, [A, same])
        self.assertEqual(
            [(e["id"], e["file_id"]) for e in out["evidence"]],
            [("b", "B"), ("c", "A"), ("d", "B")],
        )

    def test_markdown_and_numbers_are_inert_without_bindings(self):
        doc = dict(
            summary="Page 2, 12 samples, p.3 and 44.1",
            evidence=[dict(id="12", file="01.pdf", page=3)],
            rows=[dict(n=12, page=2), dict(n="12", page=3)],
        )
        out = self.parse({"a.json": doc, "report.md": b"12, 12, 12. Page 2."})
        self.assertFalse(out["fields"])
        self.assertIn("Page 2", out["markdown"])
        doc["bindings"] = [
            dict(field="/rows/0/n", target="12", label="count", derivation="sum")
        ]
        out = self.parse({"review.json": doc})
        self.assertEqual(len(out["fields"]), 1)
        self.assertEqual(out["fields"][0]["source"], "/rows/0/n")
        self.assertEqual(out["fields"][0]["derivation"], "sum")

    def test_opaque_fields_and_pointer_escapes(self):
        doc = {
            "a/b": {"c~d": 0},
            "a.b": 1,
            "a": {"b": 2},
            "entries": [dict(term="word", source_ids=["E", "E"])],
            "bindings": [
                dict(field="/a~1b/c~0d", target="E"),
                dict(source="/a.b", evidence_ids=["E"]),
                dict(source="/a/b", target="E"),
                dict(field="/entries/0/term", target="source_ids"),
            ],
        }
        out = field_index(doc, {"E": {}})
        self.assertEqual([row["value"] for row in out], ["0", "1", "2", "word"])
        self.assertEqual(len(set(row["id"] for row in out)), 4)
        self.assertEqual(out[-1]["evidence_ids"], ["E"])
        self.assertEqual(pointer(doc, "/a~1b/c~0d"), 0)

    def test_unsafe_indices_and_incomplete_refs_never_link(self):
        paths = [
            "/rows/00/n",
            "/rows/-1/n",
            "/rows/5/n",
            "/rows/+0/n",
            "/rows/" + "9" * 5000 + "/n",
            "/rows/0/missing",
            "/rows/0",
            "/rows/*/*/n",
            "/invalid~2",
            "bad",
            "",
            None,
            {},
            [],
        ]
        invalid = [dict(field=p, target="A") for p in paths]
        invalid.extend(
            dict(field="/rows/0/n", target=v)
            for v in [None, [], True, [{}], ["A", "X"], ["A", []], {"id": "A"}]
        )
        doc = {"rows": [{"n": 2}], "invalid~2": 2, "bindings": invalid}
        self.assertEqual(
            field_index(
                doc, {"A": {}}, [None, 42, {"field": "/rows/*/n", "target": []}]
            ),
            [],
        )
        self.assertEqual(field_index(None, {}), [])

    def test_bad_geometry_duplicate_or_mixed_refs(self):
        doc = dict(
            evidence=[
                dict(
                    id="E",
                    page=1,
                    file="01.pdf",
                    rects=[
                        [],
                        True,
                        [True, 0, 1, 1],
                        [0, 0, 0, 0],
                        [0.9, 0, 0.2, 1],
                        [0, 0, 1, 1],
                    ],
                ),
                dict(id="dup", page=1, file="01.pdf"),
                dict(id="dup", page=2, file="02.pdf"),
                dict(id="bad", page=5, file="02.pdf"),
                dict(id="flag", page=True, file="01.pdf"),
                dict(id="..", page=1, file="01.pdf"),
                dict(id="data", page=1, file="table.csv"),
            ],
            findings=[
                dict(id="F", title="same", evidence_ids=["dup", "E"]),
                dict(id="Z", title="ambiguous", evidence_ids=["E"]),
                dict(id="Z", title="ambiguous", evidence_ids=["bad"]),
            ],
        )
        out = self.parse({"report.json": doc}, [A, B, source("C", "table.csv")])
        self.assertEqual([e["id"] for e in out["evidence"]], ["E"])
        self.assertEqual(out["evidence"][0]["rects"], [[0, 0, 1, 1]])
        self.assertEqual([f["id"] for f in out["findings"]], ["F"])
        self.assertFalse(out["findings"][0]["evidence_ids"])
        self.assertFalse(out["fields"])

    def test_damaged_optional_output_isolated(self):
        doc = dict(
            summary="ok",
            limitations=[[], None, "good", "\udfff"],
            rules=[
                {"id": "bad", "status": []},
                {"id": "R", "status": "ok", "title": [], "required": "no"},
            ],
            findings=[
                dict(
                    id="F",
                    question={},
                    description="ok",
                    category=["bad"],
                    title=float("inf"),
                )
            ],
            bindings=[{"field": {}, "target": []}, True],
            evidence=[{"id": []}],
        )
        out = self.parse(
            {
                "a.json": b"{",
                "b.json": b"\xff",
                "c.json": b'{"a":0,"a":1,"summary":"dupe"}',
                "d.json": b'{"title":"bad","authors":[],"float":1e999}',
                "ok.JSON": doc,
            }
        )
        self.assertFalse(out["paper"])
        self.assertEqual(out["limitations"], ["good"])
        self.assertEqual(out["summary"], "ok")
        self.assertEqual(out["counts"], {"ok": 1})
        self.assertIs(out["rules"][0]["required"], False)
        self.assertEqual(out["findings"][0]["question"], "ok")
        self.assertEqual(out["findings"][0]["category"], "")

    def test_outside_files_are_never_opened(self):
        with TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = parent / "files"
            root.mkdir()
            text = parent / "outside.md"
            text.write_text("private")
            (root / "link.md").symlink_to(text)
            out = ingest(
                root, ["../outside.md", text, "link.md", None, "missing.md"], [], []
            )
            self.assertFalse(out["markdown"])

    def test_conflicting_bindings_and_ambiguous_array_keys(self):
        doc = dict(
            evidence=[dict(id="a", label="12"), dict(id="b", label="12")],
            findings=[dict(id="match 2", title="12", evidence_ids=["b"])],
            amount=12,
            bindings=[
                dict(field="/amount", target="a"),
                dict(field="/amount", target="b"),
                dict(field="/evidence/1/label", target="a"),
                dict(field="/findings/0/title", target="a"),
            ],
        )
        rows = field_index(doc, {"a", "b"})
        self.assertEqual(
            {row["source"]: row["evidence_ids"] for row in rows},
            {
                "/evidence/0/label": ["a"],
                "/evidence/1/label": ["b"],
                "/findings/0/title": ["b"],
            },
        )

    def test_original_bindings_extra_mapping_and_multi_target(self):
        doc = dict(
            findings=[dict(id="Finding/1", title="Review", evidence_ids=["E1", "E2"])],
            evidence=[dict(id="E1", label="A"), dict(id="E2", label="B")],
            rules=[dict(id="Rule/1", reason="Why", evidence_ids=["E2"])],
        )
        extra = [
            dict(source="/evidence/*/label", target="id", label="Quote"),
            dict(source="/findings/*/title", target="evidence_ids", label="Topic"),
            dict(source="/rules/0/reason", target="evidence_ids", label="Basis"),
        ]
        rows = field_index(doc, {"E1", "E2"}, extra)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["label"], "Topic")
        self.assertEqual(rows[0]["finding_id"], "Finding/1")
        self.assertEqual(rows[0]["evidence_ids"], ["E1", "E2"])
        self.assertEqual(rows[-1]["evidence_ids"], ["E2"])


if __name__ == "__main__":
    main()
