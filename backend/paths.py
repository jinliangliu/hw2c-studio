"""Resolve the hw2c engine root.

Resolution order:
1. ``HW2C_ROOT`` environment variable (explicit override)
2. ``<hw2c-studio>/hw2c`` — the engine source vendored in this repository, so
   a plain clone of hw2c-studio is self-contained
3. sibling ``../hw2c`` — upstream checkout kept next to the studio repo
   (used for local hw2c development / as the sync source for the snapshot)
"""

from __future__ import annotations

import os
from pathlib import Path


def _is_hw2c_root(path: Path) -> bool:
    return (path / "parser").is_dir() and (path / "generator").is_dir()


def resolve_hw2c_root(web_root: Path, explicit: str | None = None) -> Path:
    """Pick the engine root for a studio checkout rooted at ``web_root``."""
    if explicit:
        return Path(explicit).resolve()

    bundled = web_root / "hw2c"
    if _is_hw2c_root(bundled):
        return bundled.resolve()

    sibling = web_root.parent / "hw2c"
    if _is_hw2c_root(sibling):
        return sibling.resolve()

    if bundled.exists():
        return bundled.resolve()
    return sibling


def get_hw2c_root() -> Path:
    """Return the resolved path to the hw2c engine."""
    backend_dir = Path(__file__).resolve().parent
    return resolve_hw2c_root(backend_dir.parent, os.environ.get("HW2C_ROOT"))
