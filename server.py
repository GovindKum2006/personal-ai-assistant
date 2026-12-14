"""FastAPI ASGI server entry point for JARVIS (Render Cloud & Local Web).

Run locally:
    uvicorn server:app --host 0.0.0.0 --port 8000 --reload
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api import JarvisWebService, create_api_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="J.A.R.V.I.S. Personal AI Assistant API",
        version="2.0.0",
        description="Real-time voice-controlled personal AI backend with Gemini, Backup AI, Local Mode, SQLite memory, and Female TTS.",
    )

    raw_origins = os.getenv("ALLOWED_ORIGINS", "*").strip()
    origins = [o.strip() for o in raw_origins.split(",") if o.strip()] if raw_origins != "*" else ["*"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    service = JarvisWebService()
    app.state.jarvis = service
    app.include_router(create_api_router(service))

    frontend_dir = PROJECT_ROOT / "frontend"
    if frontend_dir.exists():
        @app.get("/", include_in_schema=False)
        def serve_index():
            return FileResponse(frontend_dir / "index.html")

        app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")

    return app


app = create_app()
