"""FastAPI entry point.  Run:  uvicorn app.main:app --reload"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from app.voice.routes import router as voice_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="AI Personal Assistant")
app.include_router(voice_router, tags=["voice"])
# Hemanth: app.include_router(brain_router) / Jai Surya: app.include_router(tools_router)


@app.get("/health")
async def health() -> dict:
    return {"ok": True}
