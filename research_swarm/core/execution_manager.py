"""Concurrent task execution with dependencies, retries, timeouts and pause/stop control."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from ..storage.repositories import now_iso
from ..utils.logging import get_logger
from .task_manager import DONE, FAILED, PENDING, RUNNING, Task, TaskManager

log = get_logger(__name__)


class RunInterrupted(Exception):
    def __init__(self, control: str):
        super().__init__(control)
        self.control = control


class ExecutionManager:
    def __init__(self, task_manager: TaskManager, *, max_concurrency: int, max_attempts: int = 2,
                 task_timeout: float = 900.0):
        self.tm = task_manager
        self.max_concurrency = max(1, max_concurrency)
        self.max_attempts = max_attempts
        self.task_timeout = task_timeout

    async def run_tasks(self, tasks: list[Task], agents: dict[str, Any], *,
                        check_control: Callable[[], str], on_done: Callable[[Task], None],
                        prepare: Callable[[Task], Awaitable[None]] | None = None,
                        timeout_for: Callable[[], float] | None = None) -> None:
        running: dict[asyncio.Task, Task] = {}
        interrupted: str | None = None
        while True:
            ctl = check_control()
            if ctl in ("pause", "stop") and interrupted is None:
                interrupted = ctl
            if interrupted is None:
                for t in self.tm.ready(tasks):
                    if len(running) >= self.max_concurrency:
                        break
                    agent = agents.get(t.agent_id)
                    if agent is None:
                        t.status, t.error = FAILED, "agent not enabled"
                        self.tm.save(t)
                        continue
                    if prepare:
                        await prepare(t)
                    t.status, t.attempts, t.started_at = RUNNING, t.attempts + 1, now_iso()
                    self.tm.save(t)
                    limit = min(self.task_timeout, timeout_for()) if timeout_for else self.task_timeout
                    running[asyncio.create_task(asyncio.wait_for(agent.run(t), timeout=max(30.0, limit)))] = t
            if not running:
                break
            done, _ = await asyncio.wait(running.keys(), return_when=asyncio.FIRST_COMPLETED)
            for fut in done:
                t = running.pop(fut)
                exc = fut.exception()
                t.finished_at = now_iso()
                if exc is None:
                    t.status, t.result, t.error = DONE, fut.result(), None
                elif isinstance(exc, asyncio.TimeoutError):
                    t.status, t.error = FAILED, "timed out"
                else:
                    t.error = f"{exc.__class__.__name__}: {str(exc)[:300]}"
                    t.status = PENDING if t.attempts < self.max_attempts else FAILED
                    log.warning("task %s attempt %d failed: %s", t.id, t.attempts, t.error)
                self.tm.save(t)
                on_done(t)
        if interrupted:
            raise RunInterrupted(interrupted)
