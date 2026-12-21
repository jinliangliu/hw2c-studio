"""Debug API routes for HW2C Studio.

Each debug session owns two child processes:

    pyocd gdbserver (127.0.0.1:<free port>)  ◀── arm-none-eabi-gdb --interpreter=mi2
                                                  (services/gdb_mi.MIGDB)

* ``POST /session`` starts the gdbserver, then attaches a GDB/MI client to it
  (optional ELF symbols via ``firmware_path``). If no gdb binary is installed the
  session still runs, but breakpoints stay recorded-only and execution control
  is unavailable.
* ``POST /breakpoint`` / ``DELETE /breakpoint/{id}`` insert/delete real gdb
  breakpoints when the MI client is attached.
* ``POST /session/{id}/continue|interrupt`` control execution; ``GET
  /session/{id}/status`` reports CPU state and program counter as observed from
  MI async records.
* ``GET /stream/{id}`` streams gdbserver + gdb output and stop/run events as SSE.

Safety model (same gate as flashing):

1. ``HW2C_ENABLE_FLASH=1`` must be set, otherwise the routes answer 403.
2. ``confirm: true`` must be sent explicitly, otherwise 403.
3. Targets, addresses and conditions are validated before they reach gdb/pyOCD;
   errors are sanitised so no local path or raw traceback crosses the boundary.
4. The session loads symbols only — flashing stays in ``/api/flash`` (write +
   read-back verification), never through the debug channel.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from services import flash_service
from services.flash_service import FlashError
from services.gdb_mi import MIError, MIGDB, find_gdb, stop_summary

router = APIRouter(prefix="/api/debug", tags=["debug"])

# pyOCD target names look like "stm32f407vgtx" or "cortex_m"; keep it strict.
_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
# Accept "0x08001234" or a C identifier (symbol name).
_ADDRESS_RE = re.compile(r"^(0[xX][0-9a-fA-F]{1,16}|[A-Za-z_][A-Za-z0-9_]{0,127})$")

_STARTUP_TIMEOUT_S = 10.0
_STOP_TIMEOUT_S = 5.0
_STATE_WAIT_S = 2.0
_CONDITION_MAX = 200
_LOG_LINES = 200
_EVENT_LINES = 500
_POLL_INTERVAL_S = 0.5
_HEARTBEAT_EVERY_S = 5.0

# Markers pyOCD prints once the GDB server socket accepts connections.
_READY_MARKERS = ("GDB server", "listening", "Press Ctrl+C")


# ---------------------------------------------------------------------------
# Session model
# ---------------------------------------------------------------------------

@dataclass
class Breakpoint:
    """A breakpoint tracked for a session; inserted into gdb when MI is attached."""

    id: str
    address: str
    condition: Optional[str] = None
    status: str = "pending"            # pending | inserted
    note: str = "recorded only: gdb/mi not attached"
    hits: int = 0
    number: str = ""                   # gdb breakpoint number
    location: str = ""                 # func / offset gdb resolved it to
    gdb_addr: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "breakpoint_id": self.id,
            "address": self.address,
            "condition": self.condition,
            "status": self.status,
            "note": self.note,
            "hits": self.hits,
            "number": self.number,
            "location": self.location,
            "gdb_addr": self.gdb_addr,
        }


@dataclass
class DebugSession:
    """A pyOCD GDB server plus its GDB/MI client and bookkeeping."""

    session_id: str
    target: str
    firmware_path: Optional[str]
    port: int
    created_at: str
    status: str = "starting"           # starting | running | stopping | stopped | failed
    error: str = ""
    process: Optional[asyncio.subprocess.Process] = None
    reader: Optional[asyncio.Task] = None
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    logs: deque = field(default_factory=lambda: deque(maxlen=_LOG_LINES))
    breakpoints: list[Breakpoint] = field(default_factory=list)
    # --- GDB/MI state, updated from async records ---
    mi: Optional[MIGDB] = None
    cpu_state: str = "unknown"         # unknown | running | halted
    pc: str = ""
    func: str = ""
    stop_reason: str = ""
    events: deque = field(default_factory=lambda: deque(maxlen=_EVENT_LINES))
    seq: int = 0

    def push_event(self, name: str, data: dict[str, Any]) -> None:
        self.seq += 1
        self.events.append((self.seq, name, data))

    def push_log(self, line: str, source: str = "pyocd") -> None:
        self.logs.append(line)
        self.push_event("log", {"line": line, "source": source})

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "target": self.target,
            "firmware_path": self.firmware_path,
            "port": self.port,
            "status": self.status,
            "created_at": self.created_at,
            "error": self.error,
            "mi_attached": self.mi is not None,
            "cpu_state": self.cpu_state,
            "program_counter": self.pc or None,
            "func": self.func or None,
            "stop_reason": self.stop_reason or None,
            "breakpoints": [bp.to_dict() for bp in self.breakpoints],
            "log_tail": list(self.logs)[-20:],
        }


_sessions: dict[str, DebugSession] = {}


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class DebugSessionRequest(BaseModel):
    """Request to start a debug session."""

    target: str
    firmware_path: Optional[str] = None
    confirm: bool = False


class DebugSessionResponse(BaseModel):
    session_id: str
    status: str
    message: str
    port: int = 0
    mi_attached: bool = False


class BreakpointRequest(BaseModel):
    session_id: str
    address: str
    condition: Optional[str] = None


class BreakpointResponse(BaseModel):
    breakpoint_id: str
    address: str
    status: str
    note: str = ""
    number: str = ""
    location: str = ""
    gdb_addr: str = ""


# ---------------------------------------------------------------------------
# Guards and helpers
# ---------------------------------------------------------------------------

def _http_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _mi_http_error(exc: MIError) -> HTTPException:
    status = 504 if exc.code == "E_TIMEOUT" else 502
    return _http_error(status, exc.code, flash_service.safe_message(exc.message))


def _require_enabled() -> None:
    if not flash_service.enabled():
        raise _http_error(
            403,
            "E_DEBUG_DISABLED",
            "debug is disabled (set HW2C_ENABLE_FLASH=1 to enable)",
        )


def _require_confirm(confirm: bool) -> None:
    if confirm is not True:
        raise _http_error(
            403,
            "E_CONFIRM_REQUIRED",
            "debug session requires explicit confirmation (confirm=true)",
        )


def _get_session(session_id: str) -> DebugSession:
    session = _sessions.get(session_id)
    if session is None:
        raise _http_error(404, "E_NOT_FOUND", "debug session not found")
    return session


def get_session_logs(session_id: str, limit: int = 80) -> dict[str, Any]:
    """Structured, read-only accessor for Luigi's log tool (no HTTP involved)."""
    session = _sessions.get(session_id)
    if session is None:
        return {"ok": False, "error": "debug session not found"}
    lines = [str(line) for line in list(session.logs)[-max(1, min(int(limit), _LOG_LINES)):]]
    events = [
        {"seq": seq, "event": name, "data": data}
        for seq, name, data in list(session.events)[-max(1, min(int(limit), _EVENT_LINES)):]
    ]
    return {"ok": True, "session_id": session_id, "status": session.status,
            "logs": lines, "events": events}


def _free_port() -> int:
    """Ask the OS for an unused localhost port for the GDB server."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _valid_condition(condition: Optional[str]) -> Optional[str]:
    """A breakpoint condition is a C expression; reject control characters."""
    if condition is None:
        return None
    condition = condition.strip()
    if not condition:
        return None
    if len(condition) > _CONDITION_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in condition):
        raise _http_error(400, "E_BAD_INPUT", "breakpoint condition is invalid")
    return condition


def _on_mi_event(session: DebugSession, record: dict[str, Any]) -> None:
    """Synchronous listener for MI async/stream records (runs in the reader task)."""
    rtype = record.get("type")
    if rtype == "stream":
        text = str(record.get("text", "")).rstrip("\r\n")
        if text:
            session.push_log(flash_service.safe_message(text), source="gdb")
        return

    cls = record.get("class", "")
    results = record.get("results") or {}

    if cls == "stopped":
        summary = stop_summary(results)
        session.cpu_state = "halted"
        session.pc = summary["pc"]
        session.func = summary["func"]
        session.stop_reason = summary["reason"]
        if summary["reason"] == "breakpoint-hit" and summary["bkptno"]:
            for bp in session.breakpoints:
                if bp.number and bp.number == summary["bkptno"]:
                    bp.hits += 1
                    break
        session.push_event("stopped", summary)
    elif cls == "running":
        session.cpu_state = "running"
        session.push_event("running", {"thread_id": results.get("thread-id", "")})
    elif cls == "exited":
        # gdb terminated on its own (crash / quit): fail the session if live.
        session.cpu_state = "unknown"
        if session.status == "running":
            session.status = "failed"
            session.error = session.error or "gdb exited unexpectedly"
        session.push_event("mi-exited", {})
    elif cls in ("thread-selected", "thread-created", "thread-exited"):
        session.push_event(cls, results)


async def _wait_for_state(session: DebugSession, target: str, timeout: float) -> bool:
    """Poll until ``session.cpu_state == target``; returns True when reached."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if session.cpu_state == target:
            return True
        await asyncio.sleep(0.05)
    return session.cpu_state == target


async def _pump_output(session: DebugSession) -> None:
    """Collect pyOCD output, flag readiness, and record how the process ended."""
    process = session.process
    if process is None or process.stdout is None:
        return
    try:
        async for raw in process.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            if not line:
                continue
            session.push_log(flash_service.safe_message(line))
            if session.status == "starting" and any(m in line for m in _READY_MARKERS):
                session.status = "running"
                session.ready.set()
    finally:
        returncode = await process.wait()
        if session.status in ("starting", "running"):
            if returncode == 0:
                session.status = "stopped"
            else:
                session.status = "failed"
                session.error = session.error or f"pyocd exited with code {returncode}"
        session.ready.set()


async def _stop_session(session: DebugSession) -> None:
    """Close the MI client, then terminate the GDB server, escalating to kill."""
    session.status = "stopping"

    if session.mi is not None:
        try:
            await session.mi.close()
        except Exception:  # noqa: BLE001 - never let cleanup raise
            pass

    process = session.process
    if process is not None and process.returncode is None:
        try:
            process.terminate()
            await asyncio.wait_for(process.wait(), timeout=_STOP_TIMEOUT_S)
        except asyncio.TimeoutError:
            process.kill()
            await asyncio.wait_for(process.wait(), timeout=_STOP_TIMEOUT_S)
        except ProcessLookupError:
            pass
    if session.reader is not None and not session.reader.done():
        session.reader.cancel()
    session.status = "stopped"


async def shutdown_sessions() -> None:
    """Stop every live session — called from the app lifespan on shutdown."""
    for session in list(_sessions.values()):
        try:
            await _stop_session(session)
        except Exception:  # noqa: BLE001 - shutdown must never raise
            pass
    _sessions.clear()


async def _attach_mi(session: DebugSession) -> None:
    """Start the GDB/MI client and connect it to the session's gdbserver.

    Raises MIError when gdb is present but cannot attach; a missing gdb binary
    is not an error (the session simply runs without MI).
    """
    binary = find_gdb()
    if not binary:
        session.push_log("gdb binary not found: breakpoints stay record-only", source="studio")
        return

    mi = MIGDB(binary)
    await mi.start()
    mi.add_listener(lambda record: _on_mi_event(session, record))
    session.mi = mi

    await mi.connect_extended_remote("127.0.0.1", session.port)
    if session.firmware_path:
        await mi.load_executable(session.firmware_path)

    # gdbserver halts the target on attach and gdb reports it via *stopped.
    if not await _wait_for_state(session, "halted", _STATE_WAIT_S):
        # Fall back to a synchronous query if the async record was missed.
        try:
            results = await mi.command("-thread-info", timeout=_STATE_WAIT_S)
            threads = results.get("threads") or []
            if threads and isinstance(threads[0], dict):
                thread = threads[0]
                frame = thread.get("frame") or {}
                session.cpu_state = "halted" if thread.get("state") == "stopped" else "unknown"
                session.pc = str(frame.get("addr", session.pc))
                session.func = str(frame.get("func", session.func))
        except MIError:
            pass


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("/session", response_model=DebugSessionResponse)
async def start_debug_session(req: DebugSessionRequest) -> DebugSessionResponse:
    """Start a pyOCD GDB server and attach a GDB/MI client to it."""
    _require_enabled()
    _require_confirm(req.confirm)

    target = req.target.strip()
    if not _TARGET_RE.match(target):
        raise _http_error(400, "E_BAD_INPUT", "invalid target name")

    firmware_path: Optional[str] = None
    if req.firmware_path:
        firmware_path = os.path.abspath(os.path.expanduser(req.firmware_path))
        if not os.path.isfile(firmware_path):
            raise _http_error(400, "E_BAD_INPUT", "firmware_path does not exist")

    try:
        binary = flash_service.pyocd_binary()
    except FlashError as exc:
        raise _http_error(404, exc.code, exc.message) from exc

    port = _free_port()
    session = DebugSession(
        session_id=str(uuid.uuid4()),
        target=target,
        firmware_path=firmware_path,
        port=port,
        created_at=_utc_now(),
    )

    cmd = [binary, "gdbserver", "--target", target, "--port", str(port)]
    try:
        session.process = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except OSError as exc:
        raise _http_error(
            502, "E_NOT_FOUND", f"cannot start pyocd: {type(exc).__name__}"
        ) from exc

    session.reader = asyncio.create_task(_pump_output(session))
    _sessions[session.session_id] = session

    try:
        await asyncio.wait_for(session.ready.wait(), timeout=_STARTUP_TIMEOUT_S)
    except asyncio.TimeoutError:
        await _stop_session(session)
        _sessions.pop(session.session_id, None)
        raise _http_error(
            504,
            "E_TIMEOUT",
            f"pyocd gdbserver did not report ready within {_STARTUP_TIMEOUT_S:g}s",
        ) from None

    if session.status != "running":
        await _stop_session(session)
        _sessions.pop(session.session_id, None)
        raise _http_error(
            502, "E_PROBE", session.error or "pyocd gdbserver exited during startup"
        )

    try:
        await _attach_mi(session)
    except MIError as exc:
        await _stop_session(session)
        _sessions.pop(session.session_id, None)
        raise _mi_http_error(exc) from exc

    if session.mi is not None:
        message = f"GDB server on 127.0.0.1:{port} for {target}, gdb/mi attached"
    else:
        message = (
            f"GDB server on 127.0.0.1:{port} for {target}; "
            "gdb binary not found — breakpoints will be recorded only"
        )

    return DebugSessionResponse(
        session_id=session.session_id,
        status=session.status,
        message=message,
        port=port,
        mi_attached=session.mi is not None,
    )


@router.post("/session/{session_id}/stop")
async def stop_debug_session(session_id: str) -> dict[str, Any]:
    """Stop the MI client, the GDB server and drop the session."""
    session = _get_session(session_id)
    await _stop_session(session)
    _sessions.pop(session_id, None)
    return {"session_id": session_id, "status": "stopped", "message": "debug session stopped"}


@router.get("/session/{session_id}/status")
async def get_debug_status(session_id: str) -> dict[str, Any]:
    """Session metadata, MI state (cpu_state / program_counter) and breakpoints."""
    session = _get_session(session_id)
    return session.to_dict()


@router.post("/session/{session_id}/continue")
async def continue_execution(session_id: str) -> dict[str, Any]:
    """Resume the target."""
    session = _get_session(session_id)
    if session.mi is None:
        raise _http_error(409, "E_GDB_UNAVAILABLE", "gdb/mi is not attached to this session")
    if session.cpu_state == "running":
        raise _http_error(409, "E_STATE", "target is already running")
    try:
        await session.mi.continue_exec()
    except MIError as exc:
        raise _mi_http_error(exc) from exc
    return {"session_id": session_id, "cpu_state": session.cpu_state}


@router.post("/session/{session_id}/interrupt")
async def interrupt_execution(session_id: str) -> dict[str, Any]:
    """Halt the running target and wait briefly for the stop event."""
    session = _get_session(session_id)
    if session.mi is None:
        raise _http_error(409, "E_GDB_UNAVAILABLE", "gdb/mi is not attached to this session")
    if session.cpu_state == "halted":
        return {"session_id": session_id, "cpu_state": session.cpu_state}
    try:
        await session.mi.interrupt_exec()
    except MIError as exc:
        raise _mi_http_error(exc) from exc
    await _wait_for_state(session, "halted", _STATE_WAIT_S)
    return {
        "session_id": session_id,
        "cpu_state": session.cpu_state,
        "program_counter": session.pc or None,
        "func": session.func or None,
    }


@router.post("/breakpoint", response_model=BreakpointResponse)
async def set_breakpoint(req: BreakpointRequest) -> BreakpointResponse:
    """Insert a breakpoint into gdb (or record it when MI is unavailable)."""
    session = _get_session(req.session_id)

    address = req.address.strip()
    if not _ADDRESS_RE.match(address):
        raise _http_error(
            400, "E_BAD_INPUT", "address must be 0x-prefixed hex or a symbol name"
        )
    condition = _valid_condition(req.condition)

    breakpoint = Breakpoint(id=str(uuid.uuid4()), address=address, condition=condition)

    if session.mi is not None:
        try:
            bkpt = await session.mi.insert_breakpoint(address, condition)
        except MIError as exc:
            raise _mi_http_error(exc) from exc
        breakpoint.number = str(bkpt.get("number", ""))
        breakpoint.location = str(
            bkpt.get("func") or bkpt.get("at") or bkpt.get("fullname") or ""
        )
        breakpoint.gdb_addr = str(bkpt.get("addr", ""))
        breakpoint.status = "inserted"
        breakpoint.note = f"inserted as gdb breakpoint #{breakpoint.number}"

    session.breakpoints.append(breakpoint)

    return BreakpointResponse(
        breakpoint_id=breakpoint.id,
        address=breakpoint.address,
        status=breakpoint.status,
        note=breakpoint.note,
        number=breakpoint.number,
        location=breakpoint.location,
        gdb_addr=breakpoint.gdb_addr,
    )


@router.delete("/breakpoint/{breakpoint_id}")
async def remove_breakpoint(breakpoint_id: str, session_id: str) -> dict[str, Any]:
    """Delete the breakpoint from gdb (when inserted) and forget it."""
    session = _get_session(session_id)
    target = next((bp for bp in session.breakpoints if bp.id == breakpoint_id), None)
    if target is None:
        raise _http_error(404, "E_NOT_FOUND", "breakpoint not found")

    if session.mi is not None and target.number:
        try:
            await session.mi.delete_breakpoint(target.number)
        except MIError as exc:
            raise _mi_http_error(exc) from exc

    session.breakpoints = [bp for bp in session.breakpoints if bp.id != breakpoint_id]
    return {"breakpoint_id": breakpoint_id, "status": "removed"}


@router.get("/stream/{session_id}")
async def debug_stream(session_id: str):
    """Stream logs and MI state events as Server-Sent Events until the session ends."""
    session = _get_session(session_id)

    async def event_generator():
        last_seq = 0
        elapsed = 0.0
        yield (
            "event: connected\n"
            f"data: {json.dumps({'session_id': session_id, 'port': session.port, 'mi_attached': session.mi is not None})}\n\n"
        )
        while True:
            for seq, name, data in list(session.events):
                if seq <= last_seq:
                    continue
                last_seq = seq
                yield f"event: {name}\ndata: {json.dumps(data)}\n\n"

            if session.status in ("stopped", "failed"):
                yield f'event: exit\ndata: {json.dumps({"status": session.status})}\n\n'
                return

            await asyncio.sleep(_POLL_INTERVAL_S)
            elapsed += _POLL_INTERVAL_S
            if elapsed >= _HEARTBEAT_EVERY_S:
                elapsed = 0.0
                yield 'event: heartbeat\ndata: {"status": "alive"}\n\n'

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/probes")
async def list_probes() -> dict[str, Any]:
    """Debug probes visible to pyOCD (reuses the flash service implementation)."""
    _require_enabled()
    try:
        return flash_service.list_probes()
    except FlashError as exc:
        raise _http_error(400, exc.code, exc.message) from exc
