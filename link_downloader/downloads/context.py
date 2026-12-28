"""Execution context and cancellation/pause tokens for one task attempt."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from .ratelimit import DualPacer


class OpToken:
    def __init__(self) -> None:
        self.cancelled = threading.Event()
        self.paused = threading.Event()

    def cancel(self) -> None:
        self.cancelled.set()

    def pause(self) -> None:
        self.paused.set()

    def resume(self) -> None:
        self.paused.clear()


@dataclass
class TaskContext:
    task_id: str
    attempt: int
    binding: dict
    pacer: DualPacer
    op: OpToken
    emit_progress: object
    auto_retries: int = 3
    total_ref: list | None = None
    resume_after_pause: bool = False

    def is_cancelled(self) -> bool:
        return self.op.cancelled.is_set()

    def is_paused(self) -> bool:
        return self.op.paused.is_set() and not self.op.cancelled.is_set()

    def update_total(self, size: int) -> None:
        if self.total_ref is not None and (self.total_ref[0] is None):
            self.total_ref[0] = int(size)
