"""Build & Flash routes — async compile + pyOCD flash with confirmation gate.

Build reuses ``services/generate_service.submit_build`` (fresh subprocess, no
--force, artifact manifest with sha256). Flash reuses ``services/flash_service``
(dry-run plan → explicit confirm → sector erase → readback verify).

Safety contract (mirrors the MCP Connector):
- Flash tools are opt-in via ``HW2C_ENABLE_FLASH=1``; disabled by default.
- ``POST /api/flash`` only executes when ``confirm`` is the literal ``true``.
- Errors are sanitized: no local paths or raw pyOCD tracebacks cross the boundary.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Any

from services import generate_service as builds
from services import flash_service as flash

router = APIRouter(prefix="/api", tags=["build"])


# ---------------------------------------------------------------------------
# Build (async compile)
# ---------------------------------------------------------------------------

class BuildRequest(BaseModel):
    """Six-layer YAML payload; hardware is required, others optional."""
    hardware_yaml: str = Field(default="", description="hardware.yaml content")
    task_yaml: str = Field(default="", description="task.yaml content")
    components_yaml: str = Field(default="", description="components.yaml content")
    bind_yaml: str = Field(default="", description="bind.yaml content")
    params_yaml: str = Field(default="", description="params.yaml content")
    pubsub_yaml: str = Field(default="", description="pubsub.yaml content")
    project_name: str = Field(default="firmware")
    yaml: str = Field(default="", description="[DEPRECATED] legacy monolithic YAML")


@router.post("/build")
async def submit_build(req: BuildRequest) -> dict:
    """Queue an async build; returns request_id for status polling.

    Unlike /api/generate (synchronous ZIP stream), this returns immediately and
    the client polls /api/build/{request_id}. No --force is emitted.
    """
    hardware = req.hardware_yaml or req.yaml
    if not hardware:
        raise HTTPException(400, "hardware_yaml (or legacy yaml) is required")

    layers: dict[str, str] = {"hardware": hardware}
    for name in ("task", "components", "bind", "params", "pubsub"):
        text = getattr(req, f"{name}_yaml")
        if text:
            layers[name] = text

    try:
        return builds.submit_build(layers, project_name=req.project_name)
    except builds.BuildError as exc:
        status = 400 if exc.code == "E_BAD_INPUT" else (
            404 if exc.code == "E_NOT_FOUND" else 500)
        raise HTTPException(status, {"code": exc.code, "message": exc.message})


@router.get("/build/{request_id}")
async def build_status(request_id: str) -> dict:
    """Poll build state: queued / running / succeeded / failed / cancelled."""
    try:
        return builds.get_status(request_id)
    except builds.BuildError as exc:
        raise HTTPException(404 if exc.code == "E_NOT_FOUND" else 500,
                            {"code": exc.code, "message": exc.message})


@router.get("/build/{request_id}/artifacts")
async def build_artifacts(request_id: str) -> dict:
    """List executable images (.elf/.bin/.hex/.map) produced by the build."""
    try:
        return {"artifacts": builds.list_artifacts(request_id)}
    except builds.BuildError as exc:
        raise HTTPException(404 if exc.code == "E_NOT_FOUND" else 500,
                            {"code": exc.code, "message": exc.message})


# ---------------------------------------------------------------------------
# Flash (dry-run plan → confirm gate → write → readback verify)
# ---------------------------------------------------------------------------

class FlashPlanRequest(BaseModel):
    request_id: str
    artifact: str = Field(description="manifest .bin image name")
    slot: str = Field(default="", description="A or B (bootloader projects)")


class FlashRequest(FlashPlanRequest):
    confirm: bool = Field(default=False, description="must be literal true to execute")


def _flash_error(exc: flash.FlashError) -> HTTPException:
    status = {
        "E_FORBIDDEN": 403,
        "E_NOT_FOUND": 404,
        "E_BAD_INPUT": 400,
        "E_TOO_LARGE": 413,
    }.get(exc.code, 500)
    return HTTPException(status, {"code": exc.code, "message": exc.message})


@router.post("/flash/plan")
async def flash_plan(req: FlashPlanRequest) -> dict:
    """Dry-run: resolve image to a verified flash address. No hardware I/O."""
    try:
        plan = flash.plan_flash(req.request_id, req.artifact, req.slot, for_write=True)
        return flash.public_plan(plan)
    except flash.FlashError as exc:
        raise _flash_error(exc)


@router.post("/flash")
async def flash_write(req: FlashRequest) -> dict:
    """Execute the flash write. Requires confirm=true (literal boolean)."""
    if req.confirm is not True:
        raise HTTPException(403, {
            "code": "E_CONFIRM_REQUIRED",
            "message": "flash requires confirm=true; call /api/flash/plan first "
                       "and show the user the plan",
        })
    try:
        plan = flash.plan_flash(req.request_id, req.artifact, req.slot, for_write=True)
        result = flash.flash(plan)
        return {k: v for k, v in result.items() if not k.startswith("_")}
    except flash.FlashError as exc:
        raise _flash_error(exc)


@router.get("/flash/probes")
async def flash_probes() -> dict:
    """Enumerate locally attached debug probes (read-only)."""
    try:
        return flash.list_probes()
    except flash.FlashError as exc:
        raise _flash_error(exc)