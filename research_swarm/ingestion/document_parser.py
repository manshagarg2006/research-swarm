"""Format dispatch: turn fetched bytes into passages with provenance.

Each passage: {page, section, paragraph, text, kind}. Supported: PDF (incl.
scanned via OCR), HTML (trafilatura, BeautifulSoup fallback), DOCX, DOC
(via macOS ``textutil`` when present), XLSX, CSV, PPTX, TXT, Markdown, JSON
and XML.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from ..utils.security import detect_prompt_injection
from .metadata_extractor import extract_references, find_dois, html_metadata
from .pdf_extractor import extract_pdf
from .pdf_worker import extract_pdf_isolated
from .table_extractor import csv_table, html_tables, rows_to_text

MIN_PARA_CHARS = 30


def _split_paragraphs(text: str, page: int | None = None, section: str | None = None, start: int = 0) -> list[dict[str, Any]]:
    out, idx, sec = [], start, section
    for block in re.split(r"\n\s*\n|\n(?=#{1,6} )", text):
        block = block.strip()
        if not block:
            continue
        m = re.match(r"^#{1,6}\s+(.+)$", block)
        if m and "\n" not in block:
            sec = m.group(1).strip()[:120]
            out.append({"page": page, "section": sec, "paragraph": None, "text": sec, "kind": "heading"})
            continue
        clean = re.sub(r"\s+", " ", block)
        if len(clean) < MIN_PARA_CHARS:
            continue
        idx += 1
        out.append({"page": page, "section": sec, "paragraph": idx, "text": clean, "kind": "text"})
    return out


def _restore_html_sections(passages: list[dict[str, Any]], html: str) -> None:
    """Trafilatura drops headings in precision mode; map each paragraph back to the
    heading that precedes it in the original HTML so section provenance survives."""
    soup = BeautifulSoup(html, "lxml")
    section, spans = None, []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "td"]):
        text = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if el.name.startswith("h") and el.name != "h1":
            section = text[:120] or section
        elif text:
            spans.append((text[:80].lower(), section))
    for p in passages:
        if p.get("section") or p.get("kind") == "heading":
            continue
        key = p["text"][:80].lower()
        for start, sec in spans:
            if sec and (key.startswith(start[:60]) or start.startswith(key[:60])):
                p["section"] = sec
                break


def parse_html(data: bytes, url: str = "") -> dict[str, Any]:
    html = data.decode("utf-8", "replace")
    meta = html_metadata(html)
    passages: list[dict[str, Any]] = []
    extractor = "beautifulsoup"
    try:
        import trafilatura

        md = trafilatura.extract(html, url=url or None, output_format="markdown", include_tables=False,
                                 include_comments=False, favor_precision=True)
        if md and len(md) > 200:
            passages = _split_paragraphs(md)
            extractor = "trafilatura"
            _restore_html_sections(passages, html)
    except Exception:  # noqa: BLE001 - fall back to BeautifulSoup
        passages = []
    if not passages:
        soup = BeautifulSoup(html, "lxml")
        for t in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
            t.decompose()
        section, idx = None, 0
        for el in soup.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
            text = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
            if el.name.startswith("h"):
                if text:
                    section = text[:120]
                    passages.append({"page": None, "section": section, "paragraph": None, "text": text, "kind": "heading"})
            elif len(text) >= MIN_PARA_CHARS:
                idx += 1
                passages.append({"page": None, "section": section, "paragraph": idx, "text": text, "kind": "text"})
    passages.extend(html_tables(html))
    return {"passages": passages, "metadata": meta, "pages": None, "title": meta.get("title"), "warnings": [],
            "extractor": extractor}


def parse_docx(data: bytes) -> dict[str, Any]:
    import docx

    d = docx.Document(io.BytesIO(data))
    passages, section, idx = [], None, 0
    for p in d.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        if (p.style.name or "").lower().startswith(("heading", "title")):
            section = text[:120]
            passages.append({"page": None, "section": section, "paragraph": None, "text": text, "kind": "heading"})
        elif len(text) >= MIN_PARA_CHARS:
            idx += 1
            passages.append({"page": None, "section": section, "paragraph": idx, "text": text, "kind": "text"})
    for i, t in enumerate(d.tables):
        rows = [[c.text for c in r.cells] for r in t.rows]
        passages.append({"page": None, "section": f"Table {i + 1}", "paragraph": None, "text": rows_to_text(rows), "kind": "table"})
    cp = d.core_properties
    meta = {"title": cp.title, "authors": [cp.author] if cp.author else [], "published": cp.created.isoformat()[:10] if cp.created else None}
    return {"passages": passages, "metadata": meta, "pages": None, "title": cp.title or None, "warnings": [], "extractor": "python-docx"}


def parse_doc(data: bytes) -> dict[str, Any]:
    exe = shutil.which("textutil") or shutil.which("antiword")
    if not exe:
        return {"passages": [], "metadata": {}, "pages": None, "title": None,
                "warnings": ["legacy .doc needs macOS textutil or antiword"], "extractor": "none"}
    with tempfile.TemporaryDirectory(prefix="rs_doc_") as tmp:
        src = Path(tmp) / "in.doc"
        src.write_bytes(data)
        if exe.endswith("textutil"):
            subprocess.run([exe, "-convert", "txt", "-output", str(Path(tmp) / "out.txt"), str(src)],
                           capture_output=True, timeout=60, check=False)
            text = (Path(tmp) / "out.txt").read_text("utf-8", "replace") if (Path(tmp) / "out.txt").exists() else ""
        else:
            text = subprocess.run([exe, str(src)], capture_output=True, timeout=60, check=False).stdout.decode("utf-8", "replace")
    return {"passages": _split_paragraphs(text), "metadata": {}, "pages": None, "title": None, "warnings": [],
            "extractor": Path(exe).name}


def parse_xlsx(data: bytes) -> dict[str, Any]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    passages = []
    for ws in wb.worksheets[:20]:
        rows = [list(r) for r in ws.iter_rows(max_row=300, values_only=True)]
        if rows:
            passages.append({"page": None, "section": f"Sheet: {ws.title}", "paragraph": None, "text": rows_to_text(rows, 300), "kind": "table"})
    return {"passages": passages, "metadata": {}, "pages": None, "title": None, "warnings": [], "extractor": "openpyxl"}


def parse_pptx(data: bytes) -> dict[str, Any]:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    passages, idx = [], 0
    for sno, slide in enumerate(prs.slides, start=1):
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None and slide.shapes.title.has_text_frame else None
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = re.sub(r"\s+", " ", shape.text_frame.text).strip()
                if len(text) >= MIN_PARA_CHARS:
                    idx += 1
                    passages.append({"page": sno, "section": title, "paragraph": idx, "text": text, "kind": "text"})
            if getattr(shape, "has_table", False) and shape.has_table:
                rows = [[c.text for c in r.cells] for r in shape.table.rows]
                passages.append({"page": sno, "section": title, "paragraph": None, "text": rows_to_text(rows), "kind": "table"})
    return {"passages": passages, "metadata": {}, "pages": len(prs.slides), "title": None, "warnings": [], "extractor": "python-pptx"}


def parse_json(data: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(data.decode("utf-8", "replace"))
    except ValueError:
        return parse_text(data)
    lines: list[str] = []

    def walk(o: Any, path: str = "") -> None:
        if len(lines) > 3000:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o[:500]):
                walk(v, f"{path}[{i}]")
        elif isinstance(o, str) and len(o) >= MIN_PARA_CHARS:
            lines.append(o)
        elif o is not None and not isinstance(o, str):
            lines.append(f"{path}: {o}")
    walk(obj)
    return {"passages": _split_paragraphs("\n\n".join(lines)), "metadata": {}, "pages": None, "title": None,
            "warnings": [], "extractor": "json"}


def parse_xml(data: bytes) -> dict[str, Any]:
    soup = BeautifulSoup(data, "lxml-xml")
    for t in soup(["script", "style"]):
        t.decompose()
    text = "\n\n".join(s.strip() for s in soup.stripped_strings if len(s.strip()) >= MIN_PARA_CHARS)
    title = soup.find("title")
    return {"passages": _split_paragraphs(text), "metadata": {}, "pages": None,
            "title": title.get_text(strip=True) if title else None, "warnings": [], "extractor": "xml"}


def parse_text(data: bytes) -> dict[str, Any]:
    return {"passages": _split_paragraphs(data.decode("utf-8", "replace")), "metadata": {}, "pages": None, "title": None,
            "warnings": [], "extractor": "text"}


def parse_document(data: bytes, kind: str, url: str = "", *, ocr: bool = True, max_chars: int = 400_000,
                   isolate_pdf: bool = True) -> dict[str, Any]:
    if kind == "pdf":
        # Untrusted PDFs are parsed in a child process (see pdf_worker): a MuPDF crash costs one document, not the run.
        res = extract_pdf_isolated(data, ocr=ocr) if isolate_pdf else extract_pdf(data, ocr=ocr)
    elif kind == "html":
        res = parse_html(data, url)
    elif kind == "docx":
        res = parse_docx(data)
    elif kind == "doc":
        res = parse_doc(data)
    elif kind == "xlsx":
        res = parse_xlsx(data)
    elif kind == "pptx":
        res = parse_pptx(data)
    elif kind == "csv":
        res = {"passages": csv_table(data.decode("utf-8", "replace")), "metadata": {}, "pages": None, "title": None,
               "warnings": [], "extractor": "pandas"}
    elif kind == "json":
        res = parse_json(data)
    elif kind == "xml":
        res = parse_xml(data)
    else:
        res = parse_text(data)
    # Enforce the per-document text budget.
    total, kept = 0, []
    for p in res["passages"]:
        total += len(p["text"])
        if total > max_chars:
            res["warnings"].append(f"text truncated at {max_chars} characters")
            break
        kept.append(p)
    res["passages"] = kept
    full = "\n\n".join(p["text"] for p in kept)
    res["dois"] = find_dois(full, 100)
    res["references"] = extract_references(full)
    res["injection_flags"] = detect_prompt_injection(full)
    res["char_count"] = len(full)
    return res
