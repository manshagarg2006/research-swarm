"""Table extraction for PDF (PyMuPDF), HTML, DOCX and spreadsheets.

Tables are converted into passages of kind ``table`` (rows as ``a | b | c``)
so that numeric claims found in tables keep table-level provenance.
"""

from __future__ import annotations

from io import StringIO
from typing import Any

from bs4 import BeautifulSoup


def rows_to_text(rows: list[list[Any]], max_rows: int = 60) -> str:
    out = []
    for row in rows[:max_rows]:
        cells = ["" if c is None else str(c).strip().replace("\n", " ") for c in row]
        if any(cells):
            out.append(" | ".join(cells))
    return "\n".join(out)


def html_tables(html: str, max_tables: int = 20) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for i, t in enumerate(soup.find_all("table")[:max_tables]):
        rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])] for tr in t.find_all("tr")]
        rows = [r for r in rows if any(r)]
        if len(rows) >= 2:
            cap = t.find("caption")
            out.append({"section": f"Table {i + 1}" + (f": {cap.get_text(' ', strip=True)[:80]}" if cap else ""),
                        "text": rows_to_text(rows), "kind": "table"})
    return out


def pdf_page_tables(page: Any, page_no: int, max_tables: int = 5) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        found = page.find_tables()
    except Exception:  # noqa: BLE001 - older PyMuPDF or malformed page
        return out
    for i, tb in enumerate(getattr(found, "tables", [])[:max_tables]):
        try:
            rows = tb.extract()
        except Exception:  # noqa: BLE001
            continue
        if rows and len(rows) >= 2:
            out.append({"page": page_no, "section": f"Table {i + 1} (page {page_no})", "text": rows_to_text(rows), "kind": "table"})
    return out


def csv_table(text: str, name: str = "CSV") -> list[dict[str, Any]]:
    import pandas as pd

    try:
        df = pd.read_csv(StringIO(text), nrows=500)
    except Exception:  # noqa: BLE001
        return []
    rows = [list(df.columns)] + df.astype(str).values.tolist()
    return [{"section": name, "text": rows_to_text(rows, 200), "kind": "table"}]
