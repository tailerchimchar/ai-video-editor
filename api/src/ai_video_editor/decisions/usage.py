"""Opt-in usage reporting for the paid decision backends. Nothing is reported
unless a caller opened `capture_usage`."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_log = logging.getLogger(__name__)
Sink = Callable[[str, str, object], None]  # backend, model, usage
_sink: ContextVar[Sink | None] = ContextVar("decision_usage_sink", default=None)


@contextmanager
def capture_usage(sink: Sink) -> Iterator[None]:
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)


def report_usage(backend: str, model: str, usage) -> None:
    sink = _sink.get()
    if sink is None:
        return
    try:
        sink(backend, model, usage)
    except Exception as exc:  # bookkeeping must not lose a paid answer
        _log.warning("decisions: usage not recorded (%s)", exc)
