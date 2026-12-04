"""Synthesize the brag soundtrack: 120 BPM, A minor (Am-F-C-G), 20 s, plus in-key SFX on the cuts."""
import sys, wave
import numpy as np

SR = 48000
DUR = 20.0
BPM = 120
BEAT = 60 / BPM
N = int(SR * DUR)
rng = np.random.default_rng(7)


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc = (1 - a) * x[i] + a * acc
        y[i] = acc
    return y


def lp_fft(x, cutoff):  # fast smooth low-pass for long buffers
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X *= 1 / np.sqrt(1 + (f / cutoff) ** 4)
    return np.fft.irfft(X, len(x))


def place(buf, sig, t):
    i = int(round(t * SR))
    if i >= len(buf):
        return
    sig = sig[: len(buf) - i]
    buf[i : i + len(sig)] += sig


def env_ad(n, a, d):
    t = np.arange(n) / SR
    e = np.minimum(t / max(a, 1e-4), 1.0) * np.exp(-np.maximum(t - a, 0) / d)
    return e


# chords per bar (2 s): Am F C G
CHORDS = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]
ROOTS = [45, 41, 36, 43]

drums = np.zeros(N); bass = np.zeros(N); pad = np.zeros(N); lead = np.zeros(N); sfx = np.zeros(N)

# kick
def kick():
    n = int(0.35 * SR); t = np.arange(n) / SR
    f = 50 + 90 * np.exp(-t * 30)
    ph = 2 * np.pi * np.cumsum(f) / SR
    return np.sin(ph) * np.exp(-t * 9)

def hat(open_=False):
    n = int((0.18 if open_ else 0.05) * SR)
    s = rng.standard_normal(n)
    s = s - lp_fft(s, 7000)
    return s * env_ad(n, 0.001, 0.06 if open_ else 0.015)

def clap():
    n = int(0.25 * SR); s = rng.standard_normal(n)
    s = lp_fft(s, 3000) - lp_fft(s, 900)
    e = env_ad(n, 0.002, 0.08)
    for d in (0.0, 0.012, 0.024):
        e += 0.5 * env_ad(n, 0.001, 0.01) * (np.arange(n) >= int(d * SR))
    return s * e

beats = int(DUR / BEAT)
for b in range(beats):
    t = b * BEAT
    if t >= 19.5:
        break
    full = t >= 2.0
    if full:
        place(drums, 0.9 * kick(), t)
        if b % 2 == 1:
            place(drums, 0.35 * clap(), t)
    place(drums, (0.12 if full else 0.08) * hat(), t + BEAT / 2)
    if full:
        place(drums, 0.06 * hat(), t)
# build-up: hats 16ths in last beat before 2.0 and riser
for k in range(4):
    place(drums, 0.05 * (k + 1) / 4 * hat(), 1.5 + k * BEAT / 4)
# final hit
place(drums, 1.0 * kick(), 19.5)
place(drums, 0.2 * hat(True), 19.5)

# bass: 8th notes on root, from 2.0
for b in range(int(DUR / (BEAT / 2))):
    t = b * BEAT / 2
    if t < 2.0 or t >= 19.5:
        continue
    bar = int(t // 2) % 4
    n = int(0.22 * SR); tt = np.arange(n) / SR
    f = hz(ROOTS[bar])
    s = np.sign(np.sin(2 * np.pi * f * tt)) * 0.5 + np.sin(2 * np.pi * f * tt)
    s = lp_fft(s, 380) * env_ad(n, 0.005, 0.12)
    place(bass, 0.32 * s, t)
place(bass, 0.4 * lp_fft(np.sin(2 * np.pi * hz(45) * np.arange(int(0.5 * SR)) / SR), 300) * env_ad(int(0.5 * SR), 0.005, 0.3), 19.5)

# pad: detuned saws per bar, soft
tt = np.arange(int(2.0 * SR)) / SR
for bar in range(10):
    ch = CHORDS[bar % 4]
    s = np.zeros_like(tt)
    for m in ch:
        for det in (-0.08, 0.08):
            f = hz(m + 12) * (1 + det / 100 * 3)
            s += 2 * ((f * tt) % 1) - 1
    e = np.minimum(tt / 0.25, 1) * np.minimum((2.0 - tt) / 0.2, 1)
    s = lp_fft(s, 1400 if bar else 900) * e
    place(pad, 0.035 * s, bar * 2.0)
# final pad chord ring-out
tr = np.arange(int(0.5 * SR)) / SR
fin = sum(np.sin(2 * np.pi * hz(m + 12) * tr) for m in CHORDS[0]) * np.exp(-tr * 5)
place(pad, 0.06 * fin, 19.5)

# lead pluck arpeggio, from 6.0 to 17.0 (keeps intro/hook clean), 8ths
def pluck(f, dur=0.25):
    n = int(dur * SR); t = np.arange(n) / SR
    s = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t) + 0.1 * np.sin(6 * np.pi * f * t)
    return s * env_ad(n, 0.003, 0.09)
pattern = [0, 1, 2, 1, 2, 0, 1, 2]
for b in range(int(DUR / (BEAT / 2))):
    t = b * BEAT / 2
    if not (2.5 <= t < 17.0):
        continue
    bar = int(t // 2) % 4
    ch = CHORDS[bar]
    m = ch[pattern[b % 8]] + 24
    place(lead, 0.08 * pluck(hz(m)), t)
# outro melody hook (17-19.5): A C E G A on beats
for i, m in enumerate([69, 72, 76, 79, 81]):
    place(lead, 0.11 * pluck(hz(m + 12), 0.4), 17.0 + i * BEAT)

# --- SFX, in key, soft ---
def tick():  # soft key/type tick
    n = int(0.03 * SR); s = rng.standard_normal(n)
    return lp_fft(s, 3500) * env_ad(n, 0.001, 0.006)

def chime(m):  # cut / appear accent
    n = int(0.4 * SR); t = np.arange(n) / SR
    s = np.sin(2 * np.pi * hz(m) * t) + 0.25 * np.sin(2 * np.pi * hz(m + 12) * t)
    return s * env_ad(n, 0.004, 0.12)

def whoosh(dur):
    n = int(dur * SR); s = rng.standard_normal(n)
    t = np.arange(n) / SR
    e = (t / dur) ** 2
    return lp_fft(s, 2500) * e * 0.6

# typing ticks (match on-screen typing; hook 14 cps from 0.15, s2 34cps from 2.85, s5 30cps from 14.3)
for i in range(len("hey Jarvis")):
    place(sfx, 0.12 * tick(), 0.15 + i / 14)
for i in range(0, len("open VS Code and play lo-fi on YouTube"), 2):
    place(sfx, 0.06 * tick(), 2.85 + i / 34)
for i in range(0, len("shut down the laptop"), 2):
    place(sfx, 0.06 * tick(), 14.3 + i / 30)
# risers into each cut, chimes on cuts (A, E, C, A, E)
for cut, m in [(2.5, 81), (6.0, 76), (10.0, 72), (14.0, 76), (17.0, 81)]:
    place(sfx, 0.05 * whoosh(0.5), cut - 0.5)
    place(sfx, 0.05 * chime(m), cut)
# chips + result card + sms + tool lines
for t_, m in [(6.5, 69), (7.0, 72), (7.5, 76), (8.25, 81), (12.0, 76), (12.5, 81), (4.25, 76), (4.75, 79), (5.0, 81), (15.0, 72), (15.5, 69)]:
    place(sfx, 0.04 * chime(m), t_)

mixd = 0.9 * drums + 0.9 * bass + 1.0 * pad + 0.9 * lead + 1.0 * sfx
# gentle fade at the very end
fade = np.ones(N); fl = int(0.35 * SR); fade[-fl:] = np.linspace(1, 0, fl)
mixd *= fade
mixd = np.tanh(mixd * 1.4) / np.tanh(1.4)
mixd = mixd / np.max(np.abs(mixd)) * 0.89
stereo = np.stack([mixd, mixd], axis=1)
out = (stereo * 32767).astype(np.int16)
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(out.tobytes())
print("ok", out.shape)
