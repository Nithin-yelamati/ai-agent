"""Generate voiceover lines with Kokoro. Usage: vo.py MODEL VOICES OUTDIR"""
import json, sys
import soundfile as sf
from kokoro_onnx import Kokoro

model, voices, out = sys.argv[1:4]
k = Kokoro(model, voices)
N, J = "af_heart", "bm_george"   # narrator, Jarvis (British butler)
LINES = [
    ("n1", N, 1.0, "Meet Jarvis. You talk... your laptop listens."),
    ("j1", J, 1.0, "Yes, sir?"),
    ("n2", N, 1.0, "Ask it to open your apps, play your music, or read what's on your screen. And it just... does it."),
    ("j2", J, 1.0, "Done, sir."),
    ("n3", N, 1.0, "Volume. Files. Your calendar. Gmail. WhatsApp. Even a morning briefing. All by voice."),
    ("n4", N, 1.0, "And it speaks the way you do. English, Hindi, Telugu... or all three in one sentence."),
    ("n5", N, 1.0, "Need to check on someone? Jarvis makes the call, asks the question, and texts you the answer."),
    ("n6", N, 1.0, "Busy? It picks up your calls, and takes a message for you."),
    ("j3", J, 1.0, "Shut down the laptop? Unsaved work will be lost."),
    ("n7", N, 1.0, "It always asks before anything risky."),
    ("n8", N, 1.0, "Jarvis. Talk to your laptop. It does the rest."),
]
durs = {}
for name, voice, speed, text in LINES:
    samples, sr = k.create(text, voice=voice, speed=speed, lang="en-us" if voice.startswith("a") else "en-gb")
    sf.write(f"{out}/{name}.wav", samples, sr)
    durs[name] = round(len(samples) / sr, 3)
json.dump(durs, open(f"{out}/durations.json", "w"), indent=1)
print(durs, sum(durs.values()))
