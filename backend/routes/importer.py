"""POST /api/import/probe and POST /api/import/url — import a project from a URL.

Luigi's external-access flow:

1. ``POST /api/import/probe`` — run by the assistant when a message contains a
   link; reports whether the target looks like an hw2c project file.
2. ``POST /api/import/url`` — run only after the user confirms the proposal
   card (``confirm: true``); downloads to a temporary directory, reads the
   YAML layers, cleans up, and returns the layers for the workspace.

Network work runs in a worker thread so the event loop is never blocked by a
slow remote host. Error codes map to stable HTTP statuses; messages are
sanitised before crossing the boundary.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services import flash_service, remote_import
from services.remote_import import RemoteImportError

router = APIRouter(prefix="/api/import", tags=["import"])

_STATUS_BY_CODE = {
    "E_BAD_INPUT": 400,
    "E_CONFIRM_REQUIRED": 403,
    "E_FORBIDDEN": 403,
    "E_NOT_FOUND": 404,
    "E_TOO_LARGE": 413,
    "E_NO_PROJECT": 422,
    "E_UNSUPPORTED": 422,
    "E_HTTP": 502,
    "E_NETWORK": 502,
    "E_TIMEOUT": 504,
}


class ImportProbeRequest(BaseModel):
    url: str


class ImportUrlRequest(BaseModel):
    url: str
    confirm: bool = False


def _http_error(exc: RemoteImportError) -> HTTPException:
    status = _STATUS_BY_CODE.get(exc.code, 400)
    return HTTPException(
        status_code=status,
        detail={"code": exc.code, "message": flash_service.safe_message(exc.message)},
    )


@router.post("/probe")
async def probe_import_url(req: ImportProbeRequest) -> Dict[str, Any]:
    """Check whether a URL points at an importable hw2c project file."""
    try:
        return await asyncio.to_thread(remote_import.probe_url, req.url)
    except RemoteImportError as exc:
        raise _http_error(exc) from exc


@router.post("/url")
async def import_from_url(req: ImportUrlRequest) -> Dict[str, Any]:
    """Download the project into a temp dir, extract layers and return them."""
    if req.confirm is not True:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "E_CONFIRM_REQUIRED",
                "message": "import requires explicit confirmation (confirm=true)",
            },
        )
    try:
        return await asyncio.to_thread(remote_import.import_from_url, req.url)
    except RemoteImportError as exc:
        raise _http_error(exc) from exc
