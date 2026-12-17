"""PDF text extraction with page provenance, headings, tables and OCR fallback.

Primary: PyMuPDF (fitz) with font-size heading detection. Fallback: pypdf.
Pages with almost no extractable text are treated as scanned; they are OCRed
when Tesseract is installed, otherwise flagged ``ocr_unavailable``.
"""

from __future__ import annotations

import io
import re
from statistics import median
from typing import Any

from .ocr import ocr_png, tesseract_available
from .table_extractor import pdf_page_tables

SCANNED_CHARS_PER_PAGE = 40


def _is_heading(text: str, size: float, body: float, bold: bool) -> bool:
    words = text.split()
    if not (1 <= len(words) <= 14) or text.endswith((".", ",", ";")):
        return False
    if re.match(r"^(\d+(\.\d+)*\.?|[IVX]+\.)\s+[A-Z]", text):
        return True
    return size >= body * 1.18 or (bold and size >= body and text[:1].isupper())


def extract_pdf(data: bytes, *, ocr: bool = True, max_pages: int = 400) -> dict[str, Any]:
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover
        return extract_pdf_pypdf(data, max_pages)
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        res = extract_pdf_pypdf(data, max_pages)
        res["warnings"].append(f"PyMuPDF failed: {exc.__class__.__name__}")
        return res
    meta = {k: v for k, v in (doc.metadata or {}).items() if v}
    passages: list[dict[str, Any]] = []
    warnings: list[str] = []
    scanned_pages, ocred = 0, 0
    sizes: list[float] = []
    pages = min(doc.page_count, max_pages)
    for pno in range(pages):
        for b in doc[pno].get_text("dict").get("blocks", []):
            for ln in b.get("lines", []):
                for sp in ln.get("spans", []):
                    if sp.get("text", "").strip():
                        sizes.append(sp.get("size", 10))
        if len(sizes) > 4000:
            break
    body = median(sizes) if sizes else 10.0
    section: str | None = None
    para_idx = 0
    can_ocr = ocr and tesseract_available()
    for pno in range(pages):
        page = doc[pno]
        page_no = pno + 1
        raw = page.get_text("text") or ""
        if len(raw.strip()) < SCANNED_CHARS_PER_PAGE:
            scanned_pages += 1
            if can_ocr:
                try:
                    pix = page.get_pixmap(dpi=200)
                    text = ocr_png(pix.tobytes("png"))
                    ocred += 1
                    for para in _paragraphs(text):
                        para_idx += 1
                        passages.append({"page": page_no, "section": section, "paragraph": para_idx, "text": para, "kind": "ocr"})
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"OCR failed on page {page_no}: {exc}")
            continue
        for b in page.get_text("dict").get("blocks", []):
            if b.get("type") != 0:
                continue
            spans = [sp for ln in b.get("lines", []) for sp in ln.get("spans", [])]
            text = " ".join(" ".join(sp.get("text", "") for sp in ln.get("spans", [])).strip() for ln in b.get("lines", []))
            text = re.sub(r"\s+", " ", text).strip()
            text = re.sub(r"(\w)- (\w)", r"\1\2", text)
            if not text:
                continue
            size = max((sp.get("size", body) for sp in spans), default=body)
            bold = any("bold" in (sp.get("font", "").lower()) for sp in spans)
            if _is_heading(text, size, body, bold):
                section = text[:120]
                passages.append({"page": page_no, "section": section, "paragraph": None, "text": text, "kind": "heading"})
                continue
            prev = passages[-1] if passages else None
            if (prev and prev["kind"] == "text" and prev["page"] == page_no and not re.search(r"[.!?:;\"”)]$", prev["text"])
                    and len(prev["text"]) < 4000):
                prev["text"] = (prev["text"][:-1] + text) if prev["text"].endswith("-") else f"{prev['text']} {text}"
                continue  # continuation of a sentence broken across layout blocks
            para_idx += 1
            passages.append({"page": page_no, "section": section, "paragraph": para_idx, "text": text, "kind": "text"})
        passages.extend(pdf_page_tables(page, page_no))
    if scanned_pages:
        if can_ocr:
            warnings.append(f"{scanned_pages} scanned page(s); {ocred} OCRed with Tesseract")
        else:
            warnings.append(f"{scanned_pages} scanned page(s) not OCRed: tesseract not installed (ocr_unavailable)")
    title = meta.get("title") or next((p["text"] for p in passages if p["kind"] == "heading"), None)
    return {"passages": passages, "metadata": meta, "pages": doc.page_count, "title": title, "warnings": warnings,
            "extractor": "pymupdf" + ("+tesseract" if ocred else ""), "scanned_pages": scanned_pages}


def _paragraphs(text: str) -> list[str]:
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    return [p for p in paras if len(p) > 20]


def extract_pdf_pypdf(data: bytes, max_pages: int = 400) -> dict[str, Any]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    passages, para_idx = [], 0
    try:
        reader = PdfReader(io.BytesIO(data))
        for i, page in enumerate(reader.pages[:max_pages]):
            for para in _paragraphs(page.extract_text() or ""):
                para_idx += 1
                passages.append({"page": i + 1, "section": None, "paragraph": para_idx, "text": para, "kind": "text"})
        meta = {k.strip("/").lower(): str(v) for k, v in (reader.metadata or {}).items()}
    except (PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
        return {"passages": [], "metadata": {}, "pages": 0, "title": None, "extractor": "pypdf", "scanned_pages": 0,
                "warnings": [f"unreadable PDF: {exc.__class__.__name__}"]}
    return {"passages": passages, "metadata": meta, "pages": len(reader.pages), "title": meta.get("title"),
            "warnings": [], "extractor": "pypdf", "scanned_pages": 0}
