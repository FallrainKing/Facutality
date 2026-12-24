"""Build a bounded Firework-compatible page index inside the no-network worker sandbox."""

from pathlib import Path
import json
import csv
import pymupdf as fitz


def rect(r, p):
    r = r * p.rotation_matrix
    return [
        round(n, 6)
        for n in (
            r.x0 / p.rect.width,
            r.y0 / p.rect.height,
            r.width / p.rect.width,
            r.height / p.rect.height,
        )
    ]


def pdf(path):
    out = []
    with fitz.open(path) as doc:
        for page in list(range(min(len(doc), 400))):
            p = doc[page]
            text = p.get_text()[:18000]
            images = {}
            for image in p.get_image_info(xrefs=True)[:100]:
                ref = str(image["xref"])
                if ref != "0":
                    images[ref] = rect(fitz.Rect(image["bbox"]), p)
            # Firework anchor rule: retain the source page and actual text geometry.
            lines = []
            for b in p.get_text("blocks")[:350]:
                if b[6] == 0:
                    lines.append([b[4][:550], rect(fitz.Rect(b[:4]), p)])
            out.append(dict(page=page + 1, text=text, images=images, blocks=lines))
    return out


def sheet(path):
    if path.suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = book.active.iter_rows(values_only=True, max_row=100, max_col=25)
    else:
        rows = csv.reader(
            path.open(encoding="utf-8-sig", errors="replace"),
            delimiter="\t" if path.suffix == ".tsv" else ",",
        )
    text = []
    for i, row in enumerate(rows):
        if i >= 100:
            break
        text.append(
            str(i + 1)
            + " | "
            + " | ".join(str(v or "") if v is None else str(v) for v in row[:25])[:480]
        )
    return [dict(page=1, text="\n".join(text), images={}, blocks=[])]


out = {}
for path in sorted(Path("/input").iterdir()):
    try:
        out[path.name] = pdf(path) if path.suffix == ".pdf" else sheet(path)
    except Exception:
        out[path.name] = []
Path("/output/pages.json").write_text(json.dumps(out, ensure_ascii=False))
