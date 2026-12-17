"""OCR fallback using the Tesseract binary, if installed (brew install tesseract).

Runs tesseract as a subprocess on page images rendered by PyMuPDF. If the
binary is absent the caller records ``ocr_unavailable`` instead of guessing.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def ocr_png(png_bytes: bytes, lang: str = "eng", timeout: int = 60) -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise RuntimeError("tesseract binary not installed")
    with tempfile.TemporaryDirectory(prefix="rs_ocr_") as tmp:
        img = Path(tmp) / "page.png"
        img.write_bytes(png_bytes)
        proc = subprocess.run([exe, str(img), "stdout", "-l", lang], capture_output=True, timeout=timeout, check=False)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:200])
        return proc.stdout.decode("utf-8", "replace")
