"""Structured JSON logging.

One log line per event, machine parseable, safe for shipping to a SIEM.
Amounts and account numbers are allowed in logs (this is an internal audit
tool operating on data the analyst already has access to); user names from
source systems are logged, but nothing is ever written that is not already
in the input file.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from typing import Any


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "ctx", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def get_logger(name: str, level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(level.upper())
        logger.propagate = False
    return logger


def ctx(**kwargs: Any) -> dict[str, dict[str, Any]]:
    """Helper so call sites read: logger.info("msg", extra=ctx(rows=n))."""
    return {"ctx": kwargs}
