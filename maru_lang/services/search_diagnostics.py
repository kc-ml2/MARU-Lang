"""Opt-in, bounded search diagnostics. Never log credentials or document contents."""
from __future__ import annotations

import functools
import inspect
import json
import logging
import os
import time
import uuid
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path

_request_id: ContextVar[str | None] = ContextVar("search_request_id", default=None)
_logger = logging.getLogger("maru.search_diagnostics")
_logger.propagate = False
_logger.addHandler(logging.NullHandler())


class PrivateRotatingFileHandler(RotatingFileHandler):
    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, "a", encoding="utf-8")


def configure() -> None:
    filename = os.environ.get("MARU_SEARCH_LOG_PATH")
    if not filename:
        return
    path = Path(filename).absolute()
    if any(isinstance(h, RotatingFileHandler) and h.baseFilename == str(path)
           for h in _logger.handlers):
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.fchmod(fd, 0o600)
    os.close(fd)
    handler = PrivateRotatingFileHandler(path, maxBytes=2 * 1024 * 1024, backupCount=3,
                                  encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)
    event("diagnostics_started", pid=os.getpid())


def event(kind: str, **fields) -> None:
    _logger.info(json.dumps({"event": kind, "time": time.time(),
                             "request_id": _request_id.get(), **fields},
                            ensure_ascii=False))


def trace_search(function):
    signature = inspect.signature(function)

    @functools.wraps(function)
    async def wrapped(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        token = _request_id.set(uuid.uuid4().hex)
        start = time.monotonic()
        try:
            event("search_started", tool=function.__name__, arguments=dict(bound.arguments))
            result = await function(*args, **kwargs)
            event("search_completed", tool=function.__name__,
                  result_count=len(result["results"]), truncated=result["truncated"],
                  duration_ms=round((time.monotonic() - start) * 1000, 2))
            return result
        except Exception as exc:
            # Exception messages may contain file contents or other sensitive values.
            event("search_failed", tool=function.__name__, error_type=type(exc).__name__)
            raise
        finally:
            _request_id.reset(token)

    return wrapped
