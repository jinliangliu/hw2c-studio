"""Luigi debug proposals and read-only status tool."""

from __future__ import annotations

import asyncio

from services.llm_service import TOOL_DEFINITIONS
from services.luigi_agent import debug_status_tool, proposal_from_tool


def test_debug_tool_definitions_registered() -> None:
    names = {t["function"]["name"] for t in TOOL_DEFINITIONS}
    assert {"start_debug_session", "debug_breakpoint", "debug_control", "get_debug_status"} <= names


def test_debug_proposals_are_confirmation_cards() -> None:
    start = proposal_from_tool("start_debug_session", {"target": "stm32g0b1ret6"})
    assert start is not None
    assert start["action"] == "debug_start"
    assert start["params"]["target"] == "stm32g0b1ret6"

    bp = proposal_from_tool("debug_breakpoint", {"operation": "add", "address": "main"})
    assert bp is not None and bp["action"] == "debug_breakpoint"
    assert bp["params"]["address"] == "main"

    control = proposal_from_tool("debug_control", {"action": "interrupt"})
    assert control is not None and control["params"]["action"] == "interrupt"

    assert proposal_from_tool("debug_control", {"action": "reboot"}) is None
    assert proposal_from_tool("start_debug_session", {"target": "../bad"}) is None


def test_debug_status_tool_reads_session_from_workspace(monkeypatch) -> None:
    async def fake_status(session_id: str) -> dict:
        return {"session_id": session_id, "cpu_state": "halted", "program_counter": "0x08001234", "breakpoints": []}

    monkeypatch.setattr("services.luigi_agent.debug_routes.get_debug_status", fake_status)
    res = asyncio.run(debug_status_tool({}, {"debug": {"session_id": "s1"}}))
    assert res["ok"] is True
    assert res["session_id"] == "s1"
    assert res["program_counter"] == "0x08001234"


def test_debug_status_tool_reports_missing_session() -> None:
    res = asyncio.run(debug_status_tool({}, {}))
    assert res["ok"] is False
    assert "no active debug session" in res["error"]


def test_runtime_log_tool_definitions_registered() -> None:
    names = {t["function"]["name"] for t in TOOL_DEFINITIONS}
    assert {"get_debug_logs", "get_build_logs", "capture_serial"} <= names


def test_log_tools_read_structured_data(monkeypatch) -> None:
    from services import luigi_agent

    monkeypatch.setattr(
        "services.luigi_agent.debug_routes.get_session_logs",
        lambda sid, limit: {"ok": True, "session_id": sid, "logs": ["a", "b"], "events": []},
    )
    monkeypatch.setattr(
        "services.luigi_agent.generate_service.get_status",
        lambda rid: {"status": "failed", "issues": [{"message": "gcc missing"}],
                     "warnings": [], "artifact_manifest": [], "compile_check": "skipped"},
    )
    monkeypatch.setattr(
        "services.luigi_agent.flash_service.capture_serial",
        lambda port, seconds, trigger: {"ok": True, "port": port, "text": "boot ok",
                                        "bytes": 7, "rate_guard_trips": 0},
    )

    logs = luigi_agent.get_debug_logs_tool({}, {"debug": {"session_id": "s2"}})
    assert logs["ok"] is True and logs["logs"] == ["a", "b"]

    build = asyncio.run(luigi_agent.get_build_logs_tool({"request_id": "r1"}))
    assert build["ok"] is False and build["status"] == "failed"
    assert build["issues"][0]["message"] == "gcc missing"

    serial = luigi_agent.capture_serial_tool({"port": "COM5", "seconds": 1})
    assert serial["ok"] is True and serial["text"] == "boot ok"


def test_remember_project_fact_proposal() -> None:
    from services.llm_service import _format_workspace_context

    proposal = proposal_from_tool("remember_project_fact", {
        "content": "LED1=PB5 低有效", "kind": "fact",
    })
    assert proposal is not None and proposal["action"] == "remember_project_fact"
    assert proposal["params"]["content"] == "LED1=PB5 低有效"

    ctx = _format_workspace_context({
        "project_memory": [{"kind": "constraint", "content": "SPI Flash 容量 1MB"}]
    })
    assert "Project memory (persistent" in ctx
    assert "SPI Flash 容量 1MB" in ctx
