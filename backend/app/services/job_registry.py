from __future__ import annotations

import threading
from typing import Any


class JobRegistry:
    """Tracks active subprocess jobs by ID so they can be cleanly cancelled."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Any] = {}

    def register(self, job_id: str, proc: Any) -> None:
        with self._lock:
            self._jobs[job_id] = proc

    def unregister(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            proc = self._jobs.pop(job_id, None)
        if proc is None:
            return False
        try:
            proc.terminate()
        except ProcessLookupError:
            pass
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return True
