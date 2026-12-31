"""Original procedural music + SFX for #4 Nothing Grew (wordless).
Music chosen by scenario activeness/theme (Raj rule): patience = slow,
calm, sparse; gentle piano repetition mirrors daily watering; slight
mocking dip at laughter/digging; soft layers added as roots grow
underground; hopeful bloom swell at shoot/flower; calm moral resolve.
Patient piano (slow C-major arpeggio over Am-F-C-G), quiet persistence,
dip at the laugh, growth swell at the shoot (28.6s), warm resolve.
Sparse functional SFX: dig, water pour, pat, crumble, pop, chime.
"""
import math
import numpy as np

SR = 44100
DUR = 37.0

def note(name):
    base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    semi = base[name[0]] + (1 if "#" in name else 0) - (1 if "b" in name else 0)
    midi = 12 * (int(name[-1]) + 1) + semi
    return 440.0 * 2 ** ((midi - 69) / 12)

def tone(freq, dur, vol=0.2, kind="piano", attack=0.01):
    n = int(dur * SR); t = np.arange(n) / SR
    if kind == "piano":
        y = (np.sin(2*np.pi*freq*t) + 0.42*np.sin(4*np.pi*freq*t)
             + 0.16*np.sin(6*np.pi*freq*t) + 0.06*np.sin(8*np.pi*freq*t))
        env = np.minimum(1, t/attack) * np.exp(-t*1.9)
    elif kind == "pad":
        y = np.sin(2*np.pi*freq*t) + 0.35*np.sin(2*np.pi*freq*1.004*t) + 0.2*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.6) * np.minimum(1, (dur-t)/0.6)
    elif kind == "bass":
        y = np.sin(2*np.pi*freq*t) + 0.3*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.015) * np.exp(-t*1.6)
    return y * env * vol

def _add(out, y, at):
    i = int(at * SR); j = min(len(out), i + len(y))
    if j > i:
        out[i:j] += y[:j-i]

def intensity(t):
    if t < 2.0: return 0.30
    if t < 9.5: return 0.38
    if t < 18.5: return 0.38 + 0.20 * (t - 9.5) / 9.0
    if t < 20.3: return 0.55
    if t < 23.2: return 0.34                      # dip under the laugh
    if t < 27.8: return 0.34 + 0.26 * (t - 23.2) / 4.6
    if t < 28.6: return 0.60 - 0.38 * (t - 27.8) / 0.8   # held breath
    if t < 31.0: return 1.0                       # growth swell
    if t < 33.0: return 0.72
    return 0.55                                   # warm tableau

# patient: Am - F - C - G ; swell from 28.6: C - G - Am - F (major lift)
PATIENT = [("A2", ["E4", "A4", "C5"]), ("F2", ["F4", "A4", "C5"]),
           ("C3", ["E4", "G4", "C5"]), ("G2", ["D4", "G4", "B4"])]
GROWTH = [("C3", ["E4", "G4", "C5"]), ("G2", ["D4", "G4", "B4"]),
          ("A2", ["E4", "A4", "C5"]), ("F2", ["F4", "A4", "C5"])]

def music(dur=DUR):
    tempo = 72.0; beat = 60.0 / tempo; bar = beat * 4
    out = np.zeros(int(dur * SR) + SR)
    t = 0.0; bar_i = 0
    while t < dur:
        prog = GROWTH if t >= 28.6 else PATIENT
        root, chord = prog[bar_i % 4]
        inten = intensity(t + bar / 2)
        for cn in chord:
            _add(out, tone(note(cn) / 2, bar, 0.055 * (0.4 + 0.6 * inten), "pad"), t)
        _add(out, tone(note(root), bar * 0.92, 0.11 * (0.5 + 0.5 * inten), "bass"), t)
        _add(out, tone(note(root) * 2, beat * 1.6, 0.05 * inten, "bass"), t + beat * 2)
        # patient piano: one note per beat, occasional answering note
        pat = [0, 1, 2, 1]
        for b, ci in enumerate(pat):
            bt = t + b * beat
            _add(out, tone(note(chord[ci]), beat * 2.2,
                           0.105 * (0.45 + 0.55 * intensity(bt)), "piano"), bt)
            if intensity(bt) > 0.62:  # swell adds gentle 8ths
                _add(out, tone(note(chord[(ci + 1) % 3]) * 2, beat * 1.2,
                               0.045 * intensity(bt), "piano"), bt + beat / 2)
        t += bar; bar_i += 1
    # shoot pop arpeggio + flower/moral chimes
    for i, cn in enumerate(["C5", "E5", "G5", "C6"]):
        _add(out, tone(note(cn), 1.8, 0.095, "piano"), 28.66 + i * 0.14)
    for i, cn in enumerate(["E5", "G5", "C6"]):
        _add(out, tone(note(cn), 2.0, 0.075, "piano"), 31.75 + i * 0.18)
    for i, cn in enumerate(["C5", "E5", "G5"]):
        _add(out, tone(note(cn), 2.4, 0.07, "piano"), 33.15 + i * 0.24)
    out = out[:int(dur * SR)]
    fi = int(0.3 * SR); out[:fi] *= np.linspace(0, 1, fi)
    fo = int(2.4 * SR); out[-fo:] *= np.linspace(1, 0, fo) ** 1.4
    return out

def sfx(kind):
    rng = np.random.default_rng(abs(hash(kind)) % 9999)
    if kind == "dig":  # shovel scrape into soil + soft thud
        d = 0.42; n = int(d * SR); t = np.arange(n) / SR
        noise = np.convolve(rng.standard_normal(n), np.ones(14) / 14, mode="same")
        y = noise * np.minimum(1, t / 0.03) * np.exp(-t * 9) * 1.5
        f = 95 * np.exp(-t * 16) + 46
        y += np.sin(np.cumsum(2 * np.pi * f / SR)) * np.exp(-t * 13) * 0.35
        return y * 0.42
    if kind == "pour":  # water pour: soft filtered noise swell, ~1.6s
        d = 1.7; n = int(d * SR); t = np.arange(n) / SR
        noise = np.convolve(rng.standard_normal(n), np.ones(60) / 60, mode="same") * 4.2
        env = np.minimum(1, t / 0.25) * np.minimum(1, (d - t) / 0.45)
        y = noise * env * (0.8 + 0.2 * np.sin(2 * np.pi * 5.5 * t))
        # droplet plinks
        for at in (0.35, 0.7, 1.05, 1.35):
            i = int(at * SR); tt = t[:n - i]
            y[i:] += np.sin(2 * np.pi * (1250 + 300 * rng.random()) * tt) * np.exp(-tt * 42) * 0.05
        return y * 0.16
    if kind == "pat":
        d = 0.28; n = int(d * SR); t = np.arange(n) / SR
        y = np.zeros(n)
        for at in (0.0, 0.13):
            i = int(at * SR); tt = t[:n - i]
            y[i:] += np.sin(2 * np.pi * 88 * tt) * np.exp(-tt * 34) * 0.5
            y[i:] += rng.standard_normal(n - i) * np.exp(-tt * 60) * 0.10
        return y * 0.5
    if kind == "crumble":
        d = 0.8; n = int(d * SR); t = np.arange(n) / SR
        noise = np.convolve(rng.standard_normal(n), np.ones(8) / 8, mode="same")
        return noise * np.minimum(1, t / 0.05) * np.exp(-t * 5.5) * 0.30
    if kind == "pop":  # shoot breaks surface
        d = 0.35; n = int(d * SR); t = np.arange(n) / SR
        f = 320 + 900 * (1 - np.exp(-t * 26))
        y = np.sin(np.cumsum(2 * np.pi * f / SR)) * np.exp(-t * 12)
        y += rng.standard_normal(n) * np.exp(-t * 38) * 0.18
        return y * 0.34
    if kind == "laugh":  # two soft muted chuckle bursts (no voice)
        d = 0.5; n = int(d * SR); t = np.arange(n) / SR
        y = np.zeros(n)
        for at, fr in ((0.0, 210), (0.19, 185)):
            i = int(at * SR); tt = t[:n - i]
            y[i:] += np.sin(2 * np.pi * fr * tt) * np.exp(-tt * 26) * 0.16
            y[i:] += np.sin(4 * np.pi * fr * tt) * np.exp(-tt * 30) * 0.05
        return y
    if kind == "chime":
        y = np.zeros(int(1.4 * SR))
        for i, cn in enumerate(["G5", "C6"]):
            _add(y, tone(note(cn), 1.2, 0.065, "piano"), i * 0.16)
        return y
    return np.zeros(1)

def mix(events, dur=DUR):
    out = music(dur)
    full = np.zeros(int(dur * SR) + SR)
    full[:len(out)] += out
    for (t, kind) in events:
        _add(full, sfx(kind), t)
    full = full[:int(dur * SR)]
    peak = np.max(np.abs(full))
    if peak > 0.94:
        full *= 0.94 / peak
    return full
