"""WhatsApp (Jai Surya): send messages through the WhatsApp Desktop app.

There is no WhatsApp API for personal accounts, so this opens the chat with the message
typed in (whatsapp://send) and presses Enter, but only after checking that WhatsApp really
is the window in front. Reading WhatsApp messages aloud isn't possible this way.
"""

from __future__ import annotations

import asyncio
import os
import re
from urllib.parse import urlencode

from app.agents.base import Tool, params
from app.tools._shell import NOT_WINDOWS, is_windows

VK_RETURN = 0x0D
KEYEVENTF_KEYUP = 0x2
LOAD_SECONDS = 4.0  # WhatsApp needs a moment to open the chat


def full_number(phone: str) -> str | None:
    """'+91 98765-43210', '0091...', '919876543210' or an Indian mobile '98765 43210' -> '+919876543210'.
    Anything else without a country code is None (we don't guess other countries)."""
    digits = re.sub(r"[\s\-().]", "", phone)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if re.fullmatch(r"0?[6-9]\d{9}", digits):  # Indian mobile, maybe with a leading 0
        digits = "+91" + digits[-10:]
    elif re.fullmatch(r"91[6-9]\d{9}", digits):
        digits = "+" + digits
    return digits if re.fullmatch(r"\+\d{8,15}", digits) else None


def whatsapp_link(phone: str, text: str = "") -> str | None:
    digits = full_number(phone)
    if digits is None:
        return None
    query = {"phone": digits[1:]}
    if text:
        query["text"] = text
    return "whatsapp://send?" + urlencode(query)


def _open(link: str) -> None:
    os.startfile(link)


def foreground_app() -> str:
    """Executable name of the window in front, e.g. 'WhatsApp.exe' ('' if unknown)."""
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(handle)


def _press_enter() -> None:
    import ctypes

    ctypes.windll.user32.keybd_event(VK_RETURN, 0, 0, 0)
    ctypes.windll.user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)


async def _open_chat(phone: str, text: str) -> dict | None:
    if not is_windows():
        return NOT_WINDOWS
    link = whatsapp_link(phone, text)
    if link is None:
        return {"error": "I need the phone number with country code, e.g. +919876543210."}
    try:
        await asyncio.to_thread(_open, link)
    except OSError:
        return {"error": "WhatsApp Desktop doesn't seem to be installed."}
    return None


async def send_whatsapp(phone: str, text: str) -> dict:
    if not text.strip():
        return {"error": "The message is empty."}
    problem = await _open_chat(phone, text)
    if problem:
        return problem
    await asyncio.sleep(LOAD_SECONDS)
    front = await asyncio.to_thread(foreground_app)
    if "whatsapp" not in front.lower():
        return {"error": "I typed the message in WhatsApp but it wasn't in front, so I didn't send it. "
                         "Press Enter in WhatsApp to send it."}
    await asyncio.to_thread(_press_enter)
    return {"sent_whatsapp_to": phone}


async def open_whatsapp_chat(phone: str) -> dict:
    problem = await _open_chat(phone, "")
    return problem or {"opened_chat_with": phone}


def get_tools() -> list[Tool]:
    phone = {"type": "string", "description": "number with country code, e.g. +919876543210"}
    return [
        Tool("send_whatsapp", "Send a WhatsApp message from the laptop's WhatsApp Desktop app.",
             params(["phone", "text"], phone=phone, text={"type": "string"}), send_whatsapp,
             confirm='Send this WhatsApp to {phone}: "{text}"?', timeout=30),
        Tool("open_whatsapp_chat", "Open someone's WhatsApp chat on the laptop (to read or call them).",
             params(["phone"], phone=phone), open_whatsapp_chat),
    ]
