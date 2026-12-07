"""Resolve archive files without exposing files outside managed storage."""

from pathlib import Path

from fastapi import HTTPException

from app.core.config import settings


def resolve_managed_pdf_path(
    file_path: str | Path,
    *,
    upload_dir: str | Path | None = None,
) -> Path:
    """Accept current absolute and legacy cwd-relative paths under uploads only.

    Resolve symlinks before checking containment. Missing files and forbidden
    locations deliberately have the same public error response.
    """
    try:
        root = Path(upload_dir if upload_dir is not None else settings.upload_dir).resolve(strict=True)
        candidate = Path(str(file_path).replace("\\", "/"))
        if ".." in candidate.parts:
            raise ValueError("Traversal is not allowed")
        if not candidate.is_absolute():
            # Existing records store uploads/<uuid>.pdf relative to the app cwd.
            cwd_candidate = candidate.resolve()
            candidate = cwd_candidate if cwd_candidate.is_relative_to(root) else root / candidate
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError("File is outside managed storage")
        return resolved
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=404, detail="File not found on server") from exc
