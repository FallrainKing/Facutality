"""Run inside the isolated tools image, without network access or user data."""

from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import shutil

from PIL import Image, ImageDraw, ImageFont
import docx
import openpyxl
import pandas as pd
import pptx
import pymupdf
import pytesseract
from bs4 import BeautifulSoup


def smoke():
    for app in "curl rg jq zip unzip pdftotext pdftoppm pdfinfo tesseract".split():
        assert shutil.which(app), app
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        image = Image.new("RGB", (820, 120), color="white")
        font = ImageFont.truetype("DejaVuSans.ttf", 54)
        ImageDraw.Draw(image).text((30, 15), "Review 2468", font=font, fill="black")
        image.save(root / "scan.png")
        source = root / "source.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), "Review document")
            page = pdf.new_page(width=820, height=120)
            page.insert_image(page.rect, filename=str(root / "scan.png"))
            assert not page.get_text()
            pdf.save(source)
        text = subprocess.check_output(["pdftotext", str(source), "-"])
        assert b"Review document" in text and b"2468" not in text
        subprocess.run(["pdftoppm", "-f", "2", "-l", "2", "-singlefile", "-png",
                        str(source), str(root / "page")], check=True)
        assert {"eng", "chi_sim"} <= set(pytesseract.get_languages())
        with Image.open(root / "page.png") as img:
            assert "2468" in pytesseract.image_to_string(img, lang="eng", config="--psm 7")
        print("PASS text page, scanned page OCR and installed languages")
        book = openpyxl.Workbook()
        book.active.append(["value"])
        book.active.append([2468])
        book.save(root / "values.xlsx")
        assert pd.read_excel(root / "values.xlsx")["value"].sum() == 2468
        doc = docx.Document()
        doc.add_paragraph("Review")
        doc.save(root / "note.docx")
        assert docx.Document(root / "note.docx").paragraphs[0].text == "Review"
        slides = pptx.Presentation()
        slides.slides.add_slide(slides.slide_layouts[0]).shapes.title.text = "Review"
        slides.save(root / "note.pptx")
        assert pptx.Presentation(root / "note.pptx").slides[0].shapes.title.text == "Review"
        assert BeautifulSoup("<title>Document</title>", "html.parser").title.text == "Document"
        print("PASS XLSX, DOCX, PPTX and HTML round trips")


if __name__ == "__main__":
    smoke()
