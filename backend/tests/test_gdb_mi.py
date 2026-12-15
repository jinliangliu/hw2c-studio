"""Tests for the GDB/MI client (services/gdb_mi.py) and debug state handling.

Parser tests are pure. The live test spawns the real gdb when one is installed
and is skipped otherwise; it does not need a target or a debug probe.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services.gdb_mi import (  # noqa: E402
    MIError, MIGDB, find_gdb, parse_record, quote, stop_summary,
)


# ---------------------------------------------------------------------------
# Record parser
# ---------------------------------------------------------------------------

def test_parse_result_with_nested_bkpt() -> None:
    rec = parse_record(
        '7^done,bkpt={number="1",type="breakpoint",addr="0x08000100",'
        'func="main",line="12",thread-groups=["i1"]}'
    )
    assert rec is not None
    assert rec["type"] == "result" and rec["token"] == 7 and rec["class"] == "done"
    bkpt = rec["results"]["bkpt"]
    assert bkpt["number"] == "1"
    assert bkpt["addr"] == "0x08000100"
    assert bkpt["func"] == "main"
    assert bkpt["thread-groups"] == ["i1"]


def test_parse_bare_result() -> None:
    rec = parse_record("^running")
    assert rec is not None
    assert rec["class"] == "running" and rec["results"] == {} and rec["token"] is None


def test_parse_async_stopped_and_summary() -> None:
    rec = parse_record(
        '*stopped,reason="breakpoint-hit",disp="keep",bkptno="1",'
        'frame={addr="0x08000100",func="main",args=[],file="src/main.c",line="12"},'
        'thread-id="1"'
    )
    assert rec is not None
    assert rec["type"] == "async" and rec["kind"] == "*" and rec["class"] == "stopped"
    summary = stop_summary(rec["results"])
    assert summary["reason"] == "breakpoint-hit"
    assert summary["bkptno"] == "1"
    assert summary["pc"] == "0x08000100"
    assert summary["func"] == "main"
    assert summary["line"] == 12


def test_parse_stream_escapes() -> None:
    rec = parse_record(r'~"Reading symbols from C:\\proj\\base.elf...\n"')
    assert rec is not None
    assert rec["type"] == "stream" and rec["kind"] == "~"
    assert rec["text"] == "Reading symbols from C:\\proj\\base.elf...\n"


def test_parse_error_record_unescapes_quotes() -> None:
    rec = parse_record('^error,msg="Undefined command: \\"foo\\"."')
    assert rec is not None
    assert rec["class"] == "error"
    assert rec["results"]["msg"] == 'Undefined command: "foo".'


def test_parse_ignores_noise_and_prompt() -> None:
    assert parse_record("") is None
    assert parse_record("not an MI line") is None
    prompt = parse_record("(gdb)")
    assert prompt is not None and prompt["type"] == "prompt"


def test_quote_escapes_special_chars() -> None:
    assert quote(r'C:\proj\a.elf') == r'"C:\\proj\\a.elf"'
    assert quote('a"b') == r'"a\"b"'


# ---------------------------------------------------------------------------
# Debug route state handling (no processes involved)
# ---------------------------------------------------------------------------

def test_mi_events_update_session_state() -> None:
    from routes import debug as debug_routes

    session = debug_routes.DebugSession(
        session_id="s1", target="stm32f407vgtx", firmware_path=None, port=1,
        created_at="now", status="running",
    )
    bp = debug_routes.Breakpoint(id="b1", address="main", number="1", status="inserted")
    session.breakpoints.append(bp)

    debug_routes._on_mi_event(session, {
        "type": "async", "class": "stopped",
        "results": {
            "reason": "breakpoint-hit", "bkptno": "1",
            "frame": {"addr": "0x08000100", "func": "main", "line": "12"},
        },
    })
    assert session.cpu_state == "halted"
    assert session.pc == "0x08000100" and session.func == "main"
    assert session.stop_reason == "breakpoint-hit"
    assert bp.hits == 1
    assert session.events[-1][1] == "stopped"

    debug_routes._on_mi_event(session, {"type": "async", "class": "running", "results": {}})
    assert session.cpu_state == "running"
    assert session.events[-1][1] == "running"

    # gdb dying on its own fails a live session
    debug_routes._on_mi_event(session, {"type": "async", "class": "exited", "results": {}})
    assert session.status == "failed"


def test_condition_validation_rejects_control_chars() -> None:
    from routes import debug as debug_routes
    from fastapi import HTTPException

    assert debug_routes._valid_condition(None) is None
    assert debug_routes._valid_condition("  ") is None
    assert debug_routes._valid_condition("x > 3") == "x > 3"

    with pytest.raises(HTTPException) as exc:
        debug_routes._valid_condition("x > 3\n-interpreter-exec console quit")
    assert exc.value.status_code == 400


# ---------------------------------------------------------------------------
# Route wiring with a fake MI client (no gdb process)
# ---------------------------------------------------------------------------

class _FakeMI:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def insert_breakpoint(self, location, condition=None):
        self.calls.append(("insert", location, condition))
        return {"number": "3", "func": "main", "addr": "0x08000100"}

    async def delete_breakpoint(self, number):
        self.calls.append(("delete", number))

    async def continue_exec(self):
        self.calls.append(("continue",))

    async def close(self):
        self.calls.append(("close",))


def _make_session(session_id: str):
    from routes import debug as debug_routes
    return debug_routes.DebugSession(
        session_id=session_id, target="stm32f407vgtx", firmware_path=None,
        port=1, created_at="now", status="running",
    )


def test_breakpoints_and_control_with_fake_mi() -> None:
    from fastapi.testclient import TestClient
    from app import app
    from routes import debug as debug_routes

    with TestClient(app) as client:
        session = _make_session("mi-test")
        fake = _FakeMI()
        session.mi = fake  # duck-typed stand-in for MIGDB
        debug_routes._sessions["mi-test"] = session
        try:
            r = client.post("/api/debug/breakpoint",
                            json={"session_id": "mi-test", "address": "main"})
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["status"] == "inserted"
            assert body["number"] == "3"
            assert body["location"] == "main"
            assert fake.calls[-1] == ("insert", "main", None)

            bp_id = body["breakpoint_id"]
            r = client.request("DELETE", "/api/debug/breakpoint/" + bp_id,
                               params={"session_id": "mi-test"})
            assert r.status_code == 200, r.text
            assert fake.calls[-1] == ("delete", "3")

            r = client.post("/api/debug/session/mi-test/continue")
            assert r.status_code == 200, r.text
            assert fake.calls[-1] == ("continue",)

            status = client.get("/api/debug/session/mi-test/status").json()
            assert status["mi_attached"] is True
        finally:
            debug_routes._sessions.pop("mi-test", None)


def test_record_only_breakpoint_without_mi() -> None:
    from fastapi.testclient import TestClient
    from app import app
    from routes import debug as debug_routes

    with TestClient(app) as client:
        debug_routes._sessions["no-mi"] = _make_session("no-mi")
        try:
            r = client.post("/api/debug/breakpoint",
                            json={"session_id": "no-mi", "address": "main"})
            assert r.status_code == 200, r.text
            assert r.json()["status"] == "pending"

            r = client.post("/api/debug/session/no-mi/continue")
            assert r.status_code == 409
            assert r.json()["detail"]["code"] == "E_GDB_UNAVAILABLE"
        finally:
            debug_routes._sessions.pop("no-mi", None)



# ---------------------------------------------------------------------------
# Live gdb round trip (no target attached)
# ---------------------------------------------------------------------------

def test_live_gdb_mi_roundtrip() -> None:
    binary = find_gdb()
    if not binary:
        pytest.skip("gdb not installed")

    async def run() -> None:
        gdb = MIGDB(binary)
        await gdb.start()
        try:
            assert await gdb.evaluate("1+2") == "3"

            with pytest.raises(MIError) as exc:
                await gdb.command("-no-such-command")
            assert exc.value.code == "E_GDB"
        finally:
            await gdb.close()

        assert gdb.exited.is_set()
        with pytest.raises(MIError):
            await gdb.command("-gdb-version")

    asyncio.run(run())
