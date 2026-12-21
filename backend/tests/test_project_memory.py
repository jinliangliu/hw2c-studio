"""Project-level memory persistence keyed by workspace id."""

from __future__ import annotations


def test_project_memory_crud(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HW2C_PROJECT_MEMORY_STORE", str(tmp_path / "memory.json"))
    from services import project_memory_service as memory

    assert memory.list_entries("ws1") == []
    entry = memory.add_entry("ws1", "SPI Flash 实际容量 1MB", "constraint", "user")
    assert entry["kind"] == "constraint"
    assert memory.list_entries("ws1")[0]["content"] == "SPI Flash 实际容量 1MB"

    # Exact duplicates are not stored twice.
    memory.add_entry("ws1", "SPI Flash 实际容量 1MB", "constraint", "luigi")
    assert len(memory.list_entries("ws1")) == 1

    assert memory.delete_entry("ws1", entry["id"]) is True
    assert memory.list_entries("ws1") == []


def test_project_memory_isolated_per_workspace(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HW2C_PROJECT_MEMORY_STORE", str(tmp_path / "memory.json"))
    from services import project_memory_service as memory

    memory.add_entry("ws1", "fact a")
    memory.add_entry("ws2", "fact b")
    assert [e["content"] for e in memory.list_entries("ws1")] == ["fact a"]
    assert [e["content"] for e in memory.list_entries("ws2")] == ["fact b"]
