"""Other apps' own volume (Jai Surya): the video player, not the whole laptop.

"Reduce the volume" while YouTube plays used to turn the laptop's master volume down, Jarvis's own voice
with it. With Windows' per-app volume (pycaw: the same as the Volume Mixer), the playing app is turned
down instead and Jarvis stays as loud as it was.

Ducking: while Jarvis listens and answers, every other app that is playing sound goes down to DUCK_TO of its
volume, then back. Jarvis hears the owner over the video, and the owner hears Jarvis. DUCK=off in .env stops it.

Without pycaw (not Windows, not installed) everything here quietly does nothing and the master volume is used.
"""

from __future__ import annotations

import logging
import os
import threading

log = logging.getLogger(__name__)

DUCK_TO = 0.2  # share of each app's own volume while Jarvis listens / talks
ACTIVE = 1  # AudioSessionStateActive: the app is making sound right now


def _com():
    """pycaw's AudioUtilities, with COM started on this thread (asyncio.to_thread runs on worker threads)."""
    try:
        import comtypes
        from pycaw.pycaw import AudioUtilities
    except ImportError:
        return None
    try:
        comtypes.CoInitialize()
    except OSError:
        pass  # already started on this thread
    return AudioUtilities


def _name(session) -> str:
    try:
        return session.Process.name().removesuffix(".exe") if session.Process else ""
    except Exception:
        return ""


def other_sessions(only_playing: bool = True) -> list:
    """Audio sessions of other apps (not Jarvis itself, not Windows' system sounds)."""
    utils = _com()
    if utils is None:
        return []
    me = os.getpid()
    out = []
    try:
        for s in utils.GetAllSessions():
            if not s.Process or s.ProcessId == me:
                continue
            if only_playing and getattr(s, "State", ACTIVE) != ACTIVE:
                continue
            out.append(s)
    except Exception:
        log.debug("couldn't list the audio sessions", exc_info=True)
    return out


current_ducker = None  # the running assistant's Ducker: while it listens, "the video" is what it ducked


def _ducked_change(level_of) -> dict | None:
    """While Jarvis listens, the video is ducked (or paused) and so not 'playing': change the level it goes back to."""
    d = current_ducker
    if d is None or not d.ducked:
        return None
    with d._lock:
        names, levels, at_max = set(), [], True
        for pid, (s, before, _low) in list(d._saved.items()):
            new = min(max(level_of(before), 0.0), 1.0)
            at_max = at_max and before >= FULL and level_of(before) > before
            new_low = new * DUCK_TO
            try:
                s.SimpleAudioVolume.SetMasterVolume(new_low, None)
            except Exception:
                continue
            d._saved[pid] = (s, new, new_low)
            names.add(_name(s))
            levels.append(round(new * 100))
    if not levels:
        return None
    return {"apps": sorted(names - {""}), "volume": max(levels), "at_max": at_max}


FULL = 0.99  # an app at this level or more is at full volume: "louder" can't come from it


# "The video's volume": these apps' own volume, playing or not (Windows doesn't always call a YouTube tab
# "playing", and then "video volume up" turned the laptop up instead, 18 Dec log).
MEDIA_APPS = {"brave", "chrome", "msedge", "firefox", "opera", "vlc", "video.ui", "microsoft.media.player",
              "wmplayer", "spotify", "mpc-hc64", "mpc-hc", "potplayermini64", "mpv"}


def media_sessions() -> list:
    return [s for s in other_sessions(only_playing=False) if _name(s).lower() in MEDIA_APPS]


def _media(level_of) -> dict | None:
    ducked = _ducked_change(level_of)  # paused / ducked for listening: the level it goes back to
    if ducked is not None:
        return ducked
    sessions = media_sessions()
    if not sessions:
        return None
    levels, at_max = [], True
    for s in sessions:
        vol = s.SimpleAudioVolume
        before = vol.GetMasterVolume()
        new = min(max(level_of(before), 0.0), 1.0)
        at_max = at_max and before >= FULL and level_of(before) > before  # louder asked, already at 100%
        vol.SetMasterVolume(new, None)
        levels.append(round(new * 100))
    return {"apps": sorted({_name(s) for s in sessions} - {""}), "volume": max(levels), "at_max": at_max}


def mute_media(mute: bool) -> list[str] | None:
    """Mute or unmute the video / music apps' own sound (the browser, VLC...), not the laptop. None if none is open."""
    sessions = media_sessions()
    if not sessions:
        return None
    for s in sessions:
        s.SimpleAudioVolume.SetMute(1 if mute else 0, None)
    return sorted({_name(s) for s in sessions} - {""})


def change_media(by: int) -> dict | None:
    return _media(lambda now: now + by / 100)


def set_media(level: int) -> dict | None:
    return _media(lambda now: min(max(level, 0), 100) / 100)


def change_playing(by: int) -> dict | None:
    """Turn the apps that are playing up or down by `by` percent of their own volume; None if none is playing.
    {"apps": [...], "volume": new percent (the loudest), "at_max": True when they were all at 100 already}."""
    ducked = _ducked_change(lambda before: before + by / 100)
    if ducked is not None:
        return ducked
    sessions = other_sessions()
    if not sessions:
        return None
    levels, at_max = [], True
    for s in sessions:
        vol = s.SimpleAudioVolume
        now = vol.GetMasterVolume()
        at_max = at_max and now >= 0.999
        new = min(max(now + by / 100, 0.0), 1.0)
        vol.SetMasterVolume(new, None)
        levels.append(round(new * 100))
    return {"apps": sorted({_name(s) for s in sessions} - {""}), "volume": max(levels), "at_max": at_max and by > 0}


def set_playing(level: int) -> dict | None:
    ducked = _ducked_change(lambda before: level / 100)
    if ducked is not None:
        return ducked
    sessions = other_sessions()
    if not sessions:
        return None
    for s in sessions:
        s.SimpleAudioVolume.SetMasterVolume(min(max(level, 0), 100) / 100, None)
    return {"apps": sorted({_name(s) for s in sessions} - {""}), "volume": min(max(level, 0), 100)}


class Ducker:
    """Lowers the other playing apps while Jarvis is busy, and puts each back where it was."""

    def __init__(self, sessions=other_sessions) -> None:
        self.sessions = sessions
        self._saved: dict[int, tuple[object, float, float]] = {}  # pid -> (session, before, what we set)
        self._lock = threading.Lock()

    @property
    def ducked(self) -> bool:
        return bool(self._saved)

    def duck(self) -> None:
        with self._lock:
            if self._saved:
                return
            for s in self.sessions():
                try:
                    before = s.SimpleAudioVolume.GetMasterVolume()
                    low = before * DUCK_TO
                    s.SimpleAudioVolume.SetMasterVolume(low, None)
                    self._saved[s.ProcessId] = (s, before, low)
                except Exception:
                    log.debug("couldn't duck an app", exc_info=True)
            if self._saved:
                log.info("ducked: %s", ", ".join(sorted({_name(s) for s, _, _ in self._saved.values()})))

    def restore(self) -> None:
        with self._lock:
            saved, self._saved = self._saved, {}
        for s, before, low in saved.values():
            try:
                vol = s.SimpleAudioVolume
                if abs(vol.GetMasterVolume() - low) < 0.02:  # the owner didn't change it meanwhile: put it back
                    vol.SetMasterVolume(before, None)
            except Exception:
                log.debug("couldn't restore an app's volume", exc_info=True)


def ducking_enabled() -> bool:
    return os.environ.get("DUCK", "on").strip().lower() not in ("off", "0", "false", "no")


def duck_on_status(on_status, ducker: Ducker | None = None, pauser=None):
    """Wraps the assistant's status callback: listening / answering ducks the other apps (and pauses a playing
    video, app/desktop/media_pause.py), idle puts them back. One worker thread does it in order, always toward
    the latest state, so a quick listen-then-idle can't leave the video quiet or paused."""
    from concurrent.futures import ThreadPoolExecutor

    global current_ducker
    ducker = ducker if ducker is not None else (Ducker() if ducking_enabled() else None)
    current_ducker = ducker
    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="duck")
    want = {"busy": False, "applied": False}

    def apply() -> None:
        if want["busy"] and not want["applied"]:
            want["applied"] = True
            if ducker is not None:
                ducker.duck()  # instant
            if pauser is not None:
                pauser.pause()  # ~0.5 s: Windows' media controls
        elif not want["busy"] and want["applied"]:
            want["applied"] = False
            if ducker is not None:
                ducker.restore()  # volume first, so the video doesn't come back at 20%
            if pauser is not None:
                pauser.resume()

    def status(kind: str, text: str) -> None:
        if kind == "state" and text in ("listening", "responding", "idle", "paused", "muted"):
            busy = text in ("listening", "responding")
            if busy != want["busy"]:
                want["busy"] = busy
                worker.submit(apply)
        if on_status is not None:
            on_status(kind, text)

    def put_back() -> None:
        """Jarvis is stopping: restore the volumes and resume what it paused."""
        want["busy"] = False
        apply()

    status.ducker = ducker
    status.worker = worker
    status.put_back = put_back
    return status
