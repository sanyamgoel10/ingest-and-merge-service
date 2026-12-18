"""Structured JSON logs.

Only whitelisted keys from `extra=` are emitted, so member data can't leak into
logs by accident. HTTP requests are logged as route templates, never raw paths
or query strings.
"""
import json
import logging
import sys
from datetime import datetime, timezone

SAFE_KEYS = frozenset({
    "tenant", "kind", "batch_id", "records", "new", "duplicates", "quarantined",
    "request_id", "method", "route", "status", "duration_ms", "goldens", "error",
    "decision", "review_id",
})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key in SAFE_KEYS:
            if hasattr(record, key):
                out[key] = getattr(record, key)
        return json.dumps(out)


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if not any(isinstance(h.formatter, JsonFormatter) for h in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    root.setLevel(level)
    # uvicorn's access log prints raw paths + query strings; we log our own instead.
    logging.getLogger("uvicorn.access").disabled = True
