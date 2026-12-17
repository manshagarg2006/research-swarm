import io
import json

import pytest

from research_swarm.ingestion.document_parser import parse_document
from research_swarm.ingestion.fetcher import sniff_kind
from research_swarm.ingestion.pdf_extractor import extract_pdf, extract_pdf_pypdf
from tests.fixtures import mock_web


def texts(doc):
    return " ".join(p["text"] for p in doc["passages"])


def test_pdf_page_and_section_provenance():
    r = extract_pdf(mock_web.pdf_bytes())
    assert r["pages"] == 2 and r["scanned_pages"] == 0
    p2 = [p for p in r["passages"] if "reduced gross margins" in p["text"]]
    assert p2 and p2[0]["page"] == 2 and p2[0]["section"] == "Limitations"
    p1 = [p for p in r["passages"] if "inference per token declined by 80%" in p["text"]]
    assert p1 and p1[0]["page"] == 1
    # the wrapped line is merged back into one sentence
    assert any("400 enterprises" in p["text"] and "randomized controlled trial" in p["text"] for p in r["passages"])


def test_pdf_fallback_extractor_and_corrupt_pdf():
    r = extract_pdf_pypdf(mock_web.pdf_bytes())
    assert "Limitations" in texts(r)
    bad = extract_pdf(b"%PDF-1.4 garbage")
    assert bad["passages"] == [] and bad["warnings"]


def test_html_parsing_metadata_and_injection_flag():
    html = mock_web.DOCS["https://research.example.org/ai-business-models"][1].encode()
    d = parse_document(html, "html", "https://research.example.org/ai-business-models")
    assert d["metadata"]["doi"] == "10.5555/aibm.2024.001"
    assert d["metadata"]["published"].startswith("2024")
    assert d["injection_flags"], "instruction-like text is flagged, never executed"
    findings = [p for p in d["passages"] if "1,200 firms" in p["text"]]
    assert findings and findings[0]["section"] == "Findings"


def test_html_tables_become_passages():
    html = mock_web.DOCS["https://stats.example.gov/india-ai-report"][1].encode()
    d = parse_document(html, "html", "https://stats.example.gov/india-ai-report")
    table = [p for p in d["passages"] if (p.get("section") or "").startswith("Table")]
    assert table and "Financial services" in table[0]["text"] and "32%" in table[0]["text"]


def test_scripts_and_styles_are_dropped():
    d = parse_document(b"<html><body><script>alert('x')</script><style>p{}</style><p>Revenue for AI firms grew by 20 percent in 2024 across the sample.</p></body></html>", "html")
    assert "alert" not in texts(d) and "Revenue" in texts(d)


def test_docx():
    docx = pytest.importorskip("docx")
    doc = docx.Document()
    doc.add_heading("Results", level=1)
    doc.add_paragraph("Subscription AI products reached profitability within three years for most firms.")
    t = doc.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "Segment", "Share", "Retail", "12%"
    buf = io.BytesIO()
    doc.save(buf)
    d = parse_document(buf.getvalue(), "docx")
    assert any(p.get("section") == "Results" and "profitability" in p["text"] for p in d["passages"])
    assert "Retail" in texts(d)


def test_xlsx_and_csv():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Spend"
    ws.append(["Segment", "Share"])
    ws.append(["Healthcare", "14%"])
    buf = io.BytesIO()
    wb.save(buf)
    d = parse_document(buf.getvalue(), "xlsx")
    assert "Healthcare" in texts(d) and any("Spend" in (p.get("section") or "") for p in d["passages"])
    c = parse_document(b"segment,share\nHealthcare,14%\nFinance,32%\n", "csv")
    assert "Finance" in texts(c)


def test_pptx():
    pptx = pytest.importorskip("pptx")
    prs = pptx.Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Market sizing"
    s.placeholders[1].text = "The Indian AI services market grew 25% in 2024."
    buf = io.BytesIO()
    prs.save(buf)
    d = parse_document(buf.getvalue(), "pptx")
    assert "grew 25%" in texts(d) and d["passages"][0].get("page") == 1


def test_json_xml_text_markdown():
    j = parse_document(json.dumps({"report": {"finding": "AI adoption among Indian firms rose to 48% in 2024."}}).encode(), "json")
    assert "48%" in texts(j)
    x = parse_document(b"<doc><p>AI adoption among Indian firms rose to 48% in 2024.</p></doc>", "xml")
    assert "48%" in texts(x)
    m = parse_document(b"# Findings\n\nAI adoption among Indian firms rose to 48% in 2024.\n", "md")
    assert "48%" in texts(m)


def test_character_budget_is_enforced():
    big = ("AI revenue grew in 2024 across many firms in the sample. " * 20000).encode()
    d = parse_document(big, "txt", max_chars=10000)
    assert sum(len(p["text"]) for p in d["passages"]) <= 10500
    assert d["warnings"]


@pytest.mark.parametrize("data,declared,url,kind", [
    (b"%PDF-1.7 ...", None, "https://x/a", "pdf"),
    (b"%PDF-1.7 ...", "text/html", "https://x/a.html", "pdf"),
    (b"<!doctype html><html>", "text/html", "https://x/", "html"),
    (b"\x7fELF\x02\x01", "application/octet-stream", "https://x/bin", None),
    (b"MZ\x90\x00", None, "https://x/setup.exe", None),
])
def test_sniff_kind_uses_magic_bytes(data, declared, url, kind):
    assert sniff_kind(data, declared, url) == kind


def test_pdf_is_parsed_in_isolated_process_and_survives_worker_crash(monkeypatch):
    import subprocess as sp

    from research_swarm.ingestion import pdf_worker

    res = pdf_worker.extract_pdf_isolated(mock_web.pdf_bytes())
    assert res["extractor"].startswith("pymupdf") and any(p["page"] == 2 for p in res["passages"])

    class Crashed:
        returncode, stdout, stderr = -11, b"", b""

    monkeypatch.setattr(sp, "run", lambda *a, **k: Crashed())
    res = pdf_worker.extract_pdf_isolated(mock_web.pdf_bytes())
    assert res["extractor"] == "pypdf" and "signal 11" in res["warnings"][-1]
    assert "Limitations" in texts(res)
