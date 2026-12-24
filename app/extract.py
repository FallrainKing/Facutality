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
        for page in range(len(doc)):
            p = doc[page]
            text = p.get_text()
            images = {}
            assets = []
            for image in p.get_image_info(xrefs=True):
                ref = str(image["xref"])
                assets.append(
                    dict(
                        ref=ref,
                        rect=rect(fitz.Rect(image["bbox"]), p),
                        width=image["width"],
                        height=image["height"],
                        digest=image["digest"].hex(),
                    )
                )
                if ref != "0":
                    images[ref] = rect(fitz.Rect(image["bbox"]), p)
            # Firework anchor rule: retain the source page and actual text geometry.
            lines = []
            for b in p.get_text("blocks")[:350]:
                if b[6] == 0:
                    lines.append([b[4][:550], rect(fitz.Rect(b[:4]), p)])
            out.append(
                dict(
                    page=page + 1,
                    text=text,
                    assets=assets,
                    toc=doc.get_toc() if page == 0 else [],
                    images=images,
                    blocks=lines,
                )
            )
    return out


def sheet(path):
    if path.suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)

        def sheets():
            for ws in book.worksheets:
                ws.reset_dimensions()
                yield ws.title, ws.iter_rows(values_only=True)

        source = sheets()
    else:
        source = [
            (
                "",
                csv.reader(
                    path.open(encoding="utf-8-sig", newline=""),
                    delimiter="\t" if path.suffix == ".tsv" else ",",
                ),
            )
        ]
    pages = []
    for name, rows in source:
        buf = []

        def flush():
            if buf:
                pages.append(
                    dict(
                        page=len(pages) + 1,
                        text="\n".join(buf),
                        sheet=name,
                        images={},
                        blocks=[],
                    )
                )
                buf.clear()

        for i, row in enumerate(rows, 1):
            buf.append(
                str(i) + " | " + json.dumps(row, ensure_ascii=False, default=str)
            )
            if len(buf) == 100:
                flush()
        flush()
    return pages


out = {}
for path in sorted(Path("/input").iterdir()):
    try:
        out[path.name] = pdf(path) if path.suffix == ".pdf" else sheet(path)
    except Exception:
        out[path.name] = []
Path("/output/pages.json").write_text(json.dumps(out, ensure_ascii=False))
