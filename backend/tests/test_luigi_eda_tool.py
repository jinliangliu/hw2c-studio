"""Luigi EDA parse tool: stored source lookup + read-only layer result."""

from __future__ import annotations


def test_parse_eda_tool_uses_stored_source(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HW2C_EDA_SOURCES_DIR", str(tmp_path / "eda"))
    from services import eda_source_store, luigi_agent, parse_service

    entry = eda_source_store.save("demo.enet", b"NETLIST")
    called = {}

    def fake_parse(data: bytes, filename: str, bom_bytes: bytes | None = None) -> dict:
        called["data"] = data
        called["filename"] = filename
        return {
            "hardware_yaml": "mcu: {part: STM32G0B1RET6}\n",
            "task_yaml": "app_tasks: []\n",
            "components_yaml": "components: []\n",
            "bind_yaml": "interrupt: []\n",
            "params_yaml": "params: []\n",
            "pubsub_yaml": "topics: []\n",
            "issues": [{"severity": "WARNING", "code": "W_PARSE", "message": "minor"}],
        }

    monkeypatch.setattr(parse_service, "parse_eda_bytes", fake_parse)
    result = luigi_agent.parse_eda_tool({"source_id": entry["id"]})

    assert result["ok"] is True
    assert result["source_id"] == entry["id"]
    assert result["filename"] == "demo.enet"
    assert set(result["layers"]) == {"hardware", "task", "components", "bind", "params", "pubsub"}
    assert called["data"] == b"NETLIST"


def test_parse_eda_tool_reports_missing_source(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HW2C_EDA_SOURCES_DIR", str(tmp_path / "eda"))
    from services import luigi_agent

    result = luigi_agent.parse_eda_tool({})
    assert result["ok"] is False
    assert "no uploaded EDA source" in result["error"]
