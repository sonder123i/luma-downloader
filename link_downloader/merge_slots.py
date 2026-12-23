"""Separate network download slots from local merge slots.

A large local merge must not keep a network slot occupied while other tasks
could already be downloading, and returning to the network (for subtitles or
a retry) must not hold a merge slot while waiting for a download slot.  Both
rules together remove the classic hold-and-wait cycle; FIFO queues keep
queued tasks from starving.
"""

from __future__ import annotations

import threading
import time
from collections import deque

__all__ = ["MergeSlotCoordinator"]


class MergeSlotCoordinator:
    """Coordinate bounded download and merge slots for concurrent tasks."""

    def __init__(self, max_concurrent=2, *, max_downloads=None, max_merges=None):
        if int(max_concurrent) < 1:
            raise ValueError("max_concurrent must be at least 1")
        self.max_concurrent = int(max_concurrent)
        self.max_downloads = int(max_concurrent if max_downloads is None else max_downloads)
        self.max_merges = int(max_concurrent if max_merges is None else max_merges)
        if self.max_downloads < 1 or self.max_merges < 1:
            raise ValueError("slot limits must be at least 1")
        self._cond = threading.Condition()
        self._downloads = set()
        self._merges = set()
        self._waiting_downloads = deque()
        self._waiting_merges = deque()

    @staticmethod
    def _discard(queue, task_id):
        try:
            queue.remove(task_id)
        except ValueError:
            pass

    def _wait_locked(self, deadline, queue=None, task_id=None):
        if deadline is None:
            self._cond.wait()
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if queue is not None:
                self._discard(queue, task_id)
                self._cond.notify_all()
            raise TimeoutError("timed out waiting for a slot")
        self._cond.wait(remaining)

    def acquire_download(self, task_id, timeout=None):
        """Take a network download slot, queued FIFO when all are busy."""
        with self._cond:
            if task_id in self._downloads:
                return True
            if task_id not in self._waiting_downloads:
                self._waiting_downloads.append(task_id)
            deadline = None if timeout is None else time.monotonic() + timeout
            while True:
                if (self._waiting_downloads and self._waiting_downloads[0] == task_id
                        and len(self._downloads) < self.max_downloads):
                    self._waiting_downloads.popleft()
                    self._downloads.add(task_id)
                    return True
                if task_id in self._downloads:
                    self._discard(self._waiting_downloads, task_id)
                    return True
                self._wait_locked(deadline, self._waiting_downloads, task_id)

    def release_download(self, task_id):
        """Release a download slot if the task holds one."""
        with self._cond:
            if task_id in self._downloads:
                self._downloads.discard(task_id)
                self._cond.notify_all()
                return True
            return False

    def begin_local_merge(self, task_id, timeout=None):
        """Release the network slot first, then wait for a merge slot."""
        with self._cond:
            released = False
            if task_id in self._downloads:
                self._downloads.discard(task_id)
                released = True
            if task_id in self._waiting_downloads:
                self._discard(self._waiting_downloads, task_id)
                released = True
            if released:
                self._cond.notify_all()
            if task_id in self._merges:
                return True
            if task_id not in self._waiting_merges:
                self._waiting_merges.append(task_id)
            deadline = None if timeout is None else time.monotonic() + timeout
            while True:
                if (self._waiting_merges and self._waiting_merges[0] == task_id
                        and len(self._merges) < self.max_merges):
                    self._waiting_merges.popleft()
                    self._merges.add(task_id)
                    return True
                if task_id in self._merges:
                    self._discard(self._waiting_merges, task_id)
                    return True
                self._wait_locked(deadline, self._waiting_merges, task_id)

    def return_to_network(self, task_id, timeout=None):
        """Drop the merge slot, then queue FIFO for a download slot."""
        with self._cond:
            released = False
            if task_id in self._merges:
                self._merges.discard(task_id)
                released = True
            if task_id in self._waiting_merges:
                self._discard(self._waiting_merges, task_id)
                released = True
            if released:
                self._cond.notify_all()
        return self.acquire_download(task_id, timeout=timeout)

    def finish(self, task_id):
        """Remove all state for a task; safe to call any number of times."""
        with self._cond:
            changed = False
            for held in (self._downloads, self._merges):
                if task_id in held:
                    held.discard(task_id)
                    changed = True
            for waiting in (self._waiting_downloads, self._waiting_merges):
                if task_id in waiting:
                    self._discard(waiting, task_id)
                    changed = True
            if changed:
                self._cond.notify_all()
            return changed

    def counts(self):
        with self._cond:
            return {
                "downloads": len(self._downloads),
                "merges": len(self._merges),
                "waiting_downloads": len(self._waiting_downloads),
                "waiting_merges": len(self._waiting_merges),
            }

    @property
    def active_downloads(self):
        with self._cond:
            return frozenset(self._downloads)

    @property
    def active_merges(self):
        with self._cond:
            return frozenset(self._merges)

    @property
    def waiting_downloads(self):
        with self._cond:
            return tuple(self._waiting_downloads)

    @property
    def waiting_merges(self):
        with self._cond:
            return tuple(self._waiting_merges)
