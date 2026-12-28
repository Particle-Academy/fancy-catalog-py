"""What a stored row holds, as text to compare, to spot an edit made mid-sync."""

from __future__ import annotations

from dataclasses import fields

from .types import Price, Product

__all__ = ["row_contents"]

# Written by a sync itself, or a timestamp the app need not maintain.
_IGNORED = frozenset({"external_id", "last_synced_at", "updated_at"})


def row_contents(row: Product | Price, kind: type[Product] | type[Price]) -> str:
    """The fields of ``kind`` on ``row``, without those a sync writes.

    Reads the fields by name, so a store may return its own row class. Two reads
    that differ mean the row was edited in between, which a timestamp shows only
    if the app maintains one.
    """
    return repr(
        [(f.name, getattr(row, f.name, None)) for f in fields(kind) if f.name not in _IGNORED]
    )
