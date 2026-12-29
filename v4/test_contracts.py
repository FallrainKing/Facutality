import unittest
import contracts as s
import json


class Contract(unittest.TestCase):
    def test_manifest_names(self):
        old = json.dumps(self.man)
        new = json.dumps(self.man, indent=4, sort_keys=True)
        for names in [
            {"factuality.json": new},
            {"facutality.json": old},
            {"facutality.json": old, "factuality.json": new},
        ]:
            self.assertEqual(s.manifest(dict(refs=names, script="yes")).skill_id, "a")
        with self.assertRaisesRegex(ValueError, "冲突"):
            s.manifest(
                {
                    "refs": {
                        "facutality.json": old,
                        "factuality.json": json.dumps(dict(self.man, mode="model")),
                    }
                }
            )
        self.assertIsNone(s.manifest({}))

    def setUp(self):
        self.man = dict(
            version="1.0",
            skill_id="a",
            mode="script",
            plan=[
                dict(label=i, check_id="a." + i, required=True) for i in ("one", "two")
            ],
        )
        self.d = s.initial(
            {
                "skills": [
                    {
                        "id": "x",
                        "script": "yes",
                        "name": "x",
                        "refs": {"facutality.json": json.dumps(self.man)},
                    }
                ]
            },
            [dict(id="doc", pages=3)],
        )
        self.check = dict(
            check_id="a.one",
            status="pass",
            basis="ok",
            evidence=[dict(file_id="doc", locator="第2页", observation="text")],
        )
        self.e = dict(type="check.result", event_id="1", payload=dict(check=self.check))

    def test_model_empty_nested_findings(self):
        self.d["plan"]["a.one"]["mode"] = "model"
        answer = dict(
            checks=[self.check | {"findings": []}],
            findings=[],
            expert=dict(
                judgment="no_issue_found",
                summary="清单已查",
                priority_ids=[],
                limitations=[],
                next_step="核查余项",
            ),
        )
        s.finish(self.d, json.dumps(answer))
        self.assertEqual(s.card(self.d)["assessed"], 1)
        self.assertFalse(self.d["warnings"])

    def test_paragraph_is_not_page(self):
        e = self.check["evidence"][0]
        e.update(page=3, locator="6.1 Machine Translation 第2段")
        s.accept(self.d, self.check, [], "script")
        self.assertEqual(self.d["checks"]["a.one"]["evidence"][0]["page"], 3)

    def test_conflicting_page(self):
        self.check["evidence"][0].update(page=3, locator="第2页 第3段")
        self.assertRaises(ValueError, s.accept, self.d, self.check, [], "script")

    def test_old(self):
        d = s.initial(dict(skills=[{}]), [])
        s.finish(d, "opinion")
        self.assertEqual(s.brief(d), "opinion")
        self.assertFalse(s.card(d)["planned"])

    def test_dedupe(self):
        self.assertTrue(s.ingest(self.d, "a", self.e))
        self.assertFalse(s.ingest(self.d, "a", self.e))
        self.check["basis"] = "changed"
        self.assertRaises(ValueError, s.ingest, self.d, "a", self.e)
        self.assertEqual(s.card(self.d)["assessed"], 1)

    def test_scope(self):
        self.assertRaises(ValueError, s.ingest, self.d, "b", self.e)
        self.assertRaises(ValueError, s.accept, self.d, self.check, [], "model")
        for extra in ({"file_id": "other"}, {"page": 8}, {"artifact_id": "missing"}):
            c = self.check | dict(evidence=[self.check["evidence"][0] | extra])
            self.assertRaises(ValueError, s.accept, self.d, c, [], "script")
        self.assertRaises(
            ValueError, s.accept, self.d, self.check | dict(evidence=[]), [], "script"
        )
        self.assertEqual(s.card(self.d)["assessed"], 0)

    def test_missing(self):
        self.check.update(status="not_applicable", evidence=[])
        s.ingest(self.d, "a", self.e)
        s.finish(self.d, "incomplete")
        self.assertEqual(s.card(self.d)["gaps"], 2)
        self.assertTrue(self.d["warnings"])

    def test_high(self):
        self.check.update(status="issue")
        self.e["payload"]["findings"] = [
            dict(
                id="f" + str(i),
                check_ids=["a.one"],
                impact="high",
                claim="fact",
                action="review",
            )
            for i in range(5)
        ]
        s.ingest(self.d, "a", self.e)
        self.assertEqual(len(s.card(self.d)["top"]), 3)
        self.assertEqual(s.card(self.d)["high"], 5)
        self.assertIn("f4", s.brief(self.d))

    def test_files(self):
        self.assertRaises(
            ValueError,
            s.Artifact.model_validate,
            dict(id="x", name="../x.csv", text="x"),
        )
        self.assertRaises(
            ValueError, s.Artifact.model_validate, dict(id="x", name="x.html", text="x")
        )

    def test_malformed(self):
        for answer in (
            "{}",
            '{"checks":[null],"findings":[2]}',
            '{"expert":"invalid"}',
        ):
            s.finish(self.d, answer)
            self.assertFalse(self.d["expert"])


if __name__ == "__main__":
    unittest.main()
