"""Uploaded EDA source registry used by Luigi's parse tool."""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile

from services import eda_source_store

router = APIRouter(prefix="/api/eda", tags=["eda"])


def _bad(message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"code": "E_BAD_INPUT", "message": message})


@router.post("/sources")
async def save_source(
    netlist: UploadFile = File(...),
    bom: UploadFile | None = File(None),
) -> dict:
    data = await netlist.read()
    bom_data = await bom.read() if bom else None
    try:
        return eda_source_store.save(
            netlist.filename or "source", data,
            bom.filename if bom else None, bom_data,
        )
    except ValueError as exc:
        raise _bad(str(exc)) from exc


@router.get("/sources")
async def list_sources() -> dict:
    items = eda_source_store.list_sources()
    return {"sources": items, "count": len(items)}


@router.delete("/sources/{source_id}")
async def delete_source(source_id: str) -> dict:
    if not eda_source_store.delete(source_id):
        raise HTTPException(status_code=404, detail={"code": "E_NOT_FOUND", "message": "EDA source not found"})
    return {"source_id": source_id, "status": "deleted"}
