"""Local plugin directory store for the marketplace.

Directories are held in process memory (seeded from ``HW2C_PLUGIN_DIRS``,
semicolon-separated on Windows / colon-separated elsewhere) and optionally
persisted to a gitignored JSON file under the backend directory when the user
explicitly saves them. No API keys are involved, so disk persistence is safe
here (unlike the LLM config store).

Each directory is scanned for plugin subdirectories containing at least one
six-layer YAML file; contents are never executed, only read as YAML text.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

_LOCK = threading.Lock()
_STORE_FILE = Path(__file__).resolve().parent.parent / "plugin_dirs.json"
_MAX_DIRS = 10


def _seed_from_env() -> list[str]:
    """Parse HW2C_PLUGIN_DIRS into a directory list."""
    raw = os.environ.get("HW2C_PLUGIN_DIRS", "")
    if not raw:
        return []
    sep = ";" if os.name == "nt" else ":"
    return [p.strip() for p in raw.split(sep) if p.strip()]


def _load_from_disk() -> list[str]:
    """Load saved directories; ignore corrupt/unreadable files."""
    if not _STORE_FILE.is_file():
        return []
    try:
        data = json.loads(_STORE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(p) for p in data if isinstance(p, str) and p.strip()][: _MAX_DIRS]
    except (json.JSONDecodeError, OSError):
        pass
    return []


_dirs: list[str] = _load_from_disk() or _seed_from_env()


def _persist() -> None:
    """Write the current list to the store file (best effort)."""
    try:
        _STORE_FILE.write_text(
            json.dumps(_dirs, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass  # persistence failure is non-fatal; in-memory list still works


def list_dirs() -> list[dict]:
    """Return configured directories with existence status."""
    with _LOCK:
        snapshot = list(_dirs)
    return [
        {"path": p, "exists": Path(p).is_dir()}
        for p in snapshot
    ]


def get_dirs() -> list[str]:
    """Plain path list for the marketplace service."""
    with _LOCK:
        return list(_dirs)


def add_dir(path: str) -> dict:
    """Add a directory. Must be an existing absolute path."""
    p = str(path).strip()
    if not p:
        return {"ok": False, "error": "empty path"}
    candidate = Path(p)
    if not candidate.is_absolute():
        return {"ok": False, "error": "path must be absolute"}
    if not candidate.is_dir():
        return {"ok": False, "error": "directory does not exist"}
    resolved = str(candidate.resolve())
    with _LOCK:
        if resolved in _dirs:
            return {"ok": True, "dirs": list(_dirs), "duplicate": True}
        if len(_dirs) >= _MAX_DIRS:
            return {"ok": False, "error": f"max {_MAX_DIRS} directories"}
        _dirs.append(resolved)
        _persist()
        return {"ok": True, "dirs": list(_dirs)}


def remove_dir(path: str) -> dict:
    """Remove a directory from the list."""
    resolved = str(Path(path).resolve()) if Path(path).is_absolute() else path
    with _LOCK:
        before = len(_dirs)
        _dirs[:] = [d for d in _dirs if d != resolved and d != path]
        if len(_dirs) == before:
            return {"ok": False, "error": "not found", "dirs": list(_dirs)}
        _persist()
        return {"ok": True, "dirs": list(_dirs)}


def clear_dirs() -> dict:
    """Remove all directories (env-seeded values are NOT restored)."""
    with _LOCK:
        _dirs.clear()
        _persist()
        return {"ok": True, "dirs": []}