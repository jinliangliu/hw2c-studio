"""Marketplace API routes for HW2C Studio."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.marketplace_service import (
    list_plugins,
    list_local_plugins,
    get_plugin,
    load_plugin,
    get_plugin_categories,
)
from services import plugin_dir_store

router = APIRouter(prefix="/api/marketplace", tags=["marketplace"])


class PluginListResponse(BaseModel):
    """Response model for plugin listing."""
    plugins: list[dict]
    categories: dict[str, list[str]]
    local_plugins: list[dict] = []


class PluginDetailResponse(BaseModel):
    """Response model for plugin detail."""
    name: str
    hardware: str | None = None
    task: str | None = None
    components: str | None = None
    bind: str | None = None
    params: str | None = None
    pubsub: str | None = None


class PluginLoadResponse(BaseModel):
    """Response model for plugin loading."""
    name: str
    layers: dict[str, str]


@router.get("/plugins", response_model=PluginListResponse)
async def get_plugins():
    """List all available plugins (built-in + local)."""
    try:
        builtin = list_plugins()
        local = list_local_plugins()  # reads plugin_dir_store (env + saved)
        # Categories must cover local plugins too, not just built-ins.
        categories = get_plugin_categories()
        for p in local:
            cat = p["category"]
            if p["name"] not in categories.get(cat, []):
                categories.setdefault(cat, []).append(p["name"])
        return {
            "plugins": builtin + local,
            "categories": categories,
            "local_plugins": local,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/plugins/{name}", response_model=PluginDetailResponse)
async def get_plugin_detail(name: str, layer: str | None = None):
    """Get detailed information about a specific plugin.

    Args:
        name: Plugin name
        layer: Optional specific layer to retrieve (hardware/task/components/bind/params/pubsub)
    """
    try:
        result = get_plugin(name, layer)
        if layer:
            return {"name": result["name"], layer: result["yaml"]}
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/plugins/{name}/load", response_model=PluginLoadResponse)
async def load_plugin_to_workspace(name: str):
    """Load a plugin's layers for merging into the current workspace.

    This returns the YAML content but does NOT automatically merge it.
    The frontend should handle merging based on user confirmation.
    """
    try:
        layers = load_plugin(name)
        return {"name": name, "layers": layers}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/categories")
async def get_categories():
    """Get plugins grouped by category."""
    try:
        return get_plugin_categories()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Local plugin directory management
# ---------------------------------------------------------------------------

class AddDirRequest(BaseModel):
    path: str


@router.get("/dirs")
async def list_dirs():
    """Configured local plugin directories with existence status."""
    return {"dirs": plugin_dir_store.list_dirs()}


@router.post("/dirs")
async def add_dir(req: AddDirRequest):
    """Add a local plugin directory (must be an existing absolute path)."""
    result = plugin_dir_store.add_dir(req.path)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error", "invalid path"))
    return result


@router.delete("/dirs")
async def remove_dir(req: AddDirRequest):
    """Remove a local plugin directory from the list."""
    result = plugin_dir_store.remove_dir(req.path)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "not found"))
    return result


@router.delete("/dirs/all")
async def clear_dirs():
    """Remove all configured local plugin directories."""
    return plugin_dir_store.clear_dirs()