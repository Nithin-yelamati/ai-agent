"""When Windows' sound system is stuck, Jarvis is deaf and mute: no voice command can repair it (Jai Surya).

19 Dec 15:41: the headset was pulled out and the laptop slept seconds later. Windows still listed the speaker and the
microphone as fine, but no app could play a sound and the microphone gave silence. Jarvis said "ready" and heard
nothing. So this looks every few seconds, asks on the screen ("Repair it now?"), and after a click restarts Windows'
sound services (Windows asks for permission). The tray menu has "Repair sound" too.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

LOOK_EVERY = 15.0  # seconds between looks at the sound system
SURE_AFTER = 2  # looks in a row: a device that is just being plugged in is not stuck

ASK = ("Windows' sound system is stuck: no app can play sound, and I may not hear you.\n\n"
       "Repair it now? Sound in open apps stops for a few seconds, and Windows will ask for your permission.")
DONE = "The sound works again. Say \"hey Jarvis\"."
FAILED = "That didn't repair the sound. Please restart the laptop."
REFUSED = "Permission wasn't given, so I changed nothing. Right-click my icon and choose Repair sound to try again."


def ask_on_screen(text: str = ASK) -> bool:
    """A Yes / No box on top of the other windows. Blocks: call it in a thread."""
    import ctypes

    yes_no, question, topmost, yes = 0x4, 0x20, 0x40000, 6
    return ctypes.windll.user32.MessageBoxW(None, text, "Jarvis", yes_no | question | topmost) == yes


class SoundRepair:
    """Runs beside the assistant in Jarvis mode. `requested`: an Event the tray menu sets."""

    def __init__(self, notify: Callable[[str], None], requested=None, *, state=None, ask=None, repair=None,
                 locked=None) -> None:
        from app.desktop import audio
        from app.tools import _shell, doctor

        self.notify, self.requested = notify, requested
        self.state = state or audio.speaker_state
        self.ask = ask or ask_on_screen
        self.repair = repair or (lambda: doctor.FIXES["speaker_dead"].run({}))
        self.locked = locked or _shell.session_locked
        self._stuck, self._asked = 0, False

    async def look(self) -> None:
        """One look: asks once when the sound has been stuck for a while, and again only after it worked."""
        if self.requested is not None and self.requested.is_set():
            self.requested.clear()
            await self._repair()
            return
        if await asyncio.to_thread(self.state) != "stuck":
            self._stuck, self._asked = 0, False
            return
        self._stuck += 1
        if self._stuck < SURE_AFTER or self._asked or await asyncio.to_thread(self.locked):
            return
        self._asked = True
        log.warning("Windows' sound system is stuck; asking to repair it")
        if await asyncio.to_thread(self.ask):
            await self._repair()

    async def _repair(self) -> None:
        from app.tools import doctor

        result = await self.repair()
        log.info("sound repair: %s", result)
        self.notify({doctor.OK: DONE, doctor.REFUSED: REFUSED}.get(result, FAILED))

    async def watch(self) -> None:
        while True:
            try:
                await self.look()
            except Exception:
                log.exception("looking after the sound failed")
            for _ in range(max(1, int(LOOK_EVERY))):  # the tray's click is answered within a second
                await asyncio.sleep(LOOK_EVERY / max(1, int(LOOK_EVERY)))
                if self.requested is not None and self.requested.is_set():
                    break
