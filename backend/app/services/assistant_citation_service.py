"""Persist evidence independently of mutable search index rows."""

from typing import Any


def citation_snapshot(chunk: dict[str, Any]) -> dict[str, Any]:
    page = chunk.get("page_number")
    # Legacy records can have missing page information. Never infer a PDF page.
    page = page if isinstance(page, int) and not isinstance(page, bool) and page > 0 else None
    return {
        "page_number": page,
        "source_file_id": chunk.get("source_file_id"),
        "source_file_hash": chunk.get("source_file_hash"),
        "quote": chunk.get("text"),
    }
