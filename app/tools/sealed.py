"""Files only this Windows account can read (Jai Surya): memories, contacts, routines, notes, reminders,
the form profile, the Google sign-in and the activity log.

Windows DPAPI encrypts with a key tied to the owner's Windows sign-in, so another account on the laptop,
or someone who copies the files off it, gets unreadable text. Nothing to set up and no password to keep:
Windows unlocks it when the owner signs in. (If the Windows password is reset by an administrator
instead of changed by the owner, Windows can't unlock these files any more.)

A sealed text is one line: "JARVIS-DPAPI-1:" + base64. Plain JSON from before still reads, and is sealed
the next time it is saved. notify.ps1 (reminders at their time) opens them the same way.
On other systems nothing is sealed.
"""

from __future__ import annotations

import base64
import sys

PREFIX = "JARVIS-DPAPI-1:"
ENTROPY = b"ai-agent/jarvis"  # also in notify.ps1: another app's DPAPI data can't be passed off as ours


class Unreadable(ValueError):
    """Sealed by another Windows account (or damaged): it can't be opened here."""


def enabled() -> bool:
    return sys.platform == "win32"


def _blob(data: bytes):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    return Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer, Blob


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes

    blob_in, _keep1, blob_type = _blob(data)
    entropy, _keep2, _ = _blob(ENTROPY)
    out = blob_type()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    ui_forbidden = 0x1
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None, ui_forbidden, ctypes.byref(out))
    if not ok:
        raise Unreadable(f"Windows couldn't {'seal' if protect else 'open'} it (error {ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def seal(text: str) -> str:
    if not enabled():
        return text
    return PREFIX + base64.b64encode(_dpapi(text.encode("utf-8"), protect=True)).decode("ascii")


def is_sealed(text: str) -> bool:
    return text.startswith(PREFIX)


def unseal(text: str) -> str:
    """The plain text: sealed or not (files from before sealing read as they are)."""
    if not is_sealed(text):
        return text
    if not enabled():
        raise Unreadable("this file was sealed on Windows")
    try:
        raw = base64.b64decode(text[len(PREFIX):].strip(), validate=True)
    except ValueError as exc:
        raise Unreadable("damaged") from exc
    return _dpapi(raw, protect=False).decode("utf-8")


# Jarvis's own files in the data folder. (Not google_client_secret.json: Google's library reads it as it is.)
OWN_FILES = ("memory.json", "routines.json", "notes.json", "reminders.json", "profile.json", "applied_jobs.json",
             "telegram.json", "browser_profiles.json", "google_token.json", "heard_words.json")
ACTIVITY_LOG = "activity.jsonl"


def seal_existing(folder) -> list[str]:
    """Seal the files written before sealing existed (each is sealed anyway on its next save; this does it
    now, and covers the activity log's old lines). Returns the names sealed. Safe to run at every start."""
    import os
    from pathlib import Path

    if not enabled():
        return []
    done = []
    for name in (*OWN_FILES, ACTIVITY_LOG):
        path = Path(folder) / name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if name == ACTIVITY_LOG:
            lines = text.splitlines()
            if all(is_sealed(line) for line in lines if line.strip()):
                continue
            new = "".join(f"{line if is_sealed(line) else seal(line)}\n" for line in lines if line.strip())
        else:
            if is_sealed(text.strip()) or not text.strip():
                continue
            new = seal(text)
        tmp = path.with_name(path.name + ".sealing")
        tmp.write_text(new, encoding="utf-8")
        os.replace(tmp, path)
        done.append(name)
    return done
