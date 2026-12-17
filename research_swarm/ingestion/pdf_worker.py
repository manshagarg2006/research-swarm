"""Parse one PDF in a separate process.

PDFs come from the open web and are untrusted. MuPDF is native code and is not
thread-safe, so a malformed file or concurrent use can crash the interpreter
(observed: SIGSEGV in fz_table_hunt during a live run). Running each parse in a
short-lived child process with a CPU-time limit and a wall-clock timeout turns
such a crash into a per-document failure instead of a crashed run.

Protocol: PDF bytes on stdin; JSON result on stdout.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

PACKAGE_PARENT = str(Path(__file__).resolve().parents[2])


def extract_pdf_isolated(data: bytes, *, ocr: bool = True, max_pages: int = 400, timeout: float = 120.0) -> dict[str, Any]:
    from .pdf_extractor import extract_pdf_pypdf

    env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN", "_SECRET"))}
    env["PYTHONPATH"] = PACKAGE_PARENT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "research_swarm.ingestion.pdf_worker", "1" if ocr else "0", str(max_pages), str(int(timeout))]
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        res = extract_pdf_pypdf(data, max_pages)
        res["warnings"].append(f"PyMuPDF parse exceeded {timeout:.0f}s and was stopped; text extracted with pypdf")
        return res
    if proc.returncode == 0:
        try:
            return json.loads(proc.stdout)
        except ValueError:
            pass
    reason = f"signal {-proc.returncode}" if proc.returncode < 0 else f"exit code {proc.returncode}"
    res = extract_pdf_pypdf(data, max_pages)
    res["warnings"].append(f"PyMuPDF worker failed ({reason}); text extracted with pypdf")
    return res


def _main() -> int:
    ocr, max_pages, cpu = sys.argv[1] == "1", int(sys.argv[2]), int(sys.argv[3])
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 5))
    except (ImportError, ValueError, OSError):
        pass
    from .pdf_extractor import extract_pdf

    data = sys.stdin.buffer.read()
    sys.stdout.write(json.dumps(extract_pdf(data, ocr=ocr, max_pages=max_pages), default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
