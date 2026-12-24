"""Jarvis's keys kept in Windows Credential Manager instead of a text file (Jai Surya; master prompt phase 17).

Credential Manager is where Windows keeps saved passwords: only this Windows user can read them, and they aren't
in any file in the project folder that could be copied, shared or pushed by mistake. Each key is one "generic
credential" named Jarvis/<NAME> (Control Panel > Credential Manager > Windows Credentials shows them).

    save("GEMINI_API_KEY", "...")      load("GEMINI_API_KEY")      delete("GEMINI_API_KEY")
    load_into_env()                    at start: every saved key becomes an environment variable, unless .env or
                                       the environment already has that name (those win, as before)

Not on Windows: nothing is saved here (setup writes .env instead) and load() finds nothing.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys

log = logging.getLogger(__name__)

PREFIX = "Jarvis/"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
NAMES = ("GEMINI_API_KEY", "GROQ_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY", "TELEGRAM_BOT_TOKEN",
         "TELEGRAM_CHAT_ID", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "CEREBRAS_API_KEY",
         "MISTRAL_API_KEY", "OPENROUTER_API_KEY", "XAI_API_KEY", "GEMINI_BACKUP_KEYS")


def available() -> bool:
    return sys.platform == "win32"


if available():
    from ctypes import wintypes

    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    def _advapi():
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredFree.argtypes = [ctypes.c_void_p]
        return api


def save(name: str, value: str) -> bool:
    if not available() or not value:
        return False
    blob = value.encode("utf-16-le")
    cred = _CREDENTIAL()
    cred.Type, cred.TargetName, cred.Persist = CRED_TYPE_GENERIC, PREFIX + name, CRED_PERSIST_LOCAL_MACHINE
    cred.UserName = "Jarvis"
    cred.CredentialBlobSize = len(blob)
    cred.CredentialBlob = ctypes.cast(ctypes.create_string_buffer(blob, len(blob)), ctypes.POINTER(ctypes.c_char))
    ok = bool(_advapi().CredWriteW(ctypes.byref(cred), 0))
    if not ok:
        log.warning("couldn't save %s in Credential Manager (error %s)", name, ctypes.get_last_error())
    return ok


def load(name: str) -> str | None:
    if not available():
        return None
    api, found = _advapi(), ctypes.POINTER(_CREDENTIAL)()
    if not api.CredReadW(PREFIX + name, CRED_TYPE_GENERIC, 0, ctypes.byref(found)):
        return None
    try:
        size = found.contents.CredentialBlobSize
        return ctypes.string_at(found.contents.CredentialBlob, size).decode("utf-16-le") if size else ""
    finally:
        api.CredFree(found)


def delete(name: str) -> bool:
    return available() and bool(_advapi().CredDeleteW(PREFIX + name, CRED_TYPE_GENERIC, 0))


def load_into_env(names=NAMES, environ=None) -> list[str]:
    """The saved keys, as environment variables, where none is set yet. Returns the names it set (never values)."""
    environ = os.environ if environ is None else environ
    loaded = []
    for name in names:
        if (environ.get(name) or "").strip():
            continue
        try:
            value = load(name)
        except OSError:
            log.debug("Credential Manager couldn't be read for %s", name, exc_info=True)
            continue
        if value:
            environ[name] = value
            loaded.append(name)
    if loaded:
        log.info("keys from Windows Credential Manager: %s", ", ".join(loaded))
    return loaded
