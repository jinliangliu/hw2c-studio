#!/usr/bin/env python3
"""Snapshot the hw2c engine source into this repository (``hw2c/``).

hw2c-studio vendors hw2c as plain files (no git submodule, no separate
management) so ``git clone hw2c-studio`` is self-contained and the backend /
`HW2C_ROOT` resolution finds ``<studio>/hw2c`` immediately.  After pulling
upstream hw2c changes, refresh the snapshot with:

    python scripts/sync_hw2c.py              # source defaults to ../hw2c
    python scripts/sync_hw2c.py --src D:/hw2c

Only runtime source/assets are copied (parser, generator, models, templates,
static, tools, tests, examples, docs without generated diagrams, metadata
files).  Build outputs, ``output/``, caches, local session folders and VCS
metadata of the upstream repo are never copied, and docs are scrubbed of
developer machine paths / device serials (see ``sanitize_docs``).
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "hw2c"

INCLUDE = (
    "parser",
    "generator",
    "models",
    "templates",
    "static",
    "tools",
    "tests",
    "examples",
    "docs",
    "pyproject.toml",
    "requirements.txt",
    "LICENSE",
    "README.md",
)

IGNORE_NAMES = {
    ".git", ".github", ".vscode", ".idea", ".codegraph", ".workbuddy",
    "__pycache__", ".pytest_cache", "*.egg-info",
    ".DS_Store", "Thumbs.db",
}
IGNORE_SUFFIXES = (".pyc", ".pyo")
# Generated diagram artifacts (already gitignored upstream); keep docs text.
SKIP_DIRS_IN_DOCS = {"diagrams"}


def _ignore_func(is_docs: bool):
    def _ignore(_dir_path: str, names: list[str]) -> set[str]:
        skipped: set[str] = set()
        for name in names:
            if name in IGNORE_NAMES or name.endswith(IGNORE_SUFFIXES):
                skipped.add(name)
            elif is_docs and name in SKIP_DIRS_IN_DOCS:
                skipped.add(name)
        return skipped
    return _ignore


def _looks_like_hw2c(path: Path) -> bool:
    return (path / "parser").is_dir() and (path / "generator").is_dir()


# Upstream review logs can mention a developer's machine path or a USB-serial
# device serial.  Scrub those from documentation text on every refresh so the
# vendored snapshot stays safe to publish; engine code is never modified.
_SANITIZE_PATTERNS = (
    (re.compile(r"C:/Users/[A-Za-z0-9._-]+/"), "~/"),
    (re.compile(r"SER=[A-Za-z0-9]{6,}"), "SER=<redacted>"),
    # USB device instance id: ...VID_xxxx+PID_xxxx+<device serial>
    (re.compile(r"(VID_[0-9A-Fa-f]{4}\+PID_[0-9A-Fa-f]{4}\+)[A-Za-z0-9]+"), r"\1<redacted>"),
)


def sanitize_docs() -> int:
    """Return the number of documentation files changed by the scrub."""
    docs_root = TARGET / "docs"
    if not docs_root.is_dir():
        return 0
    changed = 0
    for path in docs_root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in (".md", ".txt", ".rst"):
            continue
        original = path.read_text(encoding="utf-8")
        text = original
        for pattern, repl in _SANITIZE_PATTERNS:
            text = pattern.sub(repl, text)
        if text != original:
            path.write_text(text, encoding="utf-8", newline="")
            changed += 1
    return changed


def sync(src: Path) -> tuple[int, int]:
    src = src.resolve()
    if src == TARGET.resolve():
        sys.exit("error: source and target are the same directory")
    if not _looks_like_hw2c(src):
        sys.exit(f"error: {src} does not look like the hw2c repo (missing parser/ or generator/)")
    if TARGET.is_symlink():
        sys.exit(f"error: {TARGET} is a symlink; remove it before syncing")

    staging = ROOT / ".hw2c_sync_tmp"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    try:
        copied: list[str] = []
        for name in INCLUDE:
            source = src / name
            if not source.exists():
                continue
            dest = staging / name
            if source.is_dir():
                shutil.copytree(source, dest, ignore=_ignore_func(name == "docs"))
            else:
                shutil.copy2(source, dest)
            copied.append(name)

        # Extra safety: never ship nested VCS metadata or caches.
        for bad in list(staging.rglob(".git")) + list(staging.rglob("__pycache__")):
            if bad.is_dir():
                shutil.rmtree(bad, ignore_errors=True)

        TARGET.mkdir(parents=True, exist_ok=True)
        for child in list(TARGET.iterdir()):
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink(missing_ok=True)
        for item in staging.iterdir():
            shutil.move(str(item), str(TARGET / item.name))
        _ = copied
        _ = sanitize_docs()
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    files = [p for p in TARGET.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in files)
    return len(files), total_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description="Vendor the hw2c engine source into hw2c-studio/hw2c")
    parser.add_argument(
        "--src",
        default=str(ROOT.parent / "hw2c"),
        help="Path to an upstream hw2c checkout (default: ../hw2c)",
    )
    args = parser.parse_args()
    src = Path(args.src)
    if not src.exists():
        print(f"error: hw2c source not found: {src}", file=sys.stderr)
        return 1
    count, size = sync(src)
    print(f"Synced {src.resolve()} -> {TARGET}")
    print(f"  files: {count}, size: {size / (1024 * 1024):.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
