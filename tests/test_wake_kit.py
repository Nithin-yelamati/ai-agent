"""Wake-word recording kit (Nithin): check, pack, import, export."""

import json
import math
import wave
import zipfile
from array import array

import pytest

from app.desktop import wake_kit as kit
from app.desktop.voice_training import RATE, write_wav


def tone(seconds, peak=8000):
    n = int(seconds * RATE)
    return array("h", (int(peak * math.sin(2 * math.pi * 220 * i / RATE)) for i in range(n))).tobytes()


def record(root, speaker, positives=12, negatives=8, peak=8000):
    for i in range(positives):
        write_wav(root / speaker / "positive" / f"p{i:02d}.wav", tone(2, peak))
    for i in range(negatives):
        write_wav(root / speaker / "negative" / f"n{i:02d}.wav", tone(5, peak))


def test_good_clips_are_ready(tmp_path):
    record(tmp_path, "nithin")
    [rep] = kit.check(tmp_path)
    assert (rep.positive, rep.negative, rep.bad, rep.ready) == (12, 8, [], True)
    assert "Everyone is ready" in kit.check_text([rep])


@pytest.mark.parametrize("pcm, kind, words", [
    (bytes(2 * 2 * RATE), "positive", "silent"),
    (tone(2, 1000), "positive", "too quiet"),
    (tone(2, 32767), "positive", "distorted"),
    (tone(0.5), "positive", "too short"),
])
def test_bad_clips_are_named(tmp_path, pcm, kind, words):
    path = tmp_path / "clip.wav"
    write_wav(path, pcm)
    assert words in kit.clip_problem(path, kind)


def test_quiet_room_noise_is_fine(tmp_path):
    path = tmp_path / "room.wav"
    write_wav(path, tone(5, 100))
    assert kit.clip_problem(path, "negative") == ""


def test_wrong_format_and_broken_files(tmp_path):
    stereo = tmp_path / "s.wav"
    with wave.open(str(stereo), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(bytes(44100 * 4))
    assert "wrong format" in kit.clip_problem(stereo, "positive")
    broken = tmp_path / "b.wav"
    broken.write_bytes(b"not audio")
    assert "can't read" in kit.clip_problem(broken, "positive")


def test_too_few_good_clips_is_not_ready(tmp_path):
    record(tmp_path, "hemanth", positives=12)
    for i in range(6):
        write_wav(tmp_path / "hemanth" / "positive" / f"p{i:02d}.wav", bytes(2 * 2 * RATE))  # 6 silent
    [rep] = kit.check(tmp_path)
    assert not rep.ready and len(rep.bad) == 6
    text = kit.check_text([rep])
    assert "needs more" in text and "x positive/p00.wav: silent" in text


def test_no_clips_says_how_to_start(tmp_path):
    assert "record --speaker" in kit.check_text(kit.check(tmp_path))


def test_pack_then_import_on_another_laptop(tmp_path):
    friend, main = tmp_path / "friend", tmp_path / "main"
    record(friend, "jai_surya", positives=3, negatives=2)
    zipped = kit.pack("Jai Surya", tmp_path, friend)  # cleaned the same way the recorder names folders
    assert zipped.name == "wake_jai_surya.zip"
    added = kit.import_zip(zipped, main)
    assert added == {"jai_surya": 5, "_skipped": 0}
    assert len(list((main / "jai_surya" / "positive").glob("*.wav"))) == 3
    assert kit.import_zip(zipped, main) == {"_skipped": 5}  # importing twice adds nothing


def test_import_ignores_anything_outside_the_clips(tmp_path):
    bad = tmp_path / "bad.zip"
    good_wav = tmp_path / "ok.wav"
    write_wav(good_wav, tone(2))
    with zipfile.ZipFile(bad, "w") as z:
        z.write(good_wav, "../../evil/positive/x.wav")
        z.write(good_wav, "nithin/positive/../../../x.wav")
        z.writestr("nithin/positive/notes.txt", "hi")
        z.writestr("nithin/positive/fake.wav", "not audio")
        z.write(good_wav, "nithin/positive/real.wav")
    main = tmp_path / "main"
    assert kit.import_zip(bad, main) == {"nithin": 1, "_skipped": 4}
    assert [p.relative_to(main).as_posix() for p in main.rglob("*") if p.is_file()] == ["nithin/positive/real.wav"]


def test_pack_with_no_clips_explains(tmp_path):
    with pytest.raises(SystemExit, match="record first"):
        kit.pack("nobody", tmp_path, tmp_path)


def test_export_has_good_clips_from_everyone_and_a_manifest(tmp_path):
    root = tmp_path / "voices"
    record(root, "nithin", positives=2, negatives=1)
    record(root, "hemanth", positives=1, negatives=1)
    write_wav(root / "hemanth" / "positive" / "zz-silent.wav", bytes(2 * 2 * RATE))
    out = kit.export_dataset(tmp_path / "ds.zip", root)
    with zipfile.ZipFile(out) as z:
        names = sorted(z.namelist())
        manifest = json.loads(z.read("manifest.json"))
    assert "positive/hemanth-zz-silent.wav" not in names
    assert sum(n.startswith("positive/") for n in names) == 3 and sum(n.startswith("negative/") for n in names) == 2
    assert manifest["speakers"] == {"hemanth": {"positive": 1, "negative": 1},
                                    "nithin": {"positive": 2, "negative": 1}}
    assert manifest["skipped_bad_clips"] == 1


def fake_scores(table):
    """A scorer that looks clips up by name: {name: score}, 0 for anything else."""
    return lambda path: table.get(path.name, 0.0)


def test_evaluate_counts_heard_missed_and_false_wakes(tmp_path):
    record(tmp_path, "nithin", positives=4, negatives=2)
    record(tmp_path, "hemanth", positives=4, negatives=2)
    scores = {f"p{i:02d}.wav": 0.9 for i in range(4)} | {"n01.wav": 0.7}
    results = {r.name: r for r in kit.evaluate(fake_scores(scores), 0.5, tmp_path)}
    nithin = results["nithin"]
    assert (nithin.heard, nithin.positives, nithin.false_wakes, nithin.negatives) == (4, 4, 1, 2)
    assert nithin.woke_on == ["n01.wav"] and nithin.missed == []


def test_evaluate_text_points_at_who_needs_more_clips(tmp_path):
    record(tmp_path, "jai_surya", positives=4, negatives=2)
    text = kit.evaluate_text(kit.evaluate(fake_scores({"p00.wav": 0.9}), 0.5, tmp_path))
    assert "jai_surya: heard 1/4 'Hey Jarvis' (25%)" in text
    assert "missed: p01.wav, p02.wav, p03.wav" in text
    assert "Hard to hear: jai_surya" in text and "trained on" in text


def test_evaluate_all_good(tmp_path):
    record(tmp_path, "nithin", positives=3, negatives=2)
    text = kit.evaluate_text(kit.evaluate(fake_scores({f"p{i:02d}.wav": 0.8 for i in range(3)}), 0.5, tmp_path))
    assert "Looks good" in text


def test_evaluate_skips_bad_clips(tmp_path):
    record(tmp_path, "nithin", positives=3, negatives=1)
    write_wav(tmp_path / "nithin" / "positive" / "silent.wav", bytes(2 * 2 * RATE))
    seen = []
    kit.evaluate(lambda p: seen.append(p.name) or 0.9, 0.5, tmp_path)
    assert "silent.wav" not in seen and len(seen) == 4


def test_evaluate_with_no_clips(tmp_path):
    assert kit.evaluate_text(kit.evaluate(fake_scores({}), 0.5, tmp_path)) == "No clips to test: record first."
