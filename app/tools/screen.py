"""Screen tools (Jai Surya): screenshots, and reading the text on screen.

read_screen uses Windows' built-in OCR (Windows.Media.Ocr, offline, no key), so the agent can
answer "what's on my screen?" or "read this error" from the text.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from datetime import datetime
from pathlib import Path

from app.agents.base import Tool, params
from app.tools._shell import NOT_WINDOWS, WINRT_AWAIT, home, is_windows, known_folder, powershell

MAX_TEXT = 4000
NO_OCR_LANGUAGE = ("Windows has no text-recognition (OCR) language installed. Add one in Settings > "
                   "Time & language > Language & region > English > Language options > Optical "
                   "character recognition.")
NO_SCREEN = "I couldn't capture the screen. Is the laptop locked, or on the sign-in screen?"

OCR = WINRT_AWAIT + r"""
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:ARG_PATH)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) `
  ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) `
  ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { $stream.Dispose(); 'NO_OCR_LANGUAGE'; exit }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()
$result.Lines | ForEach-Object { $_.Text }
"""


def screenshot_folder() -> Path:
    return (known_folder("pictures") or home()) / "Screenshots"


def _grab(path: Path, all_screens: bool = True) -> None:
    from PIL import ImageGrab  # Pillow, from requirements-desktop.txt

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab(all_screens=all_screens).save(path)


async def take_screenshot() -> dict:
    path = screenshot_folder() / f"assistant-{datetime.now():%Y%m%d-%H%M%S}.png"
    try:
        await asyncio.to_thread(_grab, path)
    except ImportError:
        return {"error": "Screenshots need Pillow: pip install -r requirements-desktop.txt"}
    except OSError:  # Pillow's "screen grab failed": locked, sign-in screen, or a secure desktop
        return {"error": NO_SCREEN}
    return {"saved": path.name, "folder": str(path.parent), "path": str(path)}


async def ocr(path: Path) -> list[str]:
    out = await powershell(OCR, timeout=30, path=str(path))
    if out.returncode != 0:
        raise RuntimeError((out.stderr or "OCR failed").strip()[:200])
    lines = [line.strip() for line in out.stdout.splitlines() if line.strip()]
    if lines == ["NO_OCR_LANGUAGE"]:
        raise RuntimeError(NO_OCR_LANGUAGE)
    return lines


async def read_screen() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    fd, name = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    path = Path(name)
    try:
        try:
            await asyncio.to_thread(_grab, path, False)  # main screen: where the user is looking
        except ImportError:
            return {"error": "Reading the screen needs Pillow: pip install -r requirements-desktop.txt"}
        except OSError:
            return {"error": NO_SCREEN}
        try:
            lines = await ocr(path)
        except RuntimeError as exc:
            return {"error": str(exc)}
    finally:
        path.unlink(missing_ok=True)  # the screen may show private things: don't keep it
    text = "\n".join(line.strip() for line in lines if line.strip())
    if not text:
        return {"text": "", "note": "No readable text on the screen."}
    return {"text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT}


def get_tools() -> list[Tool]:
    return [
        Tool("read_screen",
             "Read the text currently on the main screen (OCR), to answer 'what's on my screen?', "
             "'read this error', or to help with what the owner is looking at.",
             params(), read_screen, timeout=40),
        Tool("take_screenshot",
             "Take a screenshot of the whole screen and save it in Pictures/Screenshots.",
             params(), take_screenshot),
    ]
