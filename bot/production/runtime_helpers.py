"""Shared helpers for production bot runtime behavior."""

from __future__ import annotations

import builtins
import sys
from typing import Any, Mapping


def safe_print(
    *args: object,
    sep: str = " ",
    end: str = "\n",
    file: Any = None,
    flush: bool = False,
) -> None:
    """Print with replacement fallback for non-UTF-8 consoles."""
    target = sys.stdout if file is None else file
    text = sep.join(str(arg) for arg in args)

    encoding = getattr(target, "encoding", None)
    if encoding:
        text = text.encode(encoding, errors="replace").decode(encoding)
        end = end.encode(encoding, errors="replace").decode(encoding)

    builtins.print(text, end=end, file=target, flush=flush)


def resolve_tracker_from_record(record: Any, client: Any, trackers: Mapping[str, Any]) -> Any:
    """Resolve the tracker for a Databento record using subscribed symbology."""
    if not trackers:
        return None

    if len(trackers) == 1:
        return next(iter(trackers.values()))

    symbol = _resolve_record_symbol(record, client)
    if symbol is None:
        return None

    for tracker in trackers.values():
        tracker_symbol = getattr(getattr(tracker, "cfg", None), "databento_symbol", None)
        if tracker_symbol and str(tracker_symbol) == symbol:
            return tracker

    return None


def _resolve_record_symbol(record: Any, client: Any) -> str | None:
    for attr in ("symbol", "raw_symbol"):
        value = getattr(record, attr, None)
        if value:
            return str(value)

    instrument_id = getattr(record, "instrument_id", None)
    if instrument_id is None or client is None:
        return None

    symbology_map = getattr(client, "symbology_map", {}) or {}
    value = symbology_map.get(instrument_id)
    if value is None:
        return None
    return str(value)
