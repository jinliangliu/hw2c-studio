"""HW2C Studio (hw2c-studio) FastAPI backend entry point.

Start: cd backend && uvicorn app:app --reload --port 8000
"""

import sys
from contextlib import asynccontextmanager

from paths import get_hw2c_root

# Ensure hw2c sibling project is importable
_HW2C_ROOT = get_hw2c_root()
if _HW2C_ROOT.exists() and str(_HW2C_ROOT) not in sys.path:
    sys.path.insert(0, str(_HW2C_ROOT))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routes.parse import router as parse_router
from routes.generate import router as generate_router
from routes.assistant import router as assistant_router
from routes.marketplace import router as marketplace_router
from routes import debug as debug_routes
from routes.build import router as build_router
from routes.importer import router as import_router
from routes.eda import router as eda_router
from routes.workspaces import router as workspaces_router
from services.engine_health_service import get_engine_health


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Release hardware resources owned by the backend on shutdown."""
    yield
    # Debug sessions hold a pyOCD child process; never leave one behind.
    await debug_routes.shutdown_sessions()


app = FastAPI(
    title="HW2C Studio",
    description="Web UI for hw2c — parse EDA netlist/BOM, preview hardware model, built-in assistant Luigi",
    version="0.1.0",
    lifespan=lifespan,
)

# Allow frontend dev server (Vite default) to call backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(parse_router)
app.include_router(generate_router)
app.include_router(assistant_router)
app.include_router(marketplace_router)
app.include_router(debug_routes.router)
app.include_router(build_router)
app.include_router(import_router)
app.include_router(eda_router)
app.include_router(workspaces_router)


@app.get("/api/health")
async def health():
    """Health check endpoint with engine status."""
    engine_health = get_engine_health()
    return {
        "status": "ok",
        "service": "hw2c-studio",
        "engine": engine_health,
    }


def main():
    """Entry point for python -m or uvicorn."""
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
