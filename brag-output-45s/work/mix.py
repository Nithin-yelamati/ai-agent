"""Mix the voiceover with soft, sparse SFX (no music). Usage: mix.py VO_DIR OUT.wav"""
import sys, wave
import numpy as np

SR, DUR = 48000, 45.5
N = int(SR * DUR)
vo_dir, out = sys.argv[1:3]
rng = np.random.default_rng(3)

def read(path):
    with wave.open(path) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float64) / 32768

def place(buf, sig, t):
    i = int(round(t * SR)); sig = sig[: max(0, len(buf) - i)]; buf[i:i + len(sig)] += sig

def lp(x, c):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR); X /= np.sqrt(1 + (f / c) ** 4)
    return np.fft.irfft(X, len(x))

def env(n, a, d):
    t = np.arange(n) / SR
    return np.minimum(t / a, 1) * np.exp(-np.maximum(t - a, 0) / d)

hz = lambda m: 440 * 2 ** ((m - 69) / 12)
def tick():
    n = int(.03 * SR); return lp(rng.standard_normal(n), 3500) * env(n, .001, .006)
def chime(m):
    n = int(.45 * SR); t = np.arange(n) / SR
    return (np.sin(2*np.pi*hz(m)*t) + .25*np.sin(2*np.pi*hz(m+12)*t)) * env(n, .004, .14)
def whoosh(d):
    n = int(d * SR); t = np.arange(n) / SR
    return lp(rng.standard_normal(n), 2000) * np.sin(np.pi * t / d) ** 2

voice = np.zeros(N); sfx = np.zeros(N)
VO = {"n1": .3, "j1": 3.4, "n2": 5.3, "j2": 10.7, "n3": 12.5, "n4": 19.0, "n5": 25.0,
      "n6": 31.0, "j3": 35.6, "n7": 39.1, "n8": 41.9}
for name, t in VO.items():
    place(voice, read(f"{vo_dir}/{name}.48k.raw.wav"), t)

for i in range(len("hey Jarvis")): place(sfx, .10 * tick(), .2 + i / 14)
for i in range(0, 38, 2): place(sfx, .05 * tick(), 5.5 + i / 34)
for i in range(0, 20, 2): place(sfx, .05 * tick(), 34.8 + i / 30)
for cut in (5.0, 12.2, 18.8, 24.7, 30.7, 34.5, 41.6):
    place(sfx, .03 * whoosh(.5), cut - .3)
for t, m in [(12.5,69),(13.0,72),(13.4,76),(14.5,69),(15.35,72),(16.2,76),(20.7,69),(21.15,72),(21.6,76),(22.85,81),
             (29.1,76),(31.9,72),(32.6,76),(35.6,69),(41.9,81),(42.3,76),(42.7,69)]:
    place(sfx, .03 * chime(m), t)

mix = voice / np.max(np.abs(voice)) * 0.85 + sfx
fl = int(.4 * SR); mix[-fl:] *= np.linspace(1, 0, fl)
mix = np.tanh(mix * 1.2) / np.tanh(1.2)
mix = mix / np.max(np.abs(mix)) * 0.9
st = (np.stack([mix, mix], 1) * 32767).astype(np.int16)
with wave.open(out, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(st.tobytes())
print("ok", len(mix) / SR)
