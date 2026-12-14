"""Debug API routes for HW2C Studio.

Online debugging is built on a pyOCD GDB server owned by the backend:

* ``POST /session`` spawns ``pyocd gdbserver`` for the requested target and waits
  until the server reports that it is listening. The process lifetime is tied to
  the session, and every session is stopped when the app shuts down.
* ``GET /stream/{id}`` streams the server output as Server-Sent Events.
* Breakpoints are recorded per session. Inserting them into a live target needs a
  GDB/MI client, which is not wired up yet — they stay ``pending`` and say so.

Safety model (same gate as flashing):

1. ``HW2C_ENABLE_FLASH=1`` must be set, otherwise the routes answer 403.
2. ``confirm: true`` must be sent explicitly, otherwise 403.
3. Targets and addresses are validated before they reach pyOCD, and errors are
   sanitised so no local path or raw traceback crosses the boundary.
"""

from __future__ import annotations

import asyncio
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

router = APIRouter(prefix="/api/debug", tags=["debug"])

# pyOCD target names look like "stm32f407vgtx" or "cortex_m"; keep it strict.
_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
# Accept "0x08001234" or a C identifier (symbol name).
_ADDRESS_RE = re.compile(r"^(0[xX][0-9a-fA-F]{1,16}|[A-Za-z_][A-Za-z0-9_]{0,127})$")

_STARTUP_TIMEOUT_S = 10.0
_STOP_TIMEOUT_S = 5.0
_LOG_LINES = 200
_POLL_INTERVAL_S = 0.5
_HEARTBEAT_EVERY_S = 5.0

# Markers pyOCD prints once the GDB server socket accepts connections.
_READY_MARKERS = ("GDB server", "listening", "Press Ctrl+C")


# ---------------------------------------------------------------------------
# Session model
# ---------------------------------------------------------------------------

@dataclass
class Breakpoint:
    """A breakpoint request recorded against a session."""

    id: str
    address: str
    condition: Optional[str] = None
    status: str = "pending"
    note: str = "not inserted: no GDB/MI client attached yet"
    hits: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "breakpoint_id": self.id,
            "address": self.address,
            "condition": self.condition,
            "status": self.status,
            "note": self.note,
            "hits": self.hits,
        }


@dataclass
class DebugSession:
    """A pyOCD GDB server instance plus its bookkeeping."""

    session_id: str
    target: str
    firmware_path: Optional[str]
    port: int
    created_at: str
    status: str = "starting"          # starting | running | failed | stopped
    error: str = ""
    process: Optional[asyncio.subprocess.Process] = None
    reader: Optional[asyncio.Task] = None
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    logs: deque = field(default_factory=lambda: deque(maxlen=_LOG_LINES))
    breakpoints: list[Breakpoint] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "target": self.target,
            "firmware_path": self.firmware_path,
            "port": self.port,
            "status": self.status,
            "created_at": self.created_at,
            "error": self.error,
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


class BreakpointRequest(BaseModel):
    session_id: str
    address: str
    condition: Optional[str] = None


class BreakpointResponse(BaseModel):
    breakpoint_id: str
    address: str
    status: str
    note: str = ""


# ---------------------------------------------------------------------------
# Guards and helpers
# ---------------------------------------------------------------------------

def _http_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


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


def _free_port() -> int:
    """Ask the OS for an unused localhost port for the GDB server."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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
            session.logs.append(flash_service.safe_message(line))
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
    """Terminate the GDB server, escalating to kill if it ignores SIGTERM."""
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


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("/session", response_model=DebugSessionResponse)
async def start_debug_session(req: DebugSessionRequest) -> DebugSessionResponse:
    """Start a pyOCD GDB server for ``req.target`` and return its session id."""
    _require_enabled()
    _require_confirm(req.confirm)

    target = req.target.strip()
    if not _TARGET_RE.match(target):
        raise _http_error(400, "E_BAD_INPUT", "invalid target name")

    try:
        binary = flash_service.pyocd_binary()
    except FlashError as exc:
        raise _http_error(404, exc.code, exc.message) from exc

    port = _free_port()
    session = DebugSession(
        session_id=str(uuid.uuid4()),
        target=target,
        firmware_path=req.firmware_path,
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

    return DebugSessionResponse(
        session_id=session.session_id,
        status=session.status,
        message=f"GDB server listening on 127.0.0.1:{port} for {target}",
        port=port,
    )


@router.post("/session/{session_id}/stop")
async def stop_debug_session(session_id: str) -> dict[str, Any]:
    """Stop the GDB server and drop the session."""
    session = _get_session(session_id)
    await _stop_session(session)
    _sessions.pop(session_id, None)
    return {"session_id": session_id, "status": "stopped", "message": "debug session stopped"}


@router.get("/session/{session_id}/status")
async def get_debug_status(session_id: str) -> dict[str, Any]:
    """Session metadata, pyOCD log tail and recorded breakpoints."""
    session = _get_session(session_id)
    return {
        **session.to_dict(),
        # Populated once a GDB/MI client is attached (see the module docstring).
        "cpu_state": "unknown",
        "program_counter": None,
    }


@router.post("/breakpoint", response_model=BreakpointResponse)
async def set_breakpoint(req: BreakpointRequest) -> BreakpointResponse:
    """Record a breakpoint request for the session."""
    session = _get_session(req.session_id)

    address = req.address.strip()
    if not _ADDRESS_RE.match(address):
        raise _http_error(
            400, "E_BAD_INPUT", "address must be 0x-prefixed hex or a symbol name"
        )

    breakpoint = Breakpoint(
        id=str(uuid.uuid4()),
        address=address,
        condition=(req.condition or None),
    )
    session.breakpoints.append(breakpoint)

    return BreakpointResponse(
        breakpoint_id=breakpoint.id,
        address=breakpoint.address,
        status=breakpoint.status,
        note=breakpoint.note,
    )


@router.delete("/breakpoint/{breakpoint_id}")
async def remove_breakpoint(breakpoint_id: str, session_id: str) -> dict[str, Any]:
    """Forget a recorded breakpoint."""
    session = _get_session(session_id)
    remaining = [bp for bp in session.breakpoints if bp.id != breakpoint_id]
    if len(remaining) == len(session.breakpoints):
        raise _http_error(404, "E_NOT_FOUND", "breakpoint not found")
    session.breakpoints = remaining
    return {"breakpoint_id": breakpoint_id, "status": "removed"}


@router.get("/stream/{session_id}")
async def debug_stream(session_id: str):
    """Stream pyOCD output as Server-Sent Events until the session ends."""
    session = _get_session(session_id)

    async def event_generator():
        index = 0
        elapsed = 0.0
        yield (
            'event: connected\n'
            f'data: {{"session_id": "{session_id}", "port": {session.port}}}\n\n'
        )
        while True:
            lines = list(session.logs)
            while index < len(lines):
                payload = lines[index].replace("\\", "\\\\").replace('"', '\\"')
                yield f'event: log\ndata: {{"line": "{payload}"}}\n\n'
                index += 1

            if session.status in ("stopped", "failed"):
                yield f'event: exit\ndata: {{"status": "{session.status}"}}\n\n'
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
