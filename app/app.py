"""Stryker UC08 — End-to-end Stock Transfer Order visibility. FastAPI monolith: /api/* + the built React SPA."""
from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from backend import api, lakebase  # noqa: E402

STATIC = HERE / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.getenv("UC08_SKIP_STARTUP") != "1":
        api.start_background()
    yield
    lakebase.close()


app = FastAPI(title="Stryker UC08 STO Visibility", version="1.0.0", lifespan=lifespan)
app.include_router(api.router)


@app.exception_handler(Exception)
async def unhandled(_request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": f"Unexpected error: {type(exc).__name__}"})


if (STATIC / "assets").exists():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    candidate = (STATIC / full_path).resolve()
    if full_path and candidate.is_file() and STATIC.resolve() in candidate.parents:
        return FileResponse(candidate)
    index = STATIC / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse(status_code=503, content={"detail": "Frontend not built"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("DATABRICKS_APP_PORT", "8000")))
