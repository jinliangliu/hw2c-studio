"""Project-level persistent memory keyed by hw2c-studio workspace id.

Entries are deliberately small, textual and human-reviewable.  They are
injected into Luigi's workspace context so decisions survive page reloads and
backend restarts; generated firmware remains in the workspace Git repository.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

_LOCK = threading.RLock()
_KINDS = ("fact", "decision", "constraint", "note")
_MAX_ENTRIES = 200
_MAX_CONTENT = 1200
_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def store_path() -> Path:
    override = os.environ.get("HW2C_PROJECT_MEMORY_STORE")
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[1] / ".run" / "project_memory.json"


def _load() -> Dict[str, List[Dict[str, Any]]]:
    path = store_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        str(key): [e for e in value if isinstance(e, dict)]
        for key, value in raw.items()
        if isinstance(value, list)
    }


def _save(data: Dict[str, List[Dict[str, Any]]]) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="project-memory-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def list_entries(workspace_id: str) -> List[Dict[str, Any]]:
    with _LOCK:
        return list(_load().get(str(workspace_id) or "", []))


def add_entry(workspace_id: str, content: str, kind: str = "fact", source: str = "user") -> Dict[str, Any]:
    text = str(content or "").strip()
    if not text:
        raise ValueError("content is required")
    if len(text) > _MAX_CONTENT:
        raise ValueError(f"content exceeds {_MAX_CONTENT} characters")
    k = str(kind or "fact")
    if k not in _KINDS:
        raise ValueError("kind must be fact, decision, constraint or note")
    entry = {
        "id": uuid.uuid4().hex,
        "workspace_id": str(workspace_id),
        "kind": k,
        "content": text,
        "source": str(source or "user")[:40],
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with _LOCK:
        data = _load()
        key = str(workspace_id)
        entries = data.get(key, [])
        # Avoid exact duplicates; update the timestamp instead.
        for existing in entries:
            if existing.get("content") == text and existing.get("kind") == k:
                existing["created_at"] = entry["created_at"]
                _save(data)
                return dict(existing)
        entries.append(entry)
        data[key] = entries[-_MAX_ENTRIES:]
        _save(data)
    return entry


def delete_entry(workspace_id: str, entry_id: str) -> bool:
    if not _ID_RE.match(entry_id or ""):
        return False
    with _LOCK:
        data = _load()
        key = str(workspace_id)
        entries = data.get(key, [])
        kept = [e for e in entries if e.get("id") != entry_id]
        if len(kept) == len(entries):
            return False
        data[key] = kept
        _save(data)
        return True
