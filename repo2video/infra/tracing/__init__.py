"""Append-only JSONL session trace reader and writer (migrated from DM-Code-Agent)."""

from __future__ import annotations

from .session import find_entry, load_session_entries, new_entry_id, normalize_entries
from .writer import TRACE_SCHEMA_VERSION, TraceWriter

__all__ = [
    "TRACE_SCHEMA_VERSION",
    "TraceWriter",
    "find_entry",
    "load_session_entries",
    "new_entry_id",
    "normalize_entries",
]
