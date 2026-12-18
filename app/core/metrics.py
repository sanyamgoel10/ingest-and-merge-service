import threading


class RequestMetrics:
    """In-process request counters exposed on /metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts = {"requests_total": 0, "requests_4xx": 0, "requests_5xx": 0}

    def record(self, status: int) -> None:
        with self._lock:
            self._counts["requests_total"] += 1
            if 400 <= status < 500:
                self._counts["requests_4xx"] += 1
            elif status >= 500:
                self._counts["requests_5xx"] += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)
