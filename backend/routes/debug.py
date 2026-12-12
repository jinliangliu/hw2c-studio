"""Debug API routes for HW2C Studio.

Provides online debugging via pyOCD GDB server with RTT (Real-Time Transfer) support.
Debug sessions are managed in-memory; each session corresponds to a pyOCD GDB server instance.

Safety: Debug sessions require explicit confirmation (similar to flash operations) and
respect the HW2C_ENABLE_FLASH environment variable as a gate.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from typing import Any, Dict, Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

router = APIRouter(prefix="/api/debug", tags=["debug"])

# In-memory session store
_sessions: Dict[str, Dict[str, Any]] = {}


class DebugSessionRequest(BaseModel):
    """Request to start a debug session."""
    target: str  # MCU part number (e.g., stm32f407vgtx)
    firmware_path: Optional[str] = None  # Path to .elf file
    confirm: bool = False  # Must be True to proceed


class DebugSessionResponse(BaseModel):
    """Response with debug session info."""
    session_id: str
    status: str
    message: str


class BreakpointRequest(BaseModel):
    """Request to set a breakpoint."""
    session_id: str
    address: str  # Hex address (e.g., 0x08001234) or symbol name
    condition: Optional[str] = None


class BreakpointResponse(BaseModel):
    """Response with breakpoint info."""
    breakpoint_id: str
    address: str
    status: str


def _check_debug_enabled() -> bool:
    """Check if debug feature is enabled via environment variable."""
    return os.environ.get("HW2C_ENABLE_FLASH", "0") == "1"


@router.post("/session", response_model=DebugSessionResponse)
async def start_debug_session(req: DebugSessionRequest):
    """Start a debug session with the target device.

    This will:
    1. Verify debug feature is enabled (HW2C_ENABLE_FLASH=1)
    2. Check that pyOCD is available
    3. Start a GDB server for the target MCU
    4. Return session ID for subsequent commands

    Note: This is a skeleton implementation. Full pyOCD integration will be added in a future release.
    """
    # Safety gate
    if not _check_debug_enabled():
        raise HTTPException(
            status_code=403,
            detail={
                "code": "E_DEBUG_DISABLED",
                "message": "Debug feature is disabled. Set HW2C_ENABLE_FLASH=1 to enable."
            }
        )

    # Confirmation gate
    if req.confirm is not True:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "E_CONFIRM_REQUIRED",
                "message": "Debug session requires explicit confirmation. Set confirm=true."
            }
        )

    # Generate session ID
    session_id = str(uuid.uuid4())

    # Store session metadata
    _sessions[session_id] = {
        "target": req.target,
        "firmware_path": req.firmware_path,
        "status": "created",
        "created_at": datetime.utcnow().isoformat(),
        "breakpoints": [],
    }

    # TODO: Full implementation will:
    # 1. Check pyOCD availability: subprocess.run(["pyocd", "list"])
    # 2. Start GDB server: pyocd gdbserver --target <target> --elf <firmware>
    # 3. Wait for GDB server to be ready
    # 4. Update session status to "running"

    return DebugSessionResponse(
        session_id=session_id,
        status="created",
        message=f"Debug session created for target {req.target}. GDB server integration pending."
    )


@router.post("/session/{session_id}/stop")
async def stop_debug_session(session_id: str):
    """Stop an active debug session.

    This will:
    1. Send halt command to target (if running)
    2. Terminate GDB server process
    3. Release debug probe
    4. Remove session from store
    """
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]

    # TODO: Full implementation will:
    # 1. Send halt command via GDB MI
    # 2. Terminate GDB server subprocess
    # 3. Wait for process to exit

    session["status"] = "stopped"
    session["stopped_at"] = datetime.utcnow().isoformat()

    # Remove from active sessions (keep for audit)
    del _sessions[session_id]

    return {
        "session_id": session_id,
        "status": "stopped",
        "message": "Debug session stopped."
    }


@router.post("/breakpoint", response_model=BreakpointResponse)
async def set_breakpoint(req: BreakpointRequest):
    """Set a breakpoint in the debug session.

    This will:
    1. Validate session exists
    2. Parse address (hex or symbol)
    3. Insert breakpoint via GDB MI
    4. Return breakpoint ID
    """
    if req.session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[req.session_id]

    # Generate breakpoint ID
    bp_id = str(uuid.uuid4())

    # Store breakpoint metadata
    breakpoint_info = {
        "id": bp_id,
        "address": req.address,
        "condition": req.condition,
        "status": "pending",
        "hit_count": 0,
    }
    session["breakpoints"].append(breakpoint_info)

    # TODO: Full implementation will:
    # 1. Validate address format (hex: 0x..., or symbol name)
    # 2. Send GDB MI command: -break-insert <address>
    # 3. Update breakpoint status to "inserted"

    return BreakpointResponse(
        breakpoint_id=bp_id,
        address=req.address,
        status="pending"
    )


@router.get("/session/{session_id}/status")
async def get_debug_status(session_id: str):
    """Get current debug session status.

    Returns:
    - Session metadata (target, firmware, created_at)
    - CPU state (running/halted)
    - Current program counter
    - Breakpoint list and hit counts
    """
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]

    # TODO: Full implementation will:
    # 1. Query GDB server for current state
    # 2. Return CPU state, PC, stack info
    # 3. Include RTT buffer status

    return {
        "session_id": session_id,
        "target": session["target"],
        "status": session["status"],
        "created_at": session["created_at"],
        "breakpoints": session["breakpoints"],
        "cpu_state": "unknown",  # TODO: Query from GDB
        "program_counter": None,  # TODO: Query from GDB
    }


@router.get("/stream/{session_id}")
async def debug_stream(session_id: str):
    """SSE endpoint for real-time debug events.

    Streams:
    - Breakpoint hits
    - Console output (semihosting/RTT)
    - Variable changes (if debug info available)
    - Task switches (FreeRTOS aware)

    Current: Returns placeholder SSE stream with heartbeat.
    """
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    async def event_generator():
        """Generate SSE events for debug session."""
        # Send initial connection event
        yield f"event: connected\ndata: {{\"session_id\": \"{session_id}\"}}\n\n"

        # TODO: Full implementation will:
        # 1. Monitor GDB server output
        # 2. Parse RTT buffer for console output
        # 3. Detect breakpoint hits
        # 4. Stream events as they occur

        # For now, send heartbeat every 5 seconds
        while session_id in _sessions:
            await asyncio.sleep(5)
            yield f"event: heartbeat\ndata: {{\"status\": \"alive\"}}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )