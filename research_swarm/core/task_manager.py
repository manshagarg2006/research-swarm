"""Tasks, their states and intra-wave dependencies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PENDING, RUNNING, DONE, FAILED, SKIPPED = "pending", "running", "done", "failed", "skipped"


@dataclass
class Task:
    run_id: str
    wave: str
    agent_id: str
    round: int = 0
    payload: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)  # agent ids within the same wave/round
    status: str = PENDING
    attempts: int = 0
    error: str | None = None
    result: Any = None
    started_at: str | None = None
    finished_at: str | None = None

    @property
    def id(self) -> str:
        return f"{self.run_id}:{self.wave}:{self.round}:{self.agent_id}"

    def to_record(self) -> dict[str, Any]:
        return {"id": self.id, "run_id": self.run_id, "wave": self.wave, "round": self.round, "agent_id": self.agent_id,
                "status": self.status, "attempts": self.attempts, "error": self.error,
                "payload": {**self.payload, "depends_on": self.depends_on}, "result": self.result,
                "started_at": self.started_at, "finished_at": self.finished_at}


class TaskManager:
    def __init__(self, repo: Any):
        self.repo = repo

    def restore(self, tasks: list[Task]) -> list[Task]:
        """Merge stored status into freshly planned tasks (resume)."""
        stored = {t["id"]: t for t in self.repo.tasks(tasks[0].run_id)} if tasks else {}
        for t in tasks:
            s = stored.get(t.id)
            if not s:
                continue
            t.attempts = s.get("attempts") or 0
            if s["status"] in (DONE, SKIPPED):
                t.status = s["status"]
                t.result = s.get("result")
                t.finished_at = s.get("finished_at")
            # running/failed tasks from an interrupted session are re-run (writes are idempotent)
        return tasks

    def save(self, task: Task) -> None:
        self.repo.upsert_task(task.to_record())

    @staticmethod
    def ready(tasks: list[Task]) -> list[Task]:
        done_agents = {t.agent_id for t in tasks if t.status in (DONE, FAILED, SKIPPED)}
        return [t for t in tasks if t.status == PENDING and all(d in done_agents for d in t.depends_on
                                                                if any(x.agent_id == d for x in tasks))]

    def reset_failed(self, run_id: str) -> int:
        rows = [t for t in self.repo.tasks(run_id) if t["status"] in (FAILED, RUNNING)]
        for r in rows:
            r["status"] = PENDING
            r["error"] = None
            self.repo.upsert_task(r)
        return len(rows)
