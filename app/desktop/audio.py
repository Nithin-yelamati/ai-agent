"""Microphone and speaker I/O via sounddevice (PortAudio; works on Windows, macOS, Linux).

Imported lazily so the server and CI never need audio libraries.
"""

from __future__ import annotations

import array
import asyncio
import logging
import queue
import threading
import time
from collections import deque

from app.desktop.assistant import MIC_SAMPLE_RATE

log = logging.getLogger(__name__)

FRAME_SAMPLES = 1280  # 80 ms at 16 kHz: what openWakeWord expects, fine for Deepgram

# (time.monotonic(), loudest sample) of the last ~10 s of mic frames, for "Jarvis, check yourself".
_levels: deque[tuple[float, int]] = deque(maxlen=125)
LEVEL_WINDOW = 10.0


CURRENT_MIC: dict = {"name": ""}  # the microphone open now (Live mode: a headset may talk over Jarvis)

def mic_stats() -> dict | None:
    """How the microphone has sounded lately, or None if no microphone has been opened."""
    if not _levels:
        return None
    now = time.monotonic()
    recent = [peak for at, peak in list(_levels) if now - at <= LEVEL_WINDOW]
    return {"seconds_since_sound": round(now - _levels[-1][0], 1), "loudest": max(recent, default=0)}


def default_input_name() -> str | None:
    """The default recording device's name (from the list PortAudio already read)."""
    try:
        import sounddevice as sd

        return str(sd.query_devices(kind="input")["name"])
    except Exception:
        return None


def list_devices() -> str:
    import sounddevice as sd

    return str(sd.query_devices())


class NoMicrophone(RuntimeError):
    """No microphone to listen with: none plugged in, or Windows has no default recording device."""


def mic_available(device: int | str | None = None, *, refresh: bool = False) -> bool:
    """True if `device` (None = the default recording device) can be used as a microphone.

    PortAudio reads the device list only once, so refresh=True re-reads it to notice a headset
    that was connected since. Only refresh while no audio stream is open: it closes them all.
    """
    import sounddevice as sd

    if refresh:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            log.debug("re-reading audio devices failed", exc_info=True)
    try:
        sd.query_devices(device, kind="input")  # the default input is -1 when there is none
        return True
    except (sd.PortAudioError, ValueError):
        return False


# Windows audio stream categories (AUDIO_STREAM_CATEGORY). "speech" asks Windows for its speech-recognition
# processing on the microphone (echo cancellation / noise suppression where the driver has them) without the
# "communications" ducking of other apps. Some mics give near-silence in the default mode and only work in a
# processing mode: this laptop's AMD microphone array gave peaks of 2 (of 32767) by default, 7000+ as "speech".
MIC_MODES = {"speech": 9, "communications": 3, "normal": 0}


def mic_mode() -> str:
    import os

    mode = os.environ.get("MIC_MODE", "speech").strip().lower()
    return mode if mode in MIC_MODES else "speech"


def wasapi_input(device: int | str | None = None, sd=None) -> int | None:
    """The WASAPI twin of `device` (None = the default recording device): same microphone, opened through
    WASAPI so a stream category can be set. None if there isn't one (not Windows, no WASAPI)."""
    try:
        if sd is None:
            import sounddevice as sd
        wasapi = next(i for i, api in enumerate(sd.query_hostapis()) if "WASAPI" in api["name"])
        info = sd.query_devices(device, kind="input")
    except Exception:  # no WASAPI, no default mic, an older sounddevice: open it the plain way
        return None
    if info["hostapi"] == wasapi:
        return info["index"]
    name = info["name"].strip()  # MME cuts names at 31 characters: match the start
    for i, d in enumerate(sd.query_devices()):
        if d["hostapi"] == wasapi and d["max_input_channels"] > 0 and d["name"].startswith(name):
            return i
    return None


def _open_stream(sd, device, callback):
    """The mic stream: through WASAPI in MIC_MODE when possible, else as before."""
    mode = mic_mode()
    if mode != "normal":
        twin = wasapi_input(device, sd)
        if twin is not None:
            settings = sd.WasapiSettings(auto_convert=True)  # Windows converts to 16 kHz mono for us
            settings._streaminfo.streamCategory = MIC_MODES[mode]
            try:
                stream = sd.RawInputStream(samplerate=MIC_SAMPLE_RATE, blocksize=FRAME_SAMPLES, channels=1,
                                           dtype="int16", device=twin, extra_settings=settings, callback=callback)
                CURRENT_MIC["name"] = sd.query_devices(twin)["name"]
                log.info("microphone: %s (WASAPI, %s mode)", CURRENT_MIC["name"], mode)
                return stream
            except Exception:
                log.warning("microphone: %s mode didn't open; using the plain one", mode, exc_info=True)
    return sd.RawInputStream(samplerate=MIC_SAMPLE_RATE, blocksize=FRAME_SAMPLES, channels=1, dtype="int16",
                             device=device, callback=callback)


class MicInput:
    """Pushes 80 ms frames of 16 kHz mono PCM into an asyncio.Queue."""

    def __init__(self, loop: asyncio.AbstractEventLoop, device: int | str | None = None) -> None:
        import sounddevice as sd

        if not mic_available(device):
            raise NoMicrophone(f"microphone {device!r} not found" if device is not None else "no microphone found")
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=200)  # ~16 s
        self.dropped = 0
        self._loop = loop
        self._stream = _open_stream(sd, device, self._callback)

    def start(self) -> None:
        self._stream.start()

    def close(self) -> None:
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            log.debug("closing mic failed", exc_info=True)

    def _callback(self, indata, frames, time_info, status) -> None:  # PortAudio thread
        if status:
            log.debug("mic status: %s", status)
        frame = bytes(indata)
        samples = array.array("h", frame)
        _levels.append((time.monotonic(), max(map(abs, samples), default=0)))
        try:
            self._loop.call_soon_threadsafe(self._put, frame)
        except RuntimeError:  # the event loop already closed (Jarvis restarting): a last frame, drop it
            pass

    def _put(self, frame: bytes) -> None:  # event-loop thread
        if self.queue.full():  # never block the audio thread; drop the oldest frame
            try:
                self.queue.get_nowait()
                self.dropped += 1
            except asyncio.QueueEmpty:
                pass
        self.queue.put_nowait(frame)


class SpeakerOutput:
    """Plays 16-bit mono PCM from a background thread.

    play() only queues audio and returns at once, so the next sentence can be
    synthesised while this one plays. stop() cuts playback within ~50 ms.
    """

    def __init__(
        self, sample_rate: int, device: int | str | None = None, *, stream=None, chunk_ms: int = 50
    ) -> None:
        if stream is None:
            import sounddevice as sd

            stream = sd.RawOutputStream(samplerate=sample_rate, channels=1, dtype="int16", device=device)
            stream.start()
        self.sample_rate = sample_rate
        self._stream = stream
        latency = getattr(stream, "latency", 0.0) or 0.0
        if isinstance(latency, (tuple, list)):
            latency = latency[-1]
        self.tail_seconds = float(latency) + 0.15  # device buffer + room echo
        self._chunk_bytes = max(2, int(sample_rate * chunk_ms / 1000) * 2)
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._gen = 0
        self._pending = 0
        self._carry = b""  # half a sample left over from an odd-sized chunk
        self.broken = False  # the device went away (headset unplugged): the voice loop starts the audio again
        self._thread = threading.Thread(target=self._run, name="speaker", daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        return self._pending > 0

    def play(self, pcm: bytes) -> None:
        data = self._carry + pcm
        if len(data) % 2:
            self._carry, data = data[-1:], data[:-1]
        else:
            self._carry = b""
        if not data:
            return
        with self._lock:
            self._pending += 1
            gen = self._gen
        self._queue.put((gen, data))

    def stop(self) -> None:
        with self._lock:
            self._gen += 1
            self._pending = 0
            self._carry = b""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    async def drain(self) -> None:
        while self._pending > 0:
            await asyncio.sleep(0.02)

    def close(self) -> None:
        self.stop()
        self._queue.put(None)
        self._thread.join(timeout=1)
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            log.debug("closing speaker failed", exc_info=True)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            gen, data = item
            for i in range(0, len(data), self._chunk_bytes):
                if gen != self._gen or self.broken:
                    break
                try:
                    self._stream.write(data[i : i + self._chunk_bytes])
                except Exception as exc:
                    log.warning("the speaker stopped working (%s)", str(exc).splitlines()[0][:160] if str(exc)
                                else type(exc).__name__)
                    self.broken = True
                    break
            with self._lock:
                if gen == self._gen and self._pending > 0:
                    self._pending -= 1


class NullOutput:
    """No speaker (text mode without TTS keys)."""

    tail_seconds = 0.0

    def __init__(self, sample_rate: int = 24000) -> None:
        self.sample_rate = sample_rate

    def play(self, pcm: bytes) -> None:
        pass

    async def drain(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass


def speaker_works() -> bool | None:
    """Can Windows play on its default speaker? None: can't tell."""
    state = speaker_state()
    return None if state is None else state == "ok"


def speaker_state() -> str | None:
    """"ok", "none" (no speaker at all) or "stuck" (there is one, but no app can use it); None: can't tell. Asks for
    its sound format; nothing is played.

    19 Dec 15:41: the headset was pulled out and the laptop slept seconds later. After that the speaker was listed as
    fine, but no app could open it, and Jarvis stopped with an error again and again."""
    try:
        from comtypes import CLSCTX_ALL, CoInitialize, COMError
        from pycaw.pycaw import AudioUtilities, IAudioClient
    except ImportError:
        return None
    try:
        CoInitialize()
        device = AudioUtilities.GetSpeakers()
        if device is None:
            return "none"
    except Exception:
        return "none"  # Windows has no default speaker
    try:
        client = getattr(device, "_dev", device).Activate(IAudioClient._iid_, CLSCTX_ALL, None)
        return "ok" if client.QueryInterface(IAudioClient).GetMixFormat() else "stuck"
    except (COMError, OSError, ValueError):
        return "stuck"
    except Exception:
        log.debug("couldn't ask about the speaker", exc_info=True)
        return None


class NoSpeaker(NullOutput):
    """No speaker can be opened: Jarvis listens on and shows its answers. When Windows can play again this turns
    `broken`, and the voice loop starts the audio again, with sound."""

    def __init__(self, sample_rate: int = 24000, every: float = 10.0, works=None) -> None:
        super().__init__(sample_rate)
        self.broken = False
        self._every, self._works = every, works or speaker_works
        self._closed = threading.Event()
        threading.Thread(target=self._watch, name="speaker-back", daemon=True).start()

    def _watch(self) -> None:
        if self._works():  # Windows can, only we couldn't: no hurry, or we'd restart every few seconds
            self._closed.wait(self._every * 6)
        while not self._closed.wait(self._every):
            if self._works():
                self.broken = True
                return

    def close(self) -> None:
        self._closed.set()


def open_speaker(sample_rate: int, device: int | str | None = None):
    """The speaker; opened another way if the usual one fails; NoSpeaker if none does."""
    try:
        return SpeakerOutput(sample_rate, device)
    except Exception as exc:
        log.warning("the speaker didn't open (%s); trying another way", str(exc).splitlines()[0][:160])
    try:
        import sounddevice as sd

        wasapi = next(api for api in sd.query_hostapis() if "WASAPI" in api["name"])
        stream = sd.RawOutputStream(samplerate=sample_rate, channels=1, dtype="int16",
                                    device=wasapi["default_output_device"],
                                    extra_settings=sd.WasapiSettings(auto_convert=True))
        stream.start()
        log.info("the speaker opened through WASAPI")
        return SpeakerOutput(sample_rate, stream=stream)
    except Exception as exc:
        log.warning("no speaker can be opened (%s): listening without sound until one works",
                    (str(exc).splitlines() or [type(exc).__name__])[0][:160])
        return NoSpeaker(sample_rate)


class NullTTS:
    async def stream(self, text: str, language: str):
        return
        yield b""  # pragma: no cover  (makes this an async generator)
