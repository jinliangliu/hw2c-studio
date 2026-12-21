"""Workspace + Git versioning routes (``/api/workspaces``).

Users configure one or more workspaces (local directories).  Generating into
a workspace writes the hw2c project plus its six source YAML layers under
``<workspace>/projects/<name>`` and commits it to a per-project Git repo.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services import project_memory_service as memory
from services import workspace_service as ws
from services.workspace_service import WorkspaceError

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


class WorkspaceCreate(BaseModel):
    name: str
    path: Optional[str] = None
    description: Optional[str] = None
    auto_commit: Optional[bool] = True
    commit_template: Optional[str] = None
    active: Optional[bool] = False


class WorkspaceUpdate(BaseModel):
    name: Optional[str] = None
    path: Optional[str] = None
    description: Optional[str] = None
    auto_commit: Optional[bool] = None
    commit_template: Optional[str] = None
    active: Optional[bool] = None


class GenerateInWorkspaceRequest(BaseModel):
    project_name: str = Field(default="firmware", max_length=64)
    message: Optional[str] = None
    hardware_yaml: str = ""
    task_yaml: str = ""
    components_yaml: str = ""
    bind_yaml: str = ""
    params_yaml: str = ""
    pubsub_yaml: str = ""


class RestoreRequest(BaseModel):
    commit: str


def _fail(exc: WorkspaceError) -> HTTPException:
    return HTTPException(
        status_code=exc.status,
        detail={"code": exc.code, "message": exc.message},
    )


@router.get("")
async def list_workspaces() -> Dict[str, Any]:
    try:
        return ws.list_workspaces()
    except WorkspaceError as exc:
        raise _fail(exc)


class MemoryAdd(BaseModel):
    content: str = Field(min_length=1, max_length=1200)
    kind: str = "fact"
    source: str = "user"


def _require_workspace(ws_id: str) -> None:
    if not ws.workspace_exists(ws_id):
        raise HTTPException(status_code=404, detail={"code": "E_NOT_FOUND", "message": "workspace not found"})


@router.get("/{ws_id}/memory")
async def get_workspace_memory(ws_id: str) -> Dict[str, Any]:
    _require_workspace(ws_id)
    entries = memory.list_entries(ws_id)
    return {"workspace_id": ws_id, "entries": entries, "count": len(entries)}


@router.post("/{ws_id}/memory")
async def add_workspace_memory(ws_id: str, req: MemoryAdd) -> Dict[str, Any]:
    _require_workspace(ws_id)
    try:
        entry = memory.add_entry(ws_id, req.content, req.kind, req.source)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "E_BAD_INPUT", "message": str(exc)}) from exc
    return {"entry": entry}


@router.delete("/{ws_id}/memory/{entry_id}")
async def delete_workspace_memory(ws_id: str, entry_id: str) -> Dict[str, Any]:
    _require_workspace(ws_id)
    if not memory.delete_entry(ws_id, entry_id):
        raise HTTPException(status_code=404, detail={"code": "E_NOT_FOUND", "message": "memory entry not found"})
    return {"entry_id": entry_id, "status": "deleted"}


@router.post("")
async def create_workspace(req: WorkspaceCreate) -> Dict[str, Any]:
    try:
        return ws.create_workspace(req.model_dump())
    except WorkspaceError as exc:
        raise _fail(exc)


@router.put("/{ws_id}")
async def update_workspace(ws_id: str, req: WorkspaceUpdate) -> Dict[str, Any]:
    try:
        return ws.update_workspace(ws_id, req.model_dump(exclude_none=True))
    except WorkspaceError as exc:
        raise _fail(exc)


@router.delete("/{ws_id}")
async def delete_workspace(ws_id: str) -> Dict[str, Any]:
    try:
        return ws.delete_workspace(ws_id)
    except WorkspaceError as exc:
        raise _fail(exc)


@router.get("/{ws_id}/projects")
async def list_projects(ws_id: str) -> Dict[str, Any]:
    try:
        return ws.list_projects(ws_id)
    except WorkspaceError as exc:
        raise _fail(exc)


@router.post("/{ws_id}/projects/generate")
async def generate_project(ws_id: str, req: GenerateInWorkspaceRequest) -> Dict[str, Any]:
    """Generate firmware into the workspace project and commit a new version."""
    layers = {
        "hardware": req.hardware_yaml,
        "task": req.task_yaml,
        "components": req.components_yaml,
        "bind": req.bind_yaml,
        "params": req.params_yaml,
        "pubsub": req.pubsub_yaml,
    }
    try:
        return ws.generate_project(ws_id, layers, req.project_name, req.message or "")
    except WorkspaceError as exc:
        raise _fail(exc)


@router.get("/{ws_id}/projects/{project}/versions")
async def list_versions(ws_id: str, project: str) -> Dict[str, Any]:
    try:
        return ws.list_versions(ws_id, project)
    except WorkspaceError as exc:
        raise _fail(exc)


@router.post("/{ws_id}/projects/{project}/restore")
async def restore_version(ws_id: str, project: str, req: RestoreRequest) -> Dict[str, Any]:
    try:
        return ws.restore_version(ws_id, project, req.commit)
    except WorkspaceError as exc:
        raise _fail(exc)
