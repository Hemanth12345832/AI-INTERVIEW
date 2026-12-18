import os
import secrets
from pathlib import Path


def generate_safe_filename(extension: str = ".pdf") -> str:
    """Generate an unpredictable server-side filename."""
    clean_ext = extension if extension.startswith(".") else f".{extension}"
    return f"{secrets.token_hex(16)}{clean_ext}"


def safe_join_upload(upload_dir: Path, filename: str) -> Path:
    """Safely join upload_dir and filename, preventing path traversal."""
    base = upload_dir.resolve()
    target = (base / Path(filename).name).resolve()
    if base not in target.parents and target != base:
        raise ValueError("Invalid upload path detected.")
    return target


def remove_file_safely(file_path: Path | str | None) -> bool:
    """Delete a file from disk if it exists, returning True if removed."""
    if not file_path:
        return False
    try:
        path = Path(file_path)
        if path.exists() and path.is_file():
            os.remove(path)
            return True
    except OSError:
        return False
    return False
