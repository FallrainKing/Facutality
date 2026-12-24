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


def empty_page(p, text, assets):
    """Only skip pages whose render has no ink outside a possible folio."""
    import re
    if assets or not re.fullmatch(r"\s*(?:[-–—]?\s*\d{1,5}\s*[-–—]?)?\s*",text):
        return False
    if p.rect.width < 1 or p.rect.height < 1:
        return False
    scale=min(2,1400/max(p.rect.width,p.rect.height))
    pix=p.get_pixmap(matrix=fitz.Matrix(scale,scale),colorspace=fitz.csGRAY,alpha=False)
    if text.strip():
        words=p.get_text("words")
        if not words:
            return False
        for word in words:
            box=fitz.Rect(word[:4])*p.rotation_matrix
            if box.y0 < p.rect.height*.85 and box.y1 > p.rect.height*.15:
                return False
            box=box*fitz.Matrix(scale,scale)
            pix.set_rect((box+(-2,-2,2,2)).irect,(255,))
    return min(pix.samples,default=0)>=249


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
                    blank=empty_page(p,text,assets),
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
