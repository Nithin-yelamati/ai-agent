"""Screen tools (Jai Surya): screenshots. Reading the screen aloud comes later (needs a vision model)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from app.agents.base import Tool, params
from app.tools._shell import home, known_folder


def screenshot_folder() -> Path:
    return (known_folder("pictures") or home()) / "Screenshots"


def _grab(path: Path) -> None:
    from PIL import ImageGrab  # Pillow, from requirements-desktop.txt

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab(all_screens=True).save(path)


async def take_screenshot() -> dict:
    path = screenshot_folder() / f"assistant-{datetime.now():%Y%m%d-%H%M%S}.png"
    try:
        await asyncio.to_thread(_grab, path)
    except ImportError:
        return {"error": "Screenshots need Pillow: pip install -r requirements-desktop.txt"}
    return {"saved": path.name, "folder": str(path.parent), "path": str(path)}


def get_tools() -> list[Tool]:
    return [
        Tool("take_screenshot",
             "Take a screenshot of the whole screen and save it in Pictures/Screenshots.",
             params(), take_screenshot),
    ]
