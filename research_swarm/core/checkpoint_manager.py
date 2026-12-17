"""Atomic JSON checkpoints (runs/<run_id>/state.json).

Writes go to a temporary file in the same directory, are fsynced, then
atomically renamed over the previous checkpoint, so a crash can never leave a
half-written state file. The database (WAL, transactions) is the source of
truth for research data; state.json records orchestration position.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any



def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".state.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2, default=str)
            fh.flush()
            os.fsync(fh.fileno())

        os.replace(tmp, path)

        # Directory fsync is supported on Unix-like systems,
        # but not on Windows.
        if os.name != "nt":
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)

    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class CheckpointManager:
    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        self.path = run_dir / "state.json"
        self.history = run_dir / "checkpoints.log"

    def load(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        try:
            return json.loads(self.path.read_text("utf-8"))
        except ValueError:
            return None

    def save(self, state: dict[str, Any], note: str = "") -> None:
        # Advance the caller's dict too, so the sequence keeps increasing across saves of the same state.
        state["saved_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        state["checkpoint_seq"] = int(state.get("checkpoint_seq", 0)) + 1
        atomic_write_json(self.path, dict(state))
        with self.history.open("a", encoding="utf-8") as fh:
            fh.write(f"{state['saved_at']}\t{state['checkpoint_seq']}\t{note}\n")
