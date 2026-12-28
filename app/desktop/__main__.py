"""Command line entry point:  python -m app.desktop --help"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import threading
import time

from app.brain import load_brain
from app.config import Settings, get_settings
from app.desktop.assistant import AssistantOptions, LocalAssistant, State
from app.voice.languages import LANGUAGES, get_language

log = logging.getLogger(__name__)

# LOCAL_LANGUAGE=auto (the default): Deepgram "multi" hears all of these, even mixed in one sentence.
AUTO_LANGUAGES = ["en-IN", "te-IN", "hi-IN"]

log = logging.getLogger("app.desktop")

MODES = ("wake", "push", "always", "text")

# Words speech-to-text gets wrong unless told about them. Contacts are added from memory.
COMMON_KEYTERMS = [
    "VS Code", "Visual Studio Code", "Chrome", "WhatsApp", "YouTube", "Spotify", "Notepad",
    "File Explorer", "Gmail", "Telegram", "Instagram", "Jarvis", "Brave", "Edge", "Firefox",
    "goodbye", "bye", "mail", "email", "inbox", "open", "Naukri", "LinkedIn",
]


def static_keyterms(settings: Settings) -> list[str]:
    """The owner's own words (LOCAL_KEYTERMS), then the common ones; misheard.hint_words() puts the commands between."""
    extra = [t.strip() for t in settings.local_keyterms.split(",") if t.strip()]
    return list(dict.fromkeys([settings.owner_name, *extra, *COMMON_KEYTERMS]))


def _unwrap(brain):
    """The real brain inside OfflineFallbackBrain (.primary) / RoutingBrain (.main)."""
    for _ in range(5):
        inner = vars(brain).get("primary") or vars(brain).get("main") if hasattr(brain, "__dict__") else None
        if inner is None:
            return brain
        brain = inner
    return brain


def start_routines(brain) -> bool:
    """Run saved routines ("every night at 10 ...") while the laptop app is open.

    Safe with the server also running: each routine run is claimed once in Firestore.
    """
    brain = _unwrap(brain)
    if not hasattr(brain, "start_routines"):
        return False
    try:
        brain.start_routines()
        return True
    except Exception as exc:  # routines are a bonus: never stop the assistant from starting
        print(f"(Routines not started: {exc})")
        return False


async def stop_routines(brain) -> None:
    scheduler = getattr(_unwrap(brain), "scheduler", None)
    if scheduler is not None:
        try:
            await scheduler.stop()
        except Exception:
            log.debug("reminder scheduler failed to stop cleanly", exc_info=True)


def contact_keyterm_source(brain):
    """Contact names (and nicknames) from the brain's memory, if it has one (CoordinatorBrain)."""
    memory = getattr(brain, "memory", None)
    user_id = getattr(brain, "user_id", None)
    store = getattr(memory, "store", None)
    if store is None or user_id is None:
        return None

    async def load() -> list[str]:
        contacts = await store.list_contacts(user_id)
        from app.tools.whatsapp import known_chats, remember_names

        remember_names(contacts)
        names = [n for c in contacts for n in c.names() if n]
        return list(dict.fromkeys([*names, *known_chats()[-30:]]))  # "Nithin home" was heard as "meeting home"

    return load


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m app.desktop", description="Talk to your assistant.")
    p.add_argument("--mode", choices=MODES, default="wake",
                   help="wake: say the wake word | push: press Enter then speak | "
                        "always: always listening (costs more) | text: type instead of speaking")
    p.add_argument("--language", choices=[*sorted(LANGUAGES), "auto"],
                   help="defaults to LOCAL_LANGUAGE; auto = English/Telugu/Hindi, answers in the one you speak")
    p.add_argument("--input-device", help="mic name or number (see --list-devices)")
    p.add_argument("--output-device", help="speaker name or number (see --list-devices)")
    p.add_argument("--list-devices", action="store_true", help="show audio devices and exit")
    p.add_argument("--no-beep", action="store_true", help="no beeps when it starts/stops listening")
    p.add_argument("--silent", action="store_true", help="text mode: print replies without speaking")
    p.add_argument("--widget", action="store_true",
                   help="show a small always-on-top window with what it heard and is doing")
    p.add_argument("--no-offline", action="store_true",
                   help="don't fall back to basic offline commands when the AI service is unreachable")
    p.add_argument("--background", action="store_true",
                   help="Jarvis mode: run quietly with a tray icon, log to a file, retry until the mic and "
                        "internet are ready (used by: python -m app.desktop.autostart install)")
    # "restart Jarvis": the new copy waits for the old one to close
    p.add_argument("--after-restart", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    if args.background:
        args.mode = "wake"
    return args


def _device(value: str | None):
    if value is None:
        return None
    return int(value) if value.isdigit() else value


class Printer:
    """Console status lines."""

    def __init__(self, mode: str, wake_word: str) -> None:
        self.mode = mode
        self.wake_phrase = wake_word.replace("_", " ").split("/")[-1].removesuffix(".onnx")

    def __call__(self, kind: str, text: str) -> None:
        if kind == "state":
            if text == State.IDLE.value:
                hint = {
                    "wake": f"say '{self.wake_phrase}'",
                    "push": "press Enter and speak",
                    "text": "type a message",
                }.get(self.mode, "")
                if hint:
                    print(f"\n[ready] {hint}")
            elif text == State.LISTENING.value and self.mode != "text":
                print("[listening...]")
        elif kind == "user":
            print(f"You: {text}")
        elif kind == "assistant":
            print(f"Assistant: {text}")
        elif kind == "error":
            print(f"ERROR: {text}")
        elif kind == "info":
            print(f"({text})")


def _missing_keys(settings: Settings, need_stt: bool, need_tts: bool) -> list[str]:
    missing = []
    if need_stt and not settings.deepgram_api_key:
        missing.append("DEEPGRAM_API_KEY")
    if need_tts and not settings.elevenlabs_api_key:
        missing.append("ELEVENLABS_API_KEY")
    if need_tts and not settings.elevenlabs_voice_id:
        missing.append("ELEVENLABS_VOICE_ID")
    return missing


async def _make_store(settings: Settings, session_id: str, language: str):
    if not settings.use_firestore:
        return None
    try:
        from app.db.call_store import CallRecord, FirestoreCallStore
        from app.db.firebase import get_firestore

        store = FirestoreCallStore(get_firestore(settings))
        await store.create_call(CallRecord(
            call_id=session_id, direction="local", to_number="local", from_number="local",
            language=language, mode="local", status="active",
        ))
        return store
    except Exception as exc:
        print(f"(Firestore unavailable, not saving history: {exc})")
        return None


_call_server_task: asyncio.Task | None = None


def start_call_server(settings: Settings) -> bool:
    """Phone calls (app/desktop/call_server.py): only when Twilio is set up, in the background so
    "hey Jarvis" isn't delayed, and only once even if the assistant loop restarts."""
    global _call_server_task
    from app.desktop import call_server

    if _call_server_task is not None or not call_server.wanted(settings):
        return False
    _call_server_task = asyncio.ensure_future(call_server.start_once(settings))
    return True


_telegram_task: asyncio.Task | None = None


def start_telegram_bot(settings: Settings, brain) -> bool:
    """Answer the owner's Telegram texts and voice notes from inside Jarvis (issue #44), so a Telegram
    "call Hemanth..." uses Jarvis's call tunnel. Once, in the background; TELEGRAM_BOT=off turns it off."""
    global _telegram_task
    import os

    from app.tools import telegram

    if _telegram_task is not None or os.environ.get("TELEGRAM_BOT", "on").strip().lower() in {"off", "false", "0"}:
        return False
    if not (telegram.token() and telegram.chat_id()):
        return False
    from app.tools.telegram_voice import brain_handle_text, serve

    _telegram_task = asyncio.ensure_future(serve(settings, brain_handle_text(brain)))
    return True


async def stop_call_server() -> None:
    from app.desktop import call_server

    if call_server._running is not None:
        await call_server._running.stop()


async def run(args: argparse.Namespace, settings: Settings, controls=None, extra_status=None) -> int:
    chosen = (args.language or settings.local_language or "auto").strip()
    auto = chosen.lower() == "auto"  # understand English, Telugu and Hindi; answer in the one spoken
    lang = get_language(settings.default_language if auto else chosen)
    # LANGUAGE_SWITCH=word (the default): one language until the owner says "switch to Telugu" (remembered);
    # =auto: each sentence is answered in the language it was heard in.
    by_word = auto and os.environ.get("LANGUAGE_SWITCH", "word").strip().lower() != "auto"
    language_store = None
    if by_word:
        from app.tools._shell import JsonStore

        language_store = JsonStore("voice_language.json", {"language": ""})
        saved = (language_store.load() or {}).get("language", "")
        if saved in AUTO_LANGUAGES:
            lang = get_language(saved)
    voice_in = args.mode != "text"
    voice_out = not args.silent
    stt_language = settings.local_stt_language or (
        ("en-IN" if by_word and lang.code == "en-IN" else "multi") if auto else lang.stt_code)

    missing = _missing_keys(settings, need_stt=voice_in, need_tts=voice_out)
    if missing:
        print("Missing in .env: " + ", ".join(missing))
        print("Tip: try  python -m app.desktop --mode text --silent  (no keys needed)")
        return 1
    if voice_in and not stt_language:
        print(f"No streaming speech-to-text is configured for {lang.code} yet.")
        print("Set LOCAL_STT_LANGUAGE in .env to a Deepgram language code that supports it, "
              "or use --language en-IN / hi-IN.")
        return 1

    # The wake word model loads alongside the rest of the start: right after login it is the slowest part
    # (~15 s while the disk is busy), and nothing else needs it until listening begins.
    # (run_in_executor starts the thread now; to_thread would wait for the event loop's next turn, after all of it)
    wake = (asyncio.get_running_loop().run_in_executor(None, load_wake_detector, settings)
            if args.mode == "wake" else None)
    if wake is not None:
        wake.add_done_callback(lambda t: t.cancelled() or t.exception())  # a failed start: no "never retrieved"

    from app.desktop.audio import NullOutput, NullTTS

    brain = load_brain(settings)
    from app.desktop import offline_brain

    if offline_brain.enabled():  # simple commands on the laptop: offline, and when Gemini struggles
        brain = offline_brain.LocalFirst(brain)
        offline_brain.offline_chat.download_in_background()  # once: the model that chats when no AI can be reached
    start_routines(brain)
    start_call_server(settings)
    if not args.no_offline:
        from app.desktop.offline import OfflineFallbackBrain

        brain = OfflineFallbackBrain(brain)
    from app.desktop import phone_companion

    phone_companion.register(getattr(controls, "stop_now", None))  # /laptop, /last, /today, /stop on the phone
    start_telegram_bot(settings, brain)
    if voice_out:
        from app.desktop.audio import NoSpeaker, open_speaker
        from app.voice.tts import ElevenLabsTTS, tts_models_by_language

        rate = settings.local_tts_sample_rate
        output = open_speaker(rate, _device(args.output_device))
        tts = ElevenLabsTTS(settings.elevenlabs_api_key, settings.elevenlabs_voice_id,
                            settings.elevenlabs_model, output_format=f"pcm_{rate}",
                            models_by_language=tts_models_by_language(settings))
        from app.voice.free_voice import with_free_voice

        tts = with_free_voice(tts, rate)  # keeps talking when ElevenLabs credits run out
        silent = isinstance(output, NoSpeaker)
        if silent:
            tts = NullTTS()  # nobody would hear it: the answers are shown (run_background's status)
        if extra_status is not None:
            extra_status("speaker", "none" if silent else "ok")
    else:
        output, tts = NullOutput(), NullTTS()

    stt = None
    if voice_in:
        from app.voice.stt import DeepgramSTT

        stt = DeepgramSTT(settings.deepgram_api_key)
        from app.voice.offline_stt import with_offline_stt

        stt = with_offline_stt(stt)  # Vosk on the laptop when Deepgram can't be reached (if installed)

    text_mode = args.mode == "text"
    options = AssistantOptions(
        stt_language=stt_language or "en",
        stt_model=settings.local_stt_model or ("nova-3" if auto else lang.stt_model) or "nova-3",
        auto_languages=AUTO_LANGUAGES if auto else [],
        switch_by_word=by_word,
        on_language_chosen=(lambda code: language_store.save({"language": code})) if language_store else None,
        followup_seconds=0 if text_mode else settings.local_followup_seconds,
        barge_in=settings.local_barge_in,
        continuous=args.mode == "always",
        beeps=not (args.no_beep or text_mode),
        keyterms=static_keyterms(settings),
    )
    printer = Printer(args.mode, settings.wake_word)
    if args.mode == "wake":
        options.wake_phrases = [printer.wake_phrase]
    on_status = printer
    if extra_status is not None:
        from app.desktop.widget import tee

        on_status = tee(printer, extra_status)
    from app.desktop.widget import widget_setting

    show_widget = args.widget or (args.background and voice_in and widget_setting() != "off")
    if show_widget:
        from app.desktop.widget import Widget, tee

        # Jarvis mode: shown only while it listens / answers (the tray icon is often hidden), unless WIDGET=on
        widget = Widget(auto_hide=args.background and not args.widget and widget_setting() == "auto").start()
        if widget.available:
            on_status = tee(on_status, widget)
        else:
            print("(The widget needs a desktop with tkinter; continuing without it.)")
    from app.desktop import app_volume, media_pause

    if voice_in and (app_volume.ducking_enabled() or media_pause.enabled()):
        # while Jarvis listens and answers: music goes down, a video pauses; then both come back
        on_status = app_volume.duck_on_status(on_status,
                                              pauser=media_pause.Pauser() if media_pause.enabled() else None)
    assistant = LocalAssistant(brain=brain, stt=stt, tts=tts, output=output, language=lang,
                               options=options, on_status=on_status,
                               keyterm_source=contact_keyterm_source(brain) if voice_in else None)
    assistant.store = await _make_store(settings, assistant.ctx.call_id, lang.code)
    from app.desktop import live_laptop

    if voice_in and live_laptop.enabled() and settings.gemini_api_key:  # VOICE_ENGINE=live: natural conversation
        import os as _os

        connector = live_laptop.LaptopLiveConnector(settings.gemini_api_key, settings.gemini_live_model,
                                                    voice=_os.environ.get("LIVE_VOICE", "").strip())
        assistant.live = live_laptop.LaptopLive(assistant, connector, owner=settings.owner_name)
        log.info("voice: Gemini Live for conversations (%s)", settings.gemini_live_model)
    from app.desktop import panel

    try:  # Jarvis's own window (tray: Open Jarvis); the voice works the same without it
        await panel.PANEL.attach(assistant, brain, controls)
    except Exception:
        log.exception("the Jarvis window couldn't start")
    real_brain = _unwrap(brain)
    if hasattr(real_brain, "announce"):
        # slow requests finish in the background and are announced when done ("On it, sir"); when the owner
        # is away from the laptop (locked, or idle 5 min) the result also goes to their phone
        from app.desktop.away import also_to_phone

        announce = also_to_phone(assistant.announce)
        if hasattr(brain, "offline_announce"):  # "the AI is down" for a background request: do it offline if we can
            announce = brain.offline_announce(announce)
        real_brain.announce = announce
        from app.tools import diagnostics

        diagnostics.ANNOUNCE["say"] = announce  # "the virus scan is done: nothing found"
    watching = None
    from app.desktop import watchers

    if watchers.enabled() and hasattr(real_brain, "announce") and real_brain.announce is not None:
        # battery low, a download finished: said without being asked (and sent to the phone when away)
        watching = asyncio.ensure_future(watchers.watch(real_brain.announce))
    from app.desktop import resources

    measuring = asyncio.ensure_future(resources.watch()) if resources.enabled() else None
    if settings.learn_from_conversations and hasattr(real_brain, "memory") and hasattr(real_brain, "llm"):
        from app.brain.learning import learn_safely

        # after each conversation, save what's worth remembering about the owner (GAIA #5)
        assistant.on_conversation_end = lambda turns: learn_safely(turns, real_brain, settings.owner_name)

    print(f"AI assistant ({lang.code}, mode: {args.mode}). Ctrl+C to quit.")
    mic = None
    try:
        # load the wake word first: "ready" (and the green tray icon) must mean it can hear you
        detector = await wake if wake is not None else None
        await assistant.start()
        asyncio.get_running_loop().call_later(WARM_UP_AFTER, warm_up, real_brain)
        if text_mode:
            await _text_loop(assistant)
        else:
            mic = await _voice_loop(assistant, args, settings, controls, detector)
    finally:
        if watching is not None:
            watching.cancel()
        if measuring is not None:
            measuring.cancel()
        put_back = getattr(on_status, "put_back", None)
        if put_back is not None:  # never leave the video quiet or paused when Jarvis stops
            await asyncio.to_thread(put_back)
        await assistant.close()
        if mic is not None:
            mic.close()
        output.close()
        await stop_routines(brain)
    return 0


WARM_UP_AFTER = 1.0  # seconds after "ready"


def warm_up(brain) -> None:
    """Build the brain's tools and word lists now (~0.3 s), not while the owner waits for the first command."""
    try:
        getattr(brain, "coordinator", None)
        from app.desktop.offline_commands import understand

        understand("warm up")
    except Exception:
        log.debug("warming up failed", exc_info=True)


async def _text_loop(assistant: LocalAssistant) -> None:
    while True:
        try:
            line = await asyncio.to_thread(input, "> ")
        except EOFError:
            return
        if line.strip().lower() in {"exit", "quit"}:
            return
        await assistant.handle_text(line)


def load_wake_detector(settings: Settings):
    """Loads (and on the very first run downloads) the offline wake-word model."""
    from app.desktop.voice_training import resolve_verifier
    from app.desktop.wakeword import OpenWakeWordDetector

    print("Loading wake word model...")
    return OpenWakeWordDetector(settings.wake_word, settings.wake_threshold,
                                verifier=resolve_verifier(settings.wake_verifier),
                                verifier_threshold=settings.wake_verifier_threshold)


async def _voice_loop(assistant: LocalAssistant, args: argparse.Namespace, settings: Settings, controls=None,
                      detector=None):
    from app.desktop.audio import MicInput

    loop = asyncio.get_running_loop()
    mic = MicInput(loop, _device(args.input_device))

    if args.mode == "wake" and detector is None:
        detector = load_wake_detector(settings)
    elif args.mode == "push":
        def keyboard() -> None:  # Enter = talk
            while True:
                try:
                    input()
                except EOFError:
                    return
                loop.call_soon_threadsafe(lambda: asyncio.ensure_future(assistant.on_wake()))

        threading.Thread(target=keyboard, name="push-to-talk", daemon=True).start()

    talk = None
    from app.desktop import talk_key

    if args.mode in ("wake", "push") and talk_key.setting():
        # Ctrl+Alt+J (TALK_KEY) does what "hey Jarvis" does, from any app: for a room too loud for the wake word
        talk = talk_key.TalkKey(talk_key.setting(),
                                lambda: loop.call_soon_threadsafe(lambda: asyncio.ensure_future(assistant.on_wake())))
        talk.start()
    stop_key = None
    if controls is not None and getattr(controls, "stop_now", None) is not None and talk_key.stop_setting():
        # Ctrl+Alt+S (STOP_KEY): the emergency stop from any window, without finding the tray icon
        stop_key = talk_key.TalkKey(talk_key.stop_setting(), controls.stop_now.set, hotkey_id=2).start()

    mic.start()
    if args.mode == "always":
        await assistant.on_wake()

    try:
        while True:
            frame = await next_frame(mic)
            if getattr(getattr(assistant, "output", None), "broken", False):
                log.warning("restarting the audio with the speaker that's there now")
                raise SpeakerStopped("the speaker stopped working")
            await _handle_frame(frame, assistant, args, controls, detector)
    finally:
        for key in (talk, stop_key):
            if key is not None:
                key.stop()
        mic.close()


class MicStopped(RuntimeError):
    """The microphone sent nothing for MIC_SILENT_LIMIT seconds (sleep, a headset gone): start again."""


class SpeakerStopped(MicStopped):
    """The speaker's device is gone (18 Dec: every reply was silent until Jarvis was restarted by hand): start the
    audio again with the speaker that's there now, like a lost microphone."""


# A working mic sends a frame every 80 ms, even in a silent room. Nothing for this long means the audio device
# is gone (laptop woke from sleep, Bluetooth headset dropped): Jarvis would wait forever, deaf. Instead it
# raises MicStopped, and Jarvis mode starts the assistant again with the microphone that's there now.
MIC_SILENT_LIMIT = 15.0


async def next_frame(mic, limit: float | None = None) -> bytes:
    try:
        return await asyncio.wait_for(mic.queue.get(), limit or MIC_SILENT_LIMIT)
    except TimeoutError:
        log.warning("the microphone sent nothing for %.0f s; restarting it", limit or MIC_SILENT_LIMIT)
        raise MicStopped("the microphone stopped sending sound") from None


# "stop listening for 20 minutes": muted until this time.monotonic() deadline (0 = no pause).
# "shown": the widget / tray already say "Paused" since the assistant last went idle.
_paused = {"until": 0.0, "shown": False}


def _apply_pause(controls, status=None, idle: bool = True) -> bool:
    """Start a pause the offline brain asked for, end one that ran out; True while paused. status (the
    assistant's on_status) hears "paused" / "idle", so the widget and the tray icon show it."""
    import datetime as dt
    import time

    from app.desktop import offline

    say = status or (lambda kind, text: None)
    now = time.monotonic()
    minutes = offline.take_pause_request()
    if minutes > 0:
        _paused["until"], _paused["shown"] = now + minutes * 60, False
        if controls is not None:
            controls.muted.set()
        say("info", f"Not listening until {(dt.datetime.now() + dt.timedelta(minutes=minutes)):%H:%M}")
    if not _paused["until"]:
        return False
    if controls is not None and not controls.muted.is_set():
        _paused["until"] = 0.0  # unmuted from the tray: the pause is over
        say("state", "idle")
        return False
    if now >= _paused["until"]:
        _paused["until"] = 0.0
        if controls is not None:
            controls.muted.clear()
        log.info("Listening again after the pause")
        say("state", "idle")
        return False
    if not idle:
        _paused["shown"] = False  # still answering; it goes idle (and says "Ready") after
    elif not _paused["shown"]:
        _paused["shown"] = True
        say("state", "paused")
    return True


async def _handle_frame(frame: bytes, assistant: LocalAssistant, args: argparse.Namespace, controls, detector):
    stop = getattr(controls, "stop_now", None)
    if stop is not None and stop.is_set():  # the tray's emergency stop: checked with every bit of sound (~80 ms)
        stop.clear()
        await assistant.emergency_stop()
        return
    idle = assistant.state is State.IDLE
    paused = _apply_pause(controls, getattr(assistant, "_on_status", None), idle)
    if idle and (paused or (controls is not None and controls.muted.is_set())):
        return  # muted from the tray or paused by voice: ignore the wake word
    if detector is not None and assistant.state is not State.LISTENING:
        if await asyncio.to_thread(detector.process, frame):
            await assistant.on_wake(getattr(detector, "said_after", None) or [])
            return
    await assistant.on_audio(frame)


MIC_POLL_SECONDS = 3


async def _mic_ready(device) -> bool:
    """Re-reads the audio devices (a headset may have come or gone) and says if there's a mic to use."""
    try:
        from app.desktop.audio import mic_available

        return await asyncio.to_thread(mic_available, device, refresh=True)
    except Exception:  # no audio library here: let run() find out
        log.debug("checking for a microphone failed", exc_info=True)
        return True


async def _wait_for_mic(device, controls, on_missing=None) -> None:
    """Returns once a microphone can be used (or Quit was clicked). on_missing runs once if there's none yet.

    Call it only while no audio stream is open: re-reading the device list closes them."""
    told = False
    while not controls.quit_requested.is_set():
        if await _mic_ready(device):
            if told:
                log.info("Microphone found; starting")
            return
        if not told:
            told = True
            if on_missing is not None:
                on_missing()
        await asyncio.sleep(MIC_POLL_SECONDS)


async def run_background(args: argparse.Namespace, settings: Settings, log_file) -> int:
    """Jarvis mode: tray icon + keep the assistant running, restarting it if it stops."""
    import time

    from app.desktop.audio import NoMicrophone
    from app.desktop.background import Controls, Tray, retry_delay

    controls = Controls()
    tray = Tray(controls, log_file).start()
    loop = asyncio.get_running_loop()
    current: dict[str, asyncio.Task] = {}

    def request_quit() -> None:
        def cancel() -> None:
            for task in current.values():
                task.cancel()
        loop.call_soon_threadsafe(cancel)

    controls.on_quit = request_quit
    from app.tools import jarvis_self

    jarvis_self.QUIT_HOOK["quit"] = controls.quit  # "quit Jarvis" by voice (asked first)
    jarvis_self.RESTART_HOOK["start"] = jarvis_self.start_again  # "restart Jarvis"
    greeted = False

    silent = False

    def status(kind: str, text: str) -> None:
        nonlocal greeted, silent
        tray.on_status(kind, text)
        if kind == "speaker":
            if text == "none" and not silent:
                tray.notify("Windows can't use the speaker. I show my answers here. To fix it, right-click my icon and "
                            "choose Repair sound.")
            elif text == "ok" and silent:
                tray.notify("The speaker works again.")
            silent = text == "none"
        elif kind == "assistant" and silent:
            tray.notify(text[:250])
        if kind == "state" and text == State.IDLE.value and not greeted:
            greeted = True
            tray.notify('Ready. Say "hey Jarvis".')

    def no_mic() -> None:
        log.warning("No microphone found; waiting for one to be plugged in or connected")
        tray.set_state("error")
        tray.notify("No microphone found. Plug in or connect a headset and Jarvis will start.")

    from app.desktop.sound_repair import SoundRepair

    repairing = asyncio.ensure_future(SoundRepair(tray.notify, controls.repair_sound).watch())
    device = _device(args.input_device)
    attempt = 0
    try:
        while not controls.quit_requested.is_set():
            attempt += 1
            if attempt > 1:
                # a restart: Windows may have renumbered its audio devices since (a headset plugged in or
                # gone), and the old list would point at a device that isn't there. Re-read it first.
                current["run"] = asyncio.ensure_future(_wait_for_mic(device, controls, no_mic))
                try:
                    await current["run"]
                except asyncio.CancelledError:
                    break
                if controls.quit_requested.is_set():
                    break
            started = time.monotonic()
            current["run"] = asyncio.ensure_future(run(args, settings, controls=controls, extra_status=status))
            try:
                code = await current["run"]
            except asyncio.CancelledError:
                break
            except NoMicrophone:
                attempt = 1  # the next round waits for a mic (and says so), with no extra delay
                continue
            except MicStopped:  # already logged; not a crash: start again with the mic that's there now
                tray.set_state("starting")
            except Exception:
                log.exception("Jarvis stopped with an error; restarting soon")
                tray.set_state("error")
            else:
                if code != 0:  # missing keys / setup problem: retrying won't help
                    tray.set_state("error")
                    tray.notify("Jarvis needs setup: right-click the icon and open the log.")
                    current["run"] = asyncio.ensure_future(asyncio.to_thread(controls.quit_requested.wait))
                    try:
                        await current["run"]
                    except asyncio.CancelledError:
                        pass
                    break
            if time.monotonic() - started > 300:
                attempt = 1  # it ran fine for a while: retry quickly again
            current["run"] = asyncio.ensure_future(asyncio.sleep(retry_delay(attempt)))
            try:
                await current["run"]
            except asyncio.CancelledError:
                break
    finally:
        repairing.cancel()
        tray.stop()
        await stop_call_server()  # also closes the Cloudflare tunnel
    log.info("Jarvis stopped")
    return 0


def _seal_existing_files() -> None:
    """Files from before sealing: only this Windows account can read them from now on (app/tools/sealed.py)."""
    try:
        from app.tools import sealed
        from app.tools._shell import data_dir

        done = sealed.seal_existing(data_dir())
        if done:
            log.info("Sealed for this Windows account only: %s", ", ".join(done))
    except Exception:
        log.warning("couldn't seal the existing files; they are sealed when next saved", exc_info=True)


RESTART_WAIT = 60.0  # seconds a restarted Jarvis waits for the old one to close


def _acquire(lock, wait: float, sleep=time.sleep) -> bool:
    """The one-copy lock; after "restart Jarvis", tried again until the old copy has let go of it."""
    deadline = time.monotonic() + wait
    while not lock.acquire():
        if time.monotonic() >= deadline:
            return False
        sleep(0.5)
    return True


def main_background(args: argparse.Namespace) -> int:
    from app.desktop.background import SingleInstance, setup_logging

    log_file = setup_logging(verbose=args.verbose)
    lock = SingleInstance()
    if not _acquire(lock, RESTART_WAIT if args.after_restart else 0):
        log.info("Jarvis is already running; exiting")
        return 0
    log.info("Jarvis starting (background)")
    _seal_existing_files()
    try:
        return asyncio.run(run_background(args, get_settings(), log_file))
    except KeyboardInterrupt:
        return 0
    finally:
        lock.release()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    from app.desktop import secrets_store

    secrets_store.load_into_env()  # keys kept by setup in Windows Credential Manager (.env still wins)
    if args.background:
        return main_background(args)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:  # Telugu/Hindi text on older Windows consoles must not crash the app
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    if args.list_devices:
        from app.desktop.audio import list_devices

        print(list_devices())
        return 0
    try:
        return asyncio.run(run(args, get_settings()))
    except KeyboardInterrupt:
        print("\nBye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())
