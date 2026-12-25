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

    if assets or not re.fullmatch(r"\s*(?:[-–—]?\s*\d{1,5}\s*[-–—]?)?\s*", text):
        return False
    if p.rect.width < 1 or p.rect.height < 1:
        return False
    scale = min(2, 1400 / max(p.rect.width, p.rect.height))
    pix = p.get_pixmap(
        matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False
    )
    if text.strip():
        words = p.get_text("words")
        if not words:
            return False
        for word in words:
            box = fitz.Rect(word[:4]) * p.rotation_matrix
            if box.y0 < p.rect.height * 0.85 and box.y1 > p.rect.height * 0.15:
                return False
            box = box * fitz.Matrix(scale, scale)
            pix.set_rect((box + (-2, -2, 2, 2)).irect, (255,))
    return min(pix.samples, default=0) >= 249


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
                    blank=empty_page(p, text, assets),
                    assets=assets,
                    toc=doc.get_toc() if page == 0 else [],
                    images=images,
                    blocks=lines,
                )
            )
    return out


def sheet(path):
    if path.suffix == ".xls":
        import xlrd

        book = xlrd.open_workbook(str(path), on_demand=True)

        def legacy():
            for ws in book.sheets():
                yield ws.name, (ws.row_values(i) for i in range(ws.nrows))

        source = legacy()
    elif path.suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(
            path, read_only=True, data_only=False, keep_links=False
        )

        values = openpyxl.load_workbook(
            path, read_only=True, data_only=True, keep_links=False
        )

        def render(ws, cached):
            for row, nums in zip(
                ws.iter_rows(), cached.iter_rows(values_only=True), strict=True
            ):
                yield [
                    dict(formula=str(c.value), cached=n)
                    if c.data_type == "f"
                    else c.value
                    for c, n in zip(row, nums, strict=True)
                ]

        def sheets():
            for ws in book.worksheets:
                ws.reset_dimensions()
                values[ws.title].reset_dimensions()
                yield ws.title, render(ws, values[ws.title])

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


def office_pages(path):
    import posixpath
    import zipfile
    from defusedxml.ElementTree import fromstring

    def rels(name):
        base, leaf = posixpath.split(name)
        part = posixpath.join(base, "_rels", leaf + ".rels")
        if part not in archive.namelist():
            return {}
        result = {}
        for rel in xml(part):
            if rel.get("TargetMode") == "External":
                continue
            target = posixpath.normpath(
                posixpath.join(base, rel.get("Target", ""))
            ).lstrip("/")
            if target in archive.namelist() and not target.startswith("../"):
                result[rel.get("Id")] = (target, rel.get("Type", "").rsplit("/", 1)[-1])
        return result

    def xml(name):
        nonlocal remaining
        size = archive.getinfo(name).file_size
        remaining -= size
        if size > 20_000_000 or remaining < 0:
            raise ValueError("Office XML exceeds limit")
        return fromstring(archive.read(name))

    def text_of(node):
        return "".join(t.text or "" for t in node.findall(".//{*}t"))

    def paragraphs(root):
        for node in root:
            name = node.tag.rsplit("}", 1)[-1]
            if name == "tbl":
                for row in node.findall("./{*}tr"):
                    yield " | ".join(text_of(cell) for cell in row.findall("./{*}tc"))
            elif name == "p":
                text = text_of(node)
                if text.strip():
                    yield text
            else:
                yield from paragraphs(node)

    remaining = 100_000_000
    pages = []
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > 20000:
            raise ValueError("too many parts")
        if path.suffix == ".docx":
            lines = list(paragraphs(xml("word/document.xml")))
            for name in ("word/footnotes.xml", "word/endnotes.xml"):
                if name in archive.namelist():
                    lines.extend(paragraphs(xml(name)))
            for k in range(0, len(lines), 60):
                pages.append(
                    block(len(pages) + 1, "\n".join(lines[k : k + 60]), "文档段落组")
                )
            return pages
        main = "ppt/presentation.xml"
        links = rels(main)
        for item in xml(main).findall("./{*}sldIdLst/{*}sldId"):
            rel = next(v for k, v in item.attrib.items() if k.endswith("}id"))
            slide, kind = links[rel]
            if kind != "slide":
                raise ValueError("bad slide relationship")
            root = xml(slide)
            lines = list(paragraphs(root))
            linked = rels(slide)
            for child, typ in linked.values():
                if typ == "notesSlide":
                    lines += ["讲者备注 " + v for v in paragraphs(xml(child))]
                if typ == "chart":
                    for series in xml(child).findall(".//{*}ser"):
                        values = [v.text for v in series.findall(".//{*}v") if v.text]
                        if values:
                            lines.append("图表缓存 " + " | ".join(values))
            pages.append(
                block(
                    len(pages) + 1,
                    "\n".join(lines),
                    "幻灯片",
                    media=sum(t == "image" for _, t in linked.values()),
                )
            )
    return pages


def block(number, text, label, **kw):
    return dict(page=number, text=text, section=label, blocks=[], images={}, **kw)


def legacy_ppt(path):
    # Binary PowerPoint stores slide text in outline and drawing records.
    # Record order does not guarantee visible slide order. Never assign slide numbers.
    import olefile, struct

    with olefile.OleFileIO(str(path)) as doc:
        if doc.get_size("PowerPoint Document") > 64000000 or doc.exists(
            "EncryptedSummary"
        ):
            raise ValueError("unsupported presentation")
        raw = doc.openstream("PowerPoint Document").read()

    def strings(start, end, depth=0):
        if depth > 40:
            raise ValueError("nested PowerPoint records")
        while start + 8 <= end:
            flags, kind, size = struct.unpack_from("<HHI", raw, start)
            start += 8
            stop = start + size
            if stop > end:
                break
            if flags & 15 == 15:
                yield from strings(start, stop, depth + 1)
            elif kind in (4000, 4008):
                value = (
                    raw[start:stop]
                    .decode("utf-16le" if kind == 4000 else "latin1", errors="replace")
                    .strip("\0 \r\n")
                )
                if value:
                    yield value.replace("\r", "\n")
            start = stop

    lines = list(strings(0, len(raw)))
    return [
        block(1 + i // 30, "\n".join(lines[i : i + 30]), "PPT 文本记录组")
        for i in range(0, len(lines), 30)
    ]


def native(path):
    if path.suffix == ".pdf":
        return pdf(path)
    if path.suffix in (".pptx", ".docx"):
        return office_pages(path)
    if path.suffix == ".ppt":
        return legacy_ppt(path)
    return sheet(path)


def main():
    out = {}
    workspace = Path("/work/input").is_dir()
    for path in sorted(Path("/work/input" if workspace else "/input").iterdir()):
        try:
            out[path.name] = native(path)
        except Exception:
            out[path.name] = []
    Path("/tmp/pages.json" if workspace else "/output/pages.json").write_text(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
