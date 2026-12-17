"""Engine path resolution: bundled hw2c snapshot vs upstream sibling."""

from __future__ import annotations

import shutil
from pathlib import Path

from paths import get_hw2c_root, resolve_hw2c_root


def _make_hw2c(path: Path) -> None:
    (path / "parser").mkdir(parents=True, exist_ok=True)
    (path / "generator").mkdir(parents=True, exist_ok=True)


def test_resolve_order_bundled_then_sibling_then_explicit(tmp_path: Path) -> None:
    web = tmp_path / "hw2c-studio"
    web.mkdir()
    bundled = web / "hw2c"
    sibling = tmp_path / "hw2c"
    _make_hw2c(bundled)
    _make_hw2c(sibling)

    # Bundled snapshot wins over the upstream sibling checkout.
    assert resolve_hw2c_root(web) == bundled.resolve()

    # Explicit override always wins.
    override = tmp_path / "engine"
    assert resolve_hw2c_root(web, str(override)) == override.resolve()

    # Broken/empty bundled dir → upstream sibling is used.
    shutil.rmtree(bundled / "generator")
    assert resolve_hw2c_root(web) == sibling.resolve()

    # Broken bundled leftover still exists → report it instead of a missing sibling.
    shutil.rmtree(sibling)
    assert resolve_hw2c_root(web) == bundled.resolve()

    # No bundled dir and no sibling → sibling path is reported for error messages.
    shutil.rmtree(bundled)
    assert resolve_hw2c_root(web) == sibling.resolve()


def test_repo_ships_self_contained_hw2c_snapshot(monkeypatch) -> None:
    monkeypatch.delenv("HW2C_ROOT", raising=False)
    root = get_hw2c_root()
    assert (root / "parser" / "pipeline.py").is_file()
    assert (root / "generator" / "generate.py").is_file()
    assert (root / "static" / "stm32g0" / "HAL").is_dir()
    assert (root / "models" / "SPI_Flash_Generic.yaml").is_file()
    assert (root / "examples").is_dir()
    assert (root / "docs" / "requirements.md").is_file()
    # Vendored snapshot is plain files: no nested .git directory.
    assert not (root / ".git").exists()
    assert root == (Path(__file__).resolve().parents[2] / "hw2c").resolve()
