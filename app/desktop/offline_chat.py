"""Jarvis talks a little with no online AI: Gemma 3 1B on the laptop, in English, Telugu and Hindi (Jai Surya).

Only for words that aren't a command, when there is no internet or every online AI is at its limit. It only talks: it
has no tools, requests to do something never reach it, and a reply that claims or offers to do something is dropped.
(Compared on 30 chat turns with Qwen3 0.6B, 19 Dec 2026: that one was faster, but its Telugu and Hindi were nonsense.)

The model (806 MB) and llama.cpp's own small server (28 MB zip) are downloaded once, in the background, into
<data dir>/models, and checked against their known checksums. The server runs hidden, only on this laptop, with a key;
it is started when first needed (~2 s), uses about 1 GB of memory, and stops after 5 quiet minutes.
OFFLINE_CHAT=off switches it off. Gemma is used under Google's Gemma terms (ai.google.dev/gemma/terms).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

MODEL_URL = ("https://huggingface.co/ggml-org/gemma-3-1b-it-GGUF/resolve/f9c28bcd85737ffc5aef028638d3341d49869c27/"
             "gemma-3-1b-it-Q4_K_M.gguf")
MODEL_SHA = "8ccc5cd1f1b3602548715ae25a66ed73fd5dc68a210412eea643eb20eb75a135"
RUNTIME_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13494/llama-b13494-bin-win-cpu-x64.zip"
RUNTIME_SHA = "60d3182c9ef369847771545e47a28904823e3309ca5c36044f1ab503c00acf9f"
RUNTIME = "llama-b13494"
# Not needed to serve one model: other programs of the same zip.
_SKIP = re.compile(r"\.exe$(?<!llama-server\.exe)|"
                   r"(?:bench|cli|completion|fit-params|perplexity|quantize|imatrix|tts)-impl\.dll$", re.IGNORECASE)
STOP_AFTER = 300.0  # quiet seconds before the memory is given back
START_WITHIN = 20.0
REPLY_WITHIN = 12.0
MAX_TOKENS = 70
PROMPT = ("You are Jarvis, {owner}'s friendly male voice assistant on a laptop. There is no online AI right now. "
          "Reply only in {language}, in one or two short spoken sentences. No lists, no emojis, no translations. "
          "You can only talk now: never say you did something or offer to do it. If you don't know, say so.")


def enabled() -> bool:
    return os.environ.get("OFFLINE_CHAT", "on").strip().lower() not in ("off", "0", "false", "no")


def folder() -> Path:
    from app.tools._shell import data_dir

    return Path(data_dir()) / "models"


def model_file() -> Path:
    return folder() / "gemma-3-1b-it-Q4_K_M.gguf"


def server_file() -> Path:
    return folder() / RUNTIME / "llama-server.exe"


def ready() -> bool:
    return model_file().exists() and server_file().exists()


# ---- the one-time download ---------------------------------------------------------------------------------

_downloading = threading.Lock()


def _fetch(url: str, to: Path, sha: str) -> None:
    """The whole file with the right checksum, or nothing."""
    part, digest = to.with_name(to.name + ".part"), hashlib.sha256()
    with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:  # noqa: S310 (our own fixed https URLs)
        while block := r.read(1 << 20):
            digest.update(block)
            f.write(block)
    if digest.hexdigest() != sha:
        part.unlink(missing_ok=True)
        raise ValueError(f"{to.name}: the download isn't the expected file")
    part.replace(to)


def _unpack(archive: Path, to: Path) -> None:
    import shutil
    import zipfile

    new = to.with_name(to.name + ".part")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            name = Path(info.filename).name  # flat: never a path from inside the zip
            if name and not info.is_dir() and not _SKIP.search(name):
                (new / name).write_bytes(z.read(info))
    shutil.rmtree(to, ignore_errors=True)
    new.replace(to)


def download() -> bool:
    if not _downloading.acquire(blocking=False):
        return False
    try:
        folder().mkdir(parents=True, exist_ok=True)
        if not server_file().exists():
            archive = folder() / "llama.zip"
            _fetch(RUNTIME_URL, archive, RUNTIME_SHA)
            _unpack(archive, folder() / RUNTIME)
            archive.unlink(missing_ok=True)
        if not model_file().exists():
            log.info("offline chat: downloading its model (806 MB, once)")
            _fetch(MODEL_URL, model_file(), MODEL_SHA)
        log.info("offline chat: ready")
        return True
    except Exception as exc:
        log.warning("offline chat: couldn't download it (%s); will try at the next start", exc)
        return False
    finally:
        _downloading.release()


def download_in_background() -> None:
    import sys

    if enabled() and sys.platform == "win32" and not ready():
        threading.Thread(target=download, name="offline-chat-download", daemon=True).start()


# ---- the server --------------------------------------------------------------------------------------------

def _dies_with_us(process: subprocess.Popen):
    """Windows ends the server when Jarvis ends, however that happens (a job object closed with its last handle)."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wintypes.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD),
                    ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("sizes", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k.CreateJobObjectW(None, None)
    info = Extended()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            and k.AssignProcessToJobObject(job, int(process._handle))):
        log.warning("offline chat: couldn't tie the server to Jarvis (%s)", ctypes.get_last_error())
    return job  # kept open on purpose


class Server:
    """llama-server with the model: started when first asked, stopped when quiet."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._job = None
        self._timer: threading.Timer | None = None
        self.url, self.key = "", ""

    def _start(self) -> None:
        if self._process is not None and self._process.poll() is None:
            return
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url, self.key = f"http://127.0.0.1:{port}", secrets.token_hex(16)
        started = time.monotonic()
        threads = str(min(4, os.cpu_count() or 4))
        self._process = subprocess.Popen(
            [str(server_file()), "-m", str(model_file()), "-c", "2048", "-np", "1", "-t", threads,
             "--host", "127.0.0.1", "--port", str(port), "--jinja", "--no-webui"],
            env={**os.environ, "LLAMA_API_KEY": self.key}, cwd=server_file().parent,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._job = _dies_with_us(self._process)
        while time.monotonic() - started < START_WITHIN:
            if self._process.poll() is not None:
                raise RuntimeError(f"the model server stopped ({self._process.returncode})")
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=1) as r:  # noqa: S310 (this laptop)
                    if r.status == 200:
                        log.info("offline chat: loaded in %.1f s", time.monotonic() - started)
                        return
            except OSError:
                time.sleep(0.05)
        self._end()
        raise TimeoutError("the model took too long to load")

    def _stop_later(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(STOP_AFTER, self.stop)
        self._timer.daemon = True
        self._timer.start()

    def warm(self) -> None:
        with self._lock:
            try:
                self._start()
            except Exception as exc:
                log.warning("offline chat: the model didn't load (%s)", exc)
                return
            self._stop_later()

    def ask(self, system: str, text: str) -> str:
        with self._lock:
            self._start()
            body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": text[:500]}],
                    "max_tokens": MAX_TOKENS, "temperature": 0.4, "top_p": 0.9}
            request = urllib.request.Request(  # noqa: S310 (this laptop)
                self.url + "/v1/chat/completions", json.dumps(body).encode(),
                {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=REPLY_WITHIN) as r:  # noqa: S310
                    return json.loads(r.read())["choices"][0]["message"].get("content") or ""
            finally:
                self._stop_later()

    def _end(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            log.info("offline chat: unloaded")

    def stop(self) -> None:
        with self._lock:
            self._end()


SERVER = Server()


# ---- what may be said --------------------------------------------------------------------------------------

_LETTERS = {"te": re.compile(r"[\u0C00-\u0C7F]"), "hi": re.compile(r"[\u0900-\u097F]")}
_OFFERS = re.compile(
    r"\b(?:i(?:'ll| will| can| could)|let me|shall i|should i|would you like me to)\s+(?:\w+\s+)?"
    r"(?:send|open|call|play|set|delete|search|find|start|turn|message|do that|do it)\b"
    r"|भेज (?:सकता|दूँ|दूं|देता|रहा)|खोल (?:सकता|दूँ|दूं|देता)|चला (?:सकता|दूँ|देता)"
    r"|పంపగల|పంపుతా|పంపిస్తా|తెరుస్తా|ఓపెన్ చేస్తా|ప్లే చేస్తా", re.IGNORECASE)
_TELUGU_DEEDS = re.compile(r"(?:చేశ|చేస|పెట్ట|తెరిచ|పంప|పెంచ|తగ్గించ|ఆప|మూస|వెతిక)ాను")


# Words of requests that aren't in the other lists. Better one "I can't do that now" too many than a made-up "done".
_REQUEST = re.compile(
    r"\b(?:switch\w*|swap|tabs?|window|desktop|minimi[sz]e|maximi[sz]e|restore|snap|check|diagnos\w*|run|scan|test|fix|repair|restart|"  # noqa: E501
    r"reboot|shut|lock|sleep|connect|disconnect|download|upload|install|uninstall|update|save|write|read|note|remind\w*|alarm|timer|"  # noqa: E501
    r"message|whatsapp|mail|email|find|look|book|order|buy|pay|post|comment|like|share|follow|subscribe|scroll|zoom|go to|"  # noqa: E501
    r"go back|next|previous|screenshot|brightness|bluetooth|wi-?fi|settings?|folder|file|app|song|video|music|stop|cancel|clear|add|"  # noqa: E501
    r"make|create|get me|bring|give me|put|use|change|enable|disable|do (?:it|that|this))\b"
    r"|మార్చ|వెళ్|స్క్రోల్|స్కాన్|చెక్|రాయి|చదువు|ఆపు|గుర్తు|టాబ్|ట్యాబ్|విండో|ఫోల్డర్|ఫైల్|కాల్|మెసేజ్|బ్లూటూత్|వైఫై|సెట్టింగ్"  # noqa: E501
    r"|बदल|जाओ|स्क्रॉल|चेक|लिख|पढ़|पढ|रोक|याद दिला|टैब|विंडो|फोल्डर|फाइल|कॉल|मैसेज|ब्लूटूथ|वाईफाई|सेटिंग|दिखाओ|लाओ", re.IGNORECASE)  # noqa: E501


def asks_to_act(text: str) -> bool:
    """A request to do something (which this can't): it gets the plain "I can't do that now" instead of chat."""
    from app.agents.coordinator import _ASKS_TO_ACT
    from app.desktop import command_checks, offline, whatsapp_local
    from app.desktop.command_args import plain

    return bool(_REQUEST.search(plain(text)) or _ASKS_TO_ACT.search(text)
                or command_checks.why_not_the_brain(plain(text)) or whatsapp_local.parse(text)
                or offline.understands(text))


def spoken(reply: str, language: str) -> str | None:
    """The reply as it may be said aloud, or None: the first two sentences, no emojis, in the right letters."""
    from app.agents.honesty import claims, straight

    reply = straight(reply)
    text = re.sub(r"\([^)]*\)|[*_#`]|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", " ", reply)
    text = " ".join(text.split())
    if not text:
        return None
    whole = re.findall(r"[^.!?।]+[.!?।]+", text)
    text = " ".join(s.strip() for s in whole[:2]) if whole else text[:200]
    letters = _LETTERS.get(language[:2])
    if letters is not None and not letters.search(text):
        return None
    # (claims takes any Telugu "I ...": here "అర్థమవుతున్నాను", "I understand", is an answer, not a claim)
    if _TELUGU_DEEDS.search(text) or claims(re.sub(r"[\u0C00-\u0C7F]+", " ", text)) or _OFFERS.search(text):
        log.info("offline chat: %r not said (it claims or offers to do something)", text[:80])
        return None
    return text


def warm() -> None:
    """Load the model in the background: no AI can be reached, so talk may follow."""
    if enabled() and ready():
        threading.Thread(target=SERVER.warm, name="offline-chat-warm", daemon=True).start()


async def reply(text: str, language: str, owner: str = "", ask=None) -> str | None:
    """A short answer to say, or None (off, not downloaded, a request to act, or nothing sensible came back)."""
    if not enabled() or not text.strip() or asks_to_act(text) or (ask is None and not ready()):
        return None
    from app.agents.coordinator import LANGUAGE_NAMES

    system = PROMPT.format(owner=owner or "the owner", language=LANGUAGE_NAMES.get(language, "English"))
    started = time.monotonic()
    try:
        got = await asyncio.to_thread(ask or SERVER.ask, system, text)
    except Exception as exc:
        log.warning("offline chat failed: %s", str(exc)[:160] or type(exc).__name__)
        return None
    log.info("offline chat: answered in %.1f s", time.monotonic() - started)
    return spoken(got, language)
