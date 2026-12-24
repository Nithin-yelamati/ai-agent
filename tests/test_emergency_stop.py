"""The tray's "Stop everything now": Jarvis goes silent at once and nothing of its keeps running or waits for a yes."""

import asyncio
import threading
import types

from app.desktop import __main__ as desktop_main
from app.desktop.assistant import State
from tests.test_desktop import SlowBrain, make, say


class StoppableBrain(SlowBrain):
    def __init__(self) -> None:
        super().__init__()
        self.stopped = []

    def stop_everything(self, call_id: str) -> None:
        self.stopped.append(call_id)


def test_stop_everything_now():
    async def scenario():
        brain = StoppableBrain()
        a, stt, tts, out, store, events = make(brain=brain, beeps=False)
        await a.on_wake()
        await say(stt, "tell me a long story")
        await asyncio.sleep(0.05)
        assert a.state is State.RESPONDING
        spoken = len(tts.spoken)

        controls = types.SimpleNamespace(stop_now=threading.Event(), muted=threading.Event())
        controls.stop_now.set()  # clicked in the tray
        await desktop_main._handle_frame(b"\x00\x00" * 1280, a, None, controls, None)
        assert not controls.stop_now.is_set()  # done once
        assert a.state is State.IDLE and out.stops >= 1
        assert brain.stopped == [a.ctx.call_id]
        assert ("info", "Stopped everything.") in events
        await asyncio.sleep(0.05)
        assert len(tts.spoken) == spoken  # really silent
        await a.close()

    asyncio.run(scenario())


def test_the_brain_forgets_every_question_and_job():
    from app.desktop.offline import OfflineFallbackBrain

    stopped = []
    primary = types.SimpleNamespace(_pending={"laptop": "send hello?"}, stop_background=stopped.append)
    brain = OfflineFallbackBrain(primary, is_online=lambda: True)
    brain._closing["laptop"] = 1.0
    brain.stop_everything("laptop")
    assert primary._pending == {} and brain._closing == {} and stopped == ["laptop"]


def test_the_tray_has_the_button():
    from app.desktop.background import Controls

    controls = Controls()
    assert not controls.stop_now.is_set()
