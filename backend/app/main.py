from __future__ import annotations

import os
from pathlib import Path

from app.core.environment import load_local_environment

load_local_environment()

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router

is_development = os.getenv("APP_ENV", "development").casefold() == "development"
app = FastAPI(
    title="Seekr API",
    version="0.1.0",
    docs_url="/docs" if is_development else None,
    redoc_url="/redoc" if is_development else None,
)
app.include_router(api_router)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


_frontend_directory = Path(__file__).resolve().parents[2] / "frontend"
app.mount(
    "/",
    StaticFiles(directory=_frontend_directory, html=True),
    name="frontend",
)
