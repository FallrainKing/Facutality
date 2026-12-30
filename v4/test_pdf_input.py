"""Offline PDF ingestion tests with real, synthetic pages and no database."""

import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

import pymupdf


def require(ok, message):
    if not ok:
        raise ValueError(message)


spec = spec_from_file_location(
    "offline_resources", Path(__file__).with_name("resources.py")
)
resources = module_from_spec(spec)
with patch.dict(
    sys.modules,
    {
        "db": SimpleNamespace(require=require),
        "contracts": SimpleNamespace(),
        "governance": SimpleNamespace(snapshot=None),
        "skill_packages": SimpleNamespace(execution_skill=None, unpack=None),
    },
):
    spec.loader.exec_module(resources)


class PDFInput(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "input.pdf"

    def pdf(self, pages, **options):
        with pymupdf.open() as doc:
            for text in pages:
                page = doc.new_page()
                if text:
                    page.insert_text((50, 50), text)
                else:
                    page.draw_rect((40, 40, 80, 80))
            doc.save(self.path, **options)

    def test_mixed_preserves_page_numbers_and_original(self):
        self.pdf(["Beginning", "", "End"])
        source = self.path.read_bytes()
        text, count = resources.extract(self.path)
        self.assertEqual(count, 3)
        self.assertTrue(text.startswith("【第1页/段】\nBeginning\n【第2页/段】\n"))
        self.assertIn("未核实", text)
        self.assertTrue(text.endswith("【第3页/段】\nEnd"))
        self.assertEqual(source, self.path.read_bytes())

    def test_no_text_warns_for_every_page_without_ocr(self):
        self.pdf(["", ""])
        with patch.object(pymupdf.Page, "get_textpage_ocr", side_effect=AssertionError):
            text, count = resources.extract(self.path)
        self.assertEqual(count, 2)
        for word in ("未核实", "OCR", "视觉工具"):
            self.assertEqual(text.count(word), count)

    def test_character_budget_excludes_placeholders(self):
        self.pdf(["", ""])
        for n in (300000, 300001):
            with patch.object(pymupdf.Page, "get_text", side_effect=["x" * n, ""]):
                if n == 300000:
                    self.assertIn("未核实", resources.extract(self.path)[0])
                else:
                    self.assertRaises(ValueError, resources.extract, self.path)

    def test_encrypted_original_still_rejected(self):
        self.pdf([""], encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="test")
        self.assertRaises(ValueError, resources.extract, self.path)

    def test_page_limit_still_applies(self):
        with pymupdf.open() as doc:
            for _ in range(301):
                doc.new_page()
            doc.save(self.path)
        with self.assertRaisesRegex(ValueError, "300 页"):
            resources.extract(self.path)

    def test_empty_plain_text_still_rejected(self):
        path = self.path.with_suffix(".txt")
        path.touch()
        self.assertRaises(ValueError, resources.extract, path)


if __name__ == "__main__":
    main()
