"""Debug API routes for HW2C Studio (placeholder for future implementation).

This module provides stub endpoints for online debugging features that will be
implemented in a future release. Currently returns 501 Not Implemented for all
endpoints, serving as a contract definition for the frontend.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api/debug", tags=["debug"])


class DebugSessionRequest(BaseModel):
    """Request to start a debug session."""
    target: str  # MCU part number or probe identifier
    firmware_path: Optional[str] = None  # Path to .elf/.bin file


class DebugSessionResponse(BaseModel):
    """Response with debug session info."""
    session_id: str
    status: str
    message: str


class BreakpointRequest(BaseModel):
    """Request to set a breakpoint."""
    session_id: str
    address: str  # Hex address or symbol name
    condition: Optional[str] = None


class BreakpointResponse(BaseModel):
    """Response with breakpoint info."""
    breakpoint_id: str
    address: str
    status: str


@router.post("/session", response_model=DebugSessionResponse)
async def start_debug_session(req: DebugSessionRequest):
    """Start a debug session with the target device.

    Future implementation will:
    1. Connect to debug probe (ST-Link/DAPLink) via pyOCD
    2. Load firmware image
    3. Set up GDB server
    4. Return session ID for subsequent commands

    Current: Returns 501 Not Implemented.
    """
    raise HTTPException(
        status_code=501,
        detail="Online debugging is not yet implemented. This feature will be available in a future release."
    )


@router.post("/session/{session_id}/stop")
async def stop_debug_session(session_id: str):
    """Stop an active debug session.

    Future implementation will:
    1. Send halt command to target
    2. Disconnect GDB server
    3. Release debug probe

    Current: Returns 501 Not Implemented.
    """
    raise HTTPException(
        status_code=501,
        detail="Online debugging is not yet implemented."
    )


@router.post("/breakpoint", response_model=BreakpointResponse)
async def set_breakpoint(req: BreakpointRequest):
    """Set a breakpoint in the debug session.

    Future implementation will:
    1. Validate address/symbol
    2. Insert breakpoint via GDB MI
    3. Return breakpoint ID

    Current: Returns 501 Not Implemented.
    """
    raise HTTPException(
        status_code=501,
        detail="Online debugging is not yet implemented."
    )


@router.get("/session/{session_id}/status")
async def get_debug_status(session_id: str):
    """Get current debug session status.

    Future implementation will return:
    - CPU state (running/halted)
    - Current program counter
    - Stack frame info
    - Variable values

    Current: Returns 501 Not Implemented.
    """
    raise HTTPException(
        status_code=501,
        detail="Online debugging is not yet implemented."
    )


@router.get("/stream/{session_id}")
async def debug_stream(session_id: str):
    """SSE endpoint for real-time debug events.

    Future implementation will stream:
    - Breakpoint hits
    - Console output (semihosting/RTT)
    - Variable changes
    - Task switches (FreeRTOS aware)

    Current: Returns 501 Not Implemented.
    """
    raise HTTPException(
        status_code=501,
        detail="Online debugging is not yet implemented."
    )