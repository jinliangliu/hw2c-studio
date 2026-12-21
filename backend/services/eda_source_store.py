"""Persistent store for uploaded EDA sources used by Luigi's parse tool.

Files are kept outside the git-tracked tree (``backend/.run/eda_sources`` by
default) together with a small JSON index.  Only opaque UUID ids are exposed;
the browser never learns an absolute filesystem path.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_MAX_FILE_BYTES = 25 * 1024 * 1024


def _root() -> Path:
    override = os.environ.get("HW2C_EDA_SOURCES_DIR")
    return Path(override).resolve() if override else Path(__file__).resolve().parent.parent / ".run" / "eda_sources"


def _index_path() -> Path:
    return _root() / "sources.json"


def _safe_name(name: str) -> str:
    base = Path(name or "source").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:120] or "source"


def _load_index() -> List[Dict[str, Any]]:
    path = _index_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in data if isinstance(item, dict) and _ID_RE.match(str(item.get("id", "")))]


def _write_index(items: List[Dict[str, Any]]) -> None:
    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    target = _index_path()
    fd, tmp_name = tempfile.mkstemp(prefix="eda-sources-", suffix=".json", dir=str(root))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(items, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def save(netlist_name: str, netlist_bytes: bytes, bom_name: Optional[str] = None,
         bom_bytes: Optional[bytes] = None) -> Dict[str, Any]:
    if not netlist_bytes:
        raise ValueError("empty netlist")
    if len(netlist_bytes) > _MAX_FILE_BYTES or len(bom_bytes or b"") > _MAX_FILE_BYTES:
        raise ValueError("file exceeds 25 MB limit")

    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    source_id = uuid.uuid4().hex
    name = _safe_name(netlist_name)
    path = root / f"{source_id}_{name}"
    path.write_bytes(netlist_bytes)

    bom_path: Optional[Path] = None
    if bom_bytes:
        bom_path = root / f"{source_id}_bom_{_safe_name(bom_name or 'bom.csv')}"
        bom_path.write_bytes(bom_bytes)

    entry: Dict[str, Any] = {
        "id": source_id,
        "filename": name,
        "path": str(path),
        "size": len(netlist_bytes),
        "bom_path": str(bom_path) if bom_path else None,
        "bom_filename": _safe_name(bom_name) if bom_bytes else None,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    items = _load_index()
    items.append(entry)
    _write_index(items[-100:])
    return public_entry(entry)


def public_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": entry.get("id"),
        "filename": entry.get("filename"),
        "size": entry.get("size"),
        "bom_filename": entry.get("bom_filename"),
        "created_at": entry.get("created_at"),
    }


def list_sources() -> List[Dict[str, Any]]:
    return [public_entry(item) for item in reversed(_load_index())]


def get_entry(source_id: str) -> Optional[Dict[str, Any]]:
    if not _ID_RE.match(source_id or ""):
        return None
    return next((item for item in _load_index() if item.get("id") == source_id), None)


def read(source_id: str) -> Tuple[bytes, str, Optional[bytes]]:
    entry = get_entry(source_id)
    if entry is None:
        raise KeyError("EDA source not found")
    path = Path(str(entry.get("path") or ""))
    if not path.is_file() or path.parent.resolve() != _root().resolve():
        raise KeyError("EDA source file is missing")
    bom_path = entry.get("bom_path")
    bom_bytes = None
    if bom_path and Path(str(bom_path)).is_file():
        bom_bytes = Path(str(bom_path)).read_bytes()
    return path.read_bytes(), str(entry.get("filename") or "source"), bom_bytes


def delete(source_id: str) -> bool:
    entry = get_entry(source_id)
    if entry is None:
        return False
    for key in ("path", "bom_path"):
        value = entry.get(key)
        if value:
            try:
                Path(str(value)).unlink(missing_ok=True)
            except OSError:
                pass
    _write_index([item for item in _load_index() if item.get("id") != source_id])
    return True
