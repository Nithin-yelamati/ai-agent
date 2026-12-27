"""Wake-word recording kit (Nithin): check, share and export everyone's "Hey Jarvis" clips.

Recording and the quick verifier live in app/desktop/voice_training.py. This adds what the team
needs around it (all through the same command, `python -m app.desktop.voice_training ...`):

    check                  is every clip usable? (silent, too quiet, clipped, wrong length)
    pack --speaker hemanth one zip of your clips, to send to Nithin (WhatsApp / Drive)
    import wake_hemanth.zip  put a friend's zip into this laptop's clips (safely)
    export                 one dataset zip for training a full custom model on Colab (docs/WAKE_WORD.md)

Clips are 16 kHz mono 16-bit WAV in <data dir>/wake_voices/<speaker>/{positive,negative}/.
"""

from __future__ import annotations

import io
import json
import re
import time
import wave
import zipfile
from array import array
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.desktop.voice_training import (
    NEGATIVE_SECONDS,
    POSITIVE_SECONDS,
    RATE,
    clean_speaker,
    plan,
    voices_dir,
)

TARGET_POSITIVE = sum(1 for kind, _, _ in plan() if kind == "positive")  # 12
TARGET_NEGATIVE = sum(1 for kind, _, _ in plan() if kind == "negative")  # 8
SILENT_PEAK = 300  # out of 32767: nothing was said (mic muted, wrong mic)
QUIET_PEAK = 2000  # it was said, but far too softly for the model to learn from
CLIP_LEVEL = 32000
CLIPPED_SHARE = 0.01  # more than 1% of samples at the limit: distorted, too close or too loud
MAX_ZIP_FILES = 500
MAX_ZIP_BYTES = 100 * 1024 * 1024
_ALLOWED = re.compile(r"^([a-z0-9_-]+)/(positive|negative)/([A-Za-z0-9_.-]+\.wav)$")


@dataclass
class ClipReport:
    path: Path
    kind: str
    problem: str = ""  # "" = fine


@dataclass
class SpeakerReport:
    name: str
    positive: int = 0
    negative: int = 0
    bad: list[ClipReport] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        good_pos = self.positive - sum(1 for c in self.bad if c.kind == "positive")
        good_neg = self.negative - sum(1 for c in self.bad if c.kind == "negative")
        return good_pos >= TARGET_POSITIVE * 3 // 4 and good_neg >= TARGET_NEGATIVE // 2


def read_clip(path: Path) -> tuple[int, int, array]:
    """(rate, channels, samples) of a 16-bit WAV."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("not 16-bit audio")
        rate, channels = w.getframerate(), w.getnchannels()
        samples = array("h")
        samples.frombytes(w.readframes(w.getnframes()))
    return rate, channels, samples


def clip_problem(path: Path, kind: str) -> str:
    """Why this clip won't help training, in plain words; "" if it's fine."""
    try:
        rate, channels, samples = read_clip(path)
    except (wave.Error, ValueError, EOFError, OSError) as exc:
        return f"can't read it ({exc})"
    if rate != RATE or channels != 1:
        return f"wrong format ({rate} Hz, {channels} channels; needs {RATE} Hz mono)"
    seconds = len(samples) / RATE
    want = POSITIVE_SECONDS if kind == "positive" else NEGATIVE_SECONDS
    if seconds < want * 0.5:
        return f"too short ({seconds:.1f} s)"
    peak = max((abs(s) for s in samples), default=0)
    if kind == "positive" or peak >= SILENT_PEAK:
        if peak < SILENT_PEAK:
            return "silent: check the mic (Windows sound settings) and record again"
        if kind == "positive" and peak < QUIET_PEAK:
            return "too quiet: speak up or sit closer"
    clipped = sum(1 for s in samples if abs(s) >= CLIP_LEVEL)
    if samples and clipped / len(samples) > CLIPPED_SHARE:
        return "distorted (too loud): sit a little further away"
    return ""  # quiet negatives are fine: the room-noise clips are meant to be quiet


def check(root: Path | None = None) -> list[SpeakerReport]:
    root = root or voices_dir()
    reports = []
    for person in sorted(p for p in root.iterdir() if p.is_dir()):
        rep = SpeakerReport(person.name)
        for kind in ("positive", "negative"):
            for clip in sorted((person / kind).glob("*.wav")):
                setattr(rep, kind, getattr(rep, kind) + 1)
                problem = clip_problem(clip, kind)
                if problem:
                    rep.bad.append(ClipReport(clip, kind, problem))
        if rep.positive or rep.negative:
            reports.append(rep)
    return reports


def check_text(reports: list[SpeakerReport]) -> str:
    if not reports:
        return ("No clips yet. Each person runs:\n"
                "  python -m app.desktop.voice_training record --speaker <your name>")
    lines = []
    for rep in reports:
        mark = "ready" if rep.ready else "needs more"
        lines.append(f"{rep.name}: {rep.positive}/{TARGET_POSITIVE} 'Hey Jarvis', "
                     f"{rep.negative}/{TARGET_NEGATIVE} other clips: {mark}")
        for clip in rep.bad:
            lines.append(f"   x {clip.kind}/{clip.path.name}: {clip.problem}")
    if any(r.bad for r in reports):
        lines.append("Delete the clips marked x and record again (the recorder adds new ones; it never overwrites).")
    if all(r.ready for r in reports):
        lines.append("Everyone is ready: python -m app.desktop.voice_training train")
    return "\n".join(lines)


def pack(speaker: str, out_dir: Path | None = None, root: Path | None = None) -> Path:
    """Zip one person's clips (speaker/positive|negative/*.wav) to send to the main laptop."""
    name = clean_speaker(speaker)
    folder = (root or voices_dir()) / name
    clips = sorted(folder.glob("*/*.wav"))
    if not clips:
        raise SystemExit(f"No clips for '{name}' yet: record first "
                         f"(python -m app.desktop.voice_training record --speaker {name}).")
    out = (out_dir or Path.cwd()) / f"wake_{name}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for clip in clips:
            if clip.parent.name in ("positive", "negative"):
                z.write(clip, f"{name}/{clip.parent.name}/{clip.name}")
    return out


def import_zip(path: Path, root: Path | None = None) -> dict[str, int]:
    """Add a friend's pack to this laptop. Only speaker/positive|negative/*.wav entries are taken
    (nothing outside the clips folder, no other files); clips already here are skipped."""
    root = root or voices_dir()
    added: dict[str, int] = {}
    skipped = 0
    with zipfile.ZipFile(path) as z:
        entries = [i for i in z.infolist() if not i.is_dir()]
        if len(entries) > MAX_ZIP_FILES or sum(i.file_size for i in entries) > MAX_ZIP_BYTES:
            raise SystemExit("That zip is too big for a clips pack.")
        for info in entries:
            match = _ALLOWED.match(info.filename.replace("\\", "/"))
            if not match:
                skipped += 1
                continue
            data = z.read(info)
            try:
                with wave.open(io.BytesIO(data), "rb"):
                    pass
            except (wave.Error, EOFError):
                skipped += 1
                continue
            speaker, kind, name = match.groups()
            target = root / speaker / kind / name
            if target.exists():
                skipped += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            added[speaker] = added.get(speaker, 0) + 1
    added["_skipped"] = skipped
    return added


def export_dataset(out: Path | None = None, root: Path | None = None) -> Path:
    """One zip for full model training (docs/WAKE_WORD.md): positive/ and negative/ with every good
    clip from everyone (names keep the speaker), plus manifest.json."""
    reports = check(root)
    root = root or voices_dir()
    bad = {c.path for r in reports for c in r.bad}
    out = out or Path.cwd() / "wake_dataset.zip"
    manifest = {"made": time.strftime("%Y-%m-%d %H:%M"), "rate": RATE, "phrase": "hey jarvis",
                "speakers": {}, "skipped_bad_clips": len(bad)}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rep in reports:
            counts = {"positive": 0, "negative": 0}
            for kind in counts:
                for clip in sorted((root / rep.name / kind).glob("*.wav")):
                    if clip in bad:
                        continue
                    z.write(clip, f"{kind}/{rep.name}-{clip.name}")
                    counts[kind] += 1
            manifest["speakers"][rep.name] = counts
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    if not manifest["speakers"]:
        out.unlink(missing_ok=True)
        raise SystemExit("No good clips to export yet: record and run check first.")
    return out


# ---- evaluate: after training, who would Jarvis miss, and what would wake it by mistake? -----

Scorer = Callable[[Path], float]  # a clip -> the highest wake score over it (0..1)
FRAME = 1280  # openWakeWord reads 80 ms frames of 16 kHz audio


@dataclass
class SpeakerScore:
    name: str
    heard: int = 0
    positives: int = 0
    false_wakes: int = 0
    negatives: int = 0
    missed: list[str] = field(default_factory=list)
    woke_on: list[str] = field(default_factory=list)

    @property
    def heard_share(self) -> float:
        return self.heard / self.positives if self.positives else 0.0


def evaluate(score: Scorer, threshold: float = 0.5, root: Path | None = None) -> list[SpeakerScore]:
    """Run every good clip through the wake word (with the verifier, if trained) and count."""
    root = root or voices_dir()
    results = []
    for rep in check(root):
        bad = {c.path for c in rep.bad}
        out = SpeakerScore(rep.name)
        for kind in ("positive", "negative"):
            for clip in sorted((root / rep.name / kind).glob("*.wav")):
                if clip in bad:
                    continue
                woke = score(clip) >= threshold
                if kind == "positive":
                    out.positives += 1
                    out.heard += woke
                    if not woke:
                        out.missed.append(clip.name)
                else:
                    out.negatives += 1
                    out.false_wakes += woke
                    if woke:
                        out.woke_on.append(clip.name)
        results.append(out)
    return results


def evaluate_text(results: list[SpeakerScore]) -> str:
    if not results:
        return "No clips to test: record first."
    lines = []
    for r in results:
        lines.append(f"{r.name}: heard {r.heard}/{r.positives} 'Hey Jarvis' ({r.heard_share:.0%}), "
                     f"woke by mistake on {r.false_wakes}/{r.negatives} other clips")
        if r.missed:
            lines.append(f"   missed: {', '.join(r.missed[:5])}{' ...' if len(r.missed) > 5 else ''}")
        if r.woke_on:
            lines.append(f"   woke on: {', '.join(r.woke_on[:5])}")
    weak = [r.name for r in results if r.positives and r.heard_share < 0.75]
    noisy = [r.name for r in results if r.false_wakes]
    if weak:
        lines.append(f"Hard to hear: {', '.join(weak)}. Record more clips for them and train again, "
                     "or lower WAKE_VERIFIER_THRESHOLD a little.")
    if noisy:
        lines.append("It woke on other speech: raise WAKE_THRESHOLD a little, or record more 'other' clips.")
    if not weak and not noisy:
        lines.append("Looks good: everyone is heard and nothing else wakes it.")
    lines.append("(These are the clips it was trained on, so real life will be a little worse.)")
    return "\n".join(lines)


def openwakeword_scorer(model: str, verifier: str | None, verifier_threshold: float) -> Scorer:
    """The real thing: the same openWakeWord model (and verifier) Jarvis listens with."""
    import numpy as np

    from app.desktop.wakeword import OpenWakeWordDetector

    oww = OpenWakeWordDetector(model, verifier=verifier, verifier_threshold=verifier_threshold)._model

    def score(path: Path) -> float:
        _, _, samples = read_clip(path)
        audio = np.frombuffer(samples.tobytes(), dtype=np.int16)
        oww.reset()
        best = 0.0
        for start in range(0, len(audio) - FRAME + 1, FRAME):
            scores = oww.predict(audio[start:start + FRAME])
            best = max(best, max(scores.values(), default=0.0))
        return float(best)

    return score
