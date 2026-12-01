"""FastAPI entry point.  Run:  uvicorn app.main:app --reload"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from app.brain.routes import router as brain_router
from app.voice.routes import router as voice_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="AI Personal Assistant")
app.include_router(voice_router, tags=["voice"])
app.include_router(brain_router, tags=["brain"])
# Jai Surya: app.include_router(tools_router)


@app.get("/health")
async def health() -> dict:
    return {"ok": True}
