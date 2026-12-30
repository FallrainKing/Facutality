"""Minimal generic producer. The host supplies an input folder and an output folder."""
import argparse
import hashlib
import json
from pathlib import Path
import pymupdf

cli = argparse.ArgumentParser()
cli.add_argument("page", type=int)
cli.add_argument("--input", type=Path, default=Path("/work/input"))
cli.add_argument("--out", type=Path, default=Path("/work/output"))
args = cli.parse_args()
files = sorted(args.input.glob("*.pdf"))
if len(files) != 1:
    cli.error("请提供一份 PDF")
paper = files[0]
with pymupdf.open(paper) as doc:
    if not 1 <= args.page <= len(doc):
        cli.error("页码超出原件范围")
    page = doc[args.page - 1]
    lines = [s.strip() for s in page.get_text().splitlines() if 20 <= len(s.strip()) <= 120]
    quote = next((s for s in lines if len(page.search_for(s)) == 1), None)
    if not quote:
        cli.error("此页没有可唯一定位的文字")
args.out.mkdir(parents=True, exist_ok=True)
payload = {
    "excerpt": quote,
    "bindings": [{"field": "/excerpt", "target": "ref1", "label": "原文选段"}],
    "evidence": [{"id": "ref1", "file": paper.name, "page": args.page, "quote": quote,
                  "sha256": hashlib.sha256(paper.read_bytes()).hexdigest()}]
}
(args.out / "excerpt.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
(args.out / "report.md").write_text(f"# 原文选段\n\n第 {args.page} 页\n\n> {quote}\n", encoding="utf-8")
print(json.dumps(payload, ensure_ascii=False))
