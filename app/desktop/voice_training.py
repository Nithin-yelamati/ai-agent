"""Wake word trained on our own voices (GAIA plan item 9, Nithin).

The stock "hey jarvis" model hears everyone. A *custom verifier* (an openWakeWord feature) is a small
second check trained from a few clips of our own voices: after the normal model hears "hey jarvis",
the verifier decides whether it was one of us. Fewer false wake-ups (TV, other people), better for
our accents. It trains on the laptop in about a minute; no Colab needed.

1. Each person records (about 5 minutes, any laptop with the project):
       python -m app.desktop.voice_training record --speaker nithin
   12 x "Hey Jarvis" (2 s each) + 6 x normal speech (5 s) + 2 x room noise (5 s), with prompts.
   Clips go to <data dir>/wake_voices/<speaker>/. Friends can record on their laptop and send
   that folder: copy it into the same place on the main laptop.
2. Train on the main laptop:
       python -m app.desktop.voice_training train
   Saves <data dir>/wake_verifier.pkl. Restart Jarvis: it uses the verifier automatically
   (WAKE_VERIFIER=auto). WAKE_VERIFIER=off goes back to the stock model.

Before training, `check` finds silent, quiet or distorted clips; `pack` / `import` move a friend's
clips between laptops as one zip; `export` makes a dataset for a full custom model on Colab
(app/desktop/wake_kit.py, docs/WAKE_WORD.md).

Trade-off: the verifier only answers voices it was trained on, so everyone who should be able to
wake Jarvis must record. A person it misses: record more clips, retrain; or lower
WAKE_VERIFIER_THRESHOLD.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import time
import wave
from collections.abc import Callable
from pathlib import Path

from app.tools._shell import data_dir

log = logging.getLogger(__name__)

RATE = 16000
POSITIVE_SECONDS = 2.0
NEGATIVE_SECONDS = 5.0
VERIFIER_FILE = "wake_verifier.pkl"

POSITIVE_PROMPTS = [
    "normally", "normally", "a bit faster", "a bit slower", "softly", "a bit louder",
    "from an arm's length away", "turned slightly away from the laptop", "like you're tired",
    "like you're in a hurry", "normally again", "your usual way",
]
NEGATIVE_PROMPTS = [
    "Read aloud: 'Open YouTube and play some music, then set an alarm for six thirty.'",
    "Say anything in Telugu for 5 seconds (e.g. 'ఈరోజు వాతావరణం ఎలా ఉంది, నాకు చెప్పు').",
    "Say similar-sounding words: 'hey Travis, hey service, hey Charles, Jarvis is late, hey there'.",
    "Talk about your day for 5 seconds.",
    "Read aloud: 'What's on my calendar tomorrow? Remind me to call Amma at nine.'",
    "Say anything in Hindi or English for 5 seconds.",
]
BACKGROUND_PROMPTS = [
    "Stay quiet: we record the room as it is (fan, traffic...).",
    "Stay quiet again, or turn on what usually plays (TV, music) at low volume.",
]

Recorder = Callable[[float], bytes]  # seconds -> 16 kHz mono int16 PCM


def voices_dir() -> Path:
    path = data_dir() / "wake_voices"
    path.mkdir(parents=True, exist_ok=True)
    return path


def verifier_path() -> Path:
    return data_dir() / VERIFIER_FILE


def clean_speaker(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", name.strip().lower()).strip("_")
    if not slug:
        raise ValueError("Give a speaker name, e.g. --speaker nithin")
    return slug


def write_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


def mic_recorder(device=None) -> Recorder:
    def record(seconds: float) -> bytes:
        import sounddevice as sd

        audio = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16", device=device)
        sd.wait()
        return audio.tobytes()

    return record


def plan() -> list[tuple[str, str, float]]:
    """(kind, prompt, seconds) for one speaker's session."""
    return ([("positive", f'Say "Hey Jarvis" {p}.', POSITIVE_SECONDS) for p in POSITIVE_PROMPTS]
            + [("negative", p, NEGATIVE_SECONDS) for p in NEGATIVE_PROMPTS]
            + [("negative", p, NEGATIVE_SECONDS) for p in BACKGROUND_PROMPTS])


def record_session(speaker: str, recorder: Recorder, ask: Callable[[str], str] = input,
                   say: Callable[[str], None] = print, countdown: float = 0.5) -> dict[str, int]:
    """Walk one person through the prompts; Enter records, r + Enter redoes the last clip, q quits."""
    folder = voices_dir() / clean_speaker(speaker)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    saved = {"positive": 0, "negative": 0}
    steps = plan()
    i = 0
    say(f"Recording for '{speaker}'. Sit where you usually sit. {len(steps)} short clips.")
    while i < len(steps):
        kind, prompt, seconds = steps[i]
        answer = ask(f"\n[{i + 1}/{len(steps)}] {prompt}\n  Press Enter, then speak ({seconds:.0f} s). ").strip()
        if answer.lower() == "q":
            break
        if answer.lower() == "r" and i > 0:
            i -= 1
            kind_back = steps[i][0]
            saved[kind_back] = max(0, saved[kind_back] - 1)
            say("  Redoing the previous clip.")
            continue
        time.sleep(countdown)  # time to start talking after pressing Enter
        say("  Recording...")
        pcm = recorder(seconds)
        write_wav(folder / kind / f"{stamp}-{i + 1:02d}.wav", pcm)
        saved[kind] += 1
        say("  Saved.")
        i += 1
    say(f"\nDone: {saved['positive']} 'Hey Jarvis' clips and {saved['negative']} other clips in {folder}")
    return saved


def collect(root: Path | None = None) -> tuple[list[str], list[str], list[str]]:
    """All speakers' clips: (positive paths, negative paths, speaker names)."""
    root = root or voices_dir()
    positives, negatives, speakers = [], [], []
    for person in sorted(p for p in root.iterdir() if p.is_dir()):
        pos = sorted(str(f) for f in (person / "positive").glob("*.wav"))
        neg = sorted(str(f) for f in (person / "negative").glob("*.wav"))
        if pos:
            speakers.append(person.name)
            positives += pos
            negatives += neg
    return positives, negatives, speakers


def base_model_path(name: str) -> str:
    """The stock model file for a built-in name like "hey_jarvis" (a path is used as it is)."""
    if name.endswith((".onnx", ".tflite")) or "/" in name or "\\" in name:
        return name
    try:
        import openwakeword

        for path in openwakeword.get_pretrained_model_paths("onnx"):
            if Path(path).stem.startswith(name):
                return path
    except Exception:
        log.debug("couldn't look up the stock wake-word model path", exc_info=True)
    return name


def train(model: str = "hey_jarvis", trainer=None, root: Path | None = None) -> Path:
    positives, negatives, speakers = collect(root)
    if len(positives) < 3:
        raise SystemExit("Need at least 3 'Hey Jarvis' clips: run "
                         "python -m app.desktop.voice_training record --speaker <name> first.")
    if not negatives:
        raise SystemExit("Need some other speech too: finish the recording (it records both).")
    if trainer is None:
        import openwakeword

        trainer = openwakeword.train_custom_verifier
        if trainer is None:  # loaded without it (wakeword._without_training)
            from openwakeword.custom_verifier_model import train_custom_verifier as trainer
    out = verifier_path()
    # A full path with this OS's separators: openWakeWord names the model by splitting on
    # os.sep, so "resources/models/hey_jarvis_v0.1.onnx" on Windows gave a KeyError.
    base = base_model_path(model)
    if os.path.exists(base):
        base = os.path.normpath(os.path.abspath(base))
    trainer(positive_reference_clips=positives, negative_reference_clips=negatives,
            output_path=str(out), model_name=base, inference_framework="onnx")
    print(f"Trained on {len(positives)} 'Hey Jarvis' clips from {', '.join(speakers)} -> {out}")
    print("Restart Jarvis (tray -> Quit, then install_jarvis.bat) to use it.")
    return out


def resolve_verifier(setting: str) -> str | None:
    """WAKE_VERIFIER: auto (default) = the trained file if it exists; off = none; else a path."""
    value = (setting or "auto").strip()
    if value.lower() in {"off", "none", "false", "0"}:
        return None
    if value.lower() == "auto":
        path = verifier_path()
        return str(path) if path.exists() else None
    return value if Path(value).exists() else None


def main(argv: list[str] | None = None) -> None:  # pragma: no cover - interactive
    p = argparse.ArgumentParser(prog="python -m app.desktop.voice_training", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record", help="record your clips (about 5 minutes)")
    rec.add_argument("--speaker", required=True, help="your name, e.g. nithin")
    rec.add_argument("--input-device", help="mic name or number")
    sub.add_parser("train", help="train the verifier from everyone's clips")
    sub.add_parser("status", help="show recorded clips and whether a verifier is trained")
    sub.add_parser("check", help="is every clip usable? (silent, quiet, distorted, too short)")
    pk = sub.add_parser("pack", help="zip your clips to send to the main laptop")
    pk.add_argument("--speaker", required=True)
    im = sub.add_parser("import", help="add a friend's clips zip to this laptop")
    im.add_argument("zip", type=Path)
    sub.add_parser("export", help="one dataset zip for training a full model on Colab (docs/WAKE_WORD.md)")
    sub.add_parser("evaluate", help="after training: whose 'Hey Jarvis' it misses, what wakes it by mistake")
    args = p.parse_args(argv)

    from app.config import get_settings
    from app.desktop import wake_kit

    if args.command == "check":
        print(wake_kit.check_text(wake_kit.check()))
        return
    if args.command == "pack":
        print(f"Send this file to Nithin: {wake_kit.pack(args.speaker)}")
        return
    if args.command == "import":
        added = wake_kit.import_zip(args.zip)
        skipped = added.pop("_skipped")
        print(f"Added: {added or 'nothing new'}; skipped {skipped}. Next: check, then train.")
        return
    if args.command == "evaluate":
        settings = get_settings()
        verifier = resolve_verifier(settings.wake_verifier)
        print(f"Testing with the {'verifier' if verifier else 'stock model only (no verifier trained yet)'}...")
        score = wake_kit.openwakeword_scorer(settings.wake_word, verifier, settings.wake_verifier_threshold)
        print(wake_kit.evaluate_text(wake_kit.evaluate(score, settings.wake_threshold)))
        return
    if args.command == "export":
        print(f"Dataset: {wake_kit.export_dataset()} (upload it to the Colab notebook, docs/WAKE_WORD.md)")
        return

    from app.config import get_settings

    if args.command == "record":
        device = int(args.input_device) if args.input_device and args.input_device.isdigit() else args.input_device
        record_session(args.speaker, mic_recorder(device))
    elif args.command == "train":
        train(get_settings().wake_word)
    else:
        positives, negatives, speakers = collect()
        print(f"Speakers: {', '.join(speakers) or 'none yet'}; {len(positives)} wake clips, "
              f"{len(negatives)} other clips.")
        print(f"Verifier: {verifier_path() if verifier_path().exists() else 'not trained yet'}")


if __name__ == "__main__":  # pragma: no cover
    main()
