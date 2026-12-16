"""While Jarvis listens and answers, a playing video is paused, then resumed (Jai Surya).

Words in a video confuse speech recognition far more than music does, even at 20% volume, so videos (a browser,
a video player) are paused; music apps are only ducked (app/desktop/app_volume.py). Windows' media controls
(the ones behind the volume flyout's play/pause) say what is actually playing, so Jarvis only pauses what plays
and only resumes what it paused itself: never starts music that was stopped.

PAUSE_VIDEOS=off in .env keeps everything to ducking.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys

log = logging.getLogger(__name__)

# Media sessions that are music: ducked, never paused (the owner keeps hearing it, quietly).
MUSIC_APPS = ("spotify", "zunemusic", "applemusic", "amazonmusic", "wynk", "gaana", "jiosaavn", "musicbee",
              "foobar", "winamp", "itunes")

_HEAD = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
  $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$M = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control,
      ContentType=WindowsRuntime]
$mgr = Await ($M::RequestAsync()) ($M)
$music = $env:ARG_MUSIC -split "`n" | Where-Object { $_ }
"""
# Pause what plays (not music); print each app paused.
PAUSE = _HEAD + r"""
foreach ($s in $mgr.GetSessions()) {
  $id = [string]$s.SourceAppUserModelId
  if ($s.GetPlaybackInfo().PlaybackStatus -ne 'Playing') { continue }
  if ($music | Where-Object { $id.ToLower().Contains($_) }) { continue }
  if (Await ($s.TryPauseAsync()) ([bool])) { $id }
}
"""
# Resume only the apps named in ARG_IDS, and only if they are still paused.
RESUME = _HEAD + r"""
$ids = $env:ARG_IDS -split "`n" | Where-Object { $_ }
foreach ($s in $mgr.GetSessions()) {
  $id = [string]$s.SourceAppUserModelId
  if ($ids -contains $id -and $s.GetPlaybackInfo().PlaybackStatus -eq 'Paused') {
    if (Await ($s.TryPlayAsync()) ([bool])) { $id }
  }
}
"""
# "Pause it" / "play it" said to Jarvis: a real pause or play (Windows' media controls), never the play/pause
# key, which toggles: with the video already paused for listening, the key started it again.
PAUSE_ANY = _HEAD + r"""
foreach ($s in $mgr.GetSessions()) {
  if ($s.GetPlaybackInfo().PlaybackStatus -eq 'Playing') {
    if (Await ($s.TryPauseAsync()) ([bool])) { $s.SourceAppUserModelId } }
}
"""
PLAY_CURRENT = _HEAD + r"""
$s = $mgr.GetCurrentSession()
if ($s -and $s.GetPlaybackInfo().PlaybackStatus -ne 'Playing') {
  if (Await ($s.TryPlayAsync()) ([bool])) { $s.SourceAppUserModelId }
}
"""
TIMEOUT = 8.0
current = None  # the Pauser of the running assistant, if any: "pause it" / "play it" consult it


def enabled() -> bool:
    return sys.platform == "win32" and os.environ.get("PAUSE_VIDEOS", "on").strip().lower() not in (
        "off", "0", "false", "no")


def _run(script: str, **args: str) -> list[str]:
    env = {**os.environ, "ARG_MUSIC": "\n".join(MUSIC_APPS), **{f"ARG_{k.upper()}": v for k, v in args.items()}}
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                             timeout=TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        log.debug("media controls didn't answer", exc_info=True)
        return []
    if out.returncode != 0:
        log.debug("media controls failed: %s", out.stderr.strip()[:200])
        return []
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


class Pauser:
    """pause() the playing videos; resume() exactly those."""

    def __init__(self, run=_run) -> None:
        global current
        self.run = run
        self.paused: list[str] = []
        current = self

    def keep_paused(self) -> bool:
        """The owner said "pause it" while it's paused for listening: don't resume it afterwards."""
        had, self.paused = bool(self.paused), []
        return had

    def pause(self) -> None:
        if self.paused:
            return
        self.paused = self.run(PAUSE)
        if self.paused:
            log.info("paused while listening: %s", ", ".join(self.paused))

    def resume(self) -> None:
        paused, self.paused = self.paused, []
        if paused:
            self.run(RESUME, ids="\n".join(paused))


def pause_now() -> bool:
    """'Pause the video': it stays paused (already paused for listening: just not resumed later)."""
    if current is not None and current.keep_paused():
        return True
    return bool(_run(PAUSE_ANY)) if sys.platform == "win32" else False


def play_now() -> bool:
    """'Play the video': if it's only paused for listening it plays again when Jarvis is done; else play it."""
    if current is not None and current.paused:
        return True
    return bool(_run(PLAY_CURRENT)) if sys.platform == "win32" else False
