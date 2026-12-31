"""Original procedural music + SFX for focus1 (wordless captions+music).
Driving D-minor pulse for the race, dip before ribbon, major lift at payoff,
warm resolve on tableau. Sparse functional SFX only (reference rule 27).
"""
import math
import numpy as np

SR = 44100
DUR = 34.0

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
        env = np.minimum(1, t/attack) * np.exp(-t*2.4)
    elif kind == "pad":
        y = np.sin(2*np.pi*freq*t) + 0.35*np.sin(2*np.pi*freq*1.004*t) + 0.2*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.5) * np.minimum(1, (dur-t)/0.5)
    elif kind == "bass":
        y = np.sin(2*np.pi*freq*t) + 0.3*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.015) * np.exp(-t*2.0)
    elif kind == "pluck":
        y = np.sin(2*np.pi*freq*t) + 0.5*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.005) * np.exp(-t*5.0)
    return y * env * vol

def _add(out, y, at):
    i = int(at * SR); j = min(len(out), i + len(y))
    if j > i:
        out[i:j] += y[:j-i]

def intensity(t):
    """0..1 musical drive envelope following the story arc."""
    if t < 1.0: return 0.25
    if t < 13.0: return 0.25 + 0.55 * (t-1.0)/12.0
    if t < 20.0: return 0.85
    if t < 26.6: return 0.95
    if t < 27.65: return 0.95 - 0.75*(t-26.6)/1.05   # duck before payoff
    if t < 29.5: return 1.0                            # ribbon swell
    if t < 31.0: return 0.55
    return 0.42                                        # warm tableau

# race: Dm - Bb - F - C ; payoff from 27.65: F - C - Dm - Bb (major lift)
RACE = [("D2", ["D4", "F4", "A4"]), ("A#1", ["D4", "F4", "A#4"]),
        ("F2", ["F4", "A4", "C5"]), ("C3", ["E4", "G4", "C5"])]
LIFT = [("F2", ["F4", "A4", "C5"]), ("C3", ["E4", "G4", "C5"]),
        ("D3", ["D4", "F4", "A4"]), ("A#2", ["D4", "F4", "A#4"])]

def music(dur=DUR):
    tempo = 116.0; beat = 60.0/tempo; bar = beat*4
    out = np.zeros(int(dur*SR) + SR)
    rng = np.random.default_rng(7)
    t = 0.0; bar_i = 0
    while t < dur:
        lift = t >= 27.65
        prog = LIFT if lift else RACE
        root, chord = prog[bar_i % 4]
        inten = intensity(t + bar/2)
        # pad
        for cn in chord:
            _add(out, tone(note(cn)/2, bar, 0.050*(0.4+0.6*inten), "pad"), t)
        # bass pulse on 8ths when driving
        for s8 in range(8):
            bt = t + s8*beat/2
            if intensity(bt) > 0.45:
                _add(out, tone(note(root), beat*0.46, 0.17*inten, "bass"), bt)
        _add(out, tone(note(root), bar*0.9, 0.10, "bass"), t)
        # piano arpeggio 16ths, density by intensity
        pat = [0, 1, 2, 1, 2, 1, 0, 1, 0, 1, 2, 1, 2, 1, 2, 1]
        for s16, ci in enumerate(pat):
            bt = t + s16*beat/4
            if intensity(bt) < 0.35 and s16 % 4 != 0:
                continue
            oct_up = 2 if s16 in (6, 14) else 1
            _add(out, tone(note(chord[ci])*oct_up, beat*1.4,
                           0.085*(0.35+0.65*intensity(bt)), "piano"), bt)
        # kick + hats
        for b in range(4):
            bt = t + b*beat
            if intensity(bt) > 0.4:
                n = int(0.15*SR); tt = np.arange(n)/SR
                f = 130*np.exp(-tt*24) + 50
                _add(out, np.sin(np.cumsum(2*np.pi*f/SR))*np.exp(-tt*15)*0.34*intensity(bt), bt)
            if intensity(bt) > 0.55:
                for off in (beat/2,):
                    n = int(0.045*SR)
                    noise = np.diff(np.concatenate([[0], rng.standard_normal(n)]))
                    _add(out, noise*np.exp(-np.arange(n)/SR*95)*0.055*intensity(bt), bt+off)
        t += bar; bar_i += 1
    # payoff chime arpeggio at ribbon + moral
    for i, cn in enumerate(["F5", "A5", "C6", "F6"]):
        _add(out, tone(note(cn), 1.6, 0.10, "piano"), 27.7 + i*0.13)
    for i, cn in enumerate(["D5", "F5", "A5"]):
        _add(out, tone(note(cn), 2.2, 0.08, "piano"), 30.7 + i*0.24)
    out = out[:int(dur*SR)]
    # master envelope: fade in, dip already in intensity, gentle end fade
    fi = int(0.3*SR); out[:fi] *= np.linspace(0, 1, fi)
    fo = int(2.2*SR); out[-fo:] *= np.linspace(1, 0, fo)**1.4
    return out

def sfx(kind):
    rng = np.random.default_rng(abs(hash(kind)) % 9999)
    if kind == "whistle":
        d = 0.42; t = np.arange(int(d*SR))/SR
        f = 2350 + 260*np.sin(2*np.pi*28*t)
        y = np.sin(np.cumsum(2*np.pi*f/SR)) * np.minimum(1, t/0.02) * np.exp(-t*3.2)
        return y * 0.16
    if kind in ("thud", "stumble"):
        d = 0.4; n = int(d*SR); t = np.arange(n)/SR
        f = 100*np.exp(-t*15) + 44
        y = np.sin(np.cumsum(2*np.pi*f/SR))*np.exp(-t*11)
        y += rng.standard_normal(n)*np.exp(-t*42)*0.22
        return y * (0.5 if kind == "thud" else 0.38)
    if kind == "cone":
        d = 0.55; n = int(d*SR); t = np.arange(n)/SR
        y = np.zeros(n)
        for at, fr, v in ((0, 840, 0.20), (0.09, 620, 0.16), (0.2, 470, 0.12), (0.34, 380, 0.08)):
            i = int(at*SR); tt = t[:n-i]
            y[i:] += np.sin(2*np.pi*fr*tt)*np.exp(-tt*22)*v
        y += rng.standard_normal(n)*np.exp(-t*30)*0.10
        return y
    if kind == "ribbon":
        d = 0.5; n = int(d*SR); t = np.arange(n)/SR
        noise = rng.standard_normal(n)
        y = np.convolve(noise, np.ones(6)/6, mode="same")
        return y * np.minimum(1, t/0.01) * np.exp(-t*7) * 0.55
    if kind == "cheer":
        d = 2.6; n = int(d*SR); t = np.arange(n)/SR
        noise = rng.standard_normal(n)
        y = np.convolve(noise, np.ones(90)/90, mode="same") * 3.2
        env = np.minimum(1, t/0.35) * np.exp(-t*1.15)
        # crowd shimmer
        y *= (0.8 + 0.2*np.sin(2*np.pi*7*t))
        return y * env * 0.16
    if kind == "chime":
        y = np.zeros(int(1.4*SR))
        for i, cn in enumerate(["A5", "D6"]):
            _add(y, tone(note(cn), 1.2, 0.07, "piano"), i*0.16)
        return y
    if kind == "step":
        d = 0.09; n = int(d*SR); t = np.arange(n)/SR
        y = np.sin(2*np.pi*82*t)*np.exp(-t*55)
        y += rng.standard_normal(n)*np.exp(-t*90)*0.35
        return y * 0.10
    if kind == "tick":
        n = int(0.06*SR); t = np.arange(n)/SR
        return np.sin(2*np.pi*1560*t)*np.exp(-t*70)*0.10
    return np.zeros(1)

def mix(events, dur=DUR):
    out = music(dur)
    full = np.zeros(int(dur*SR) + SR)
    full[:len(out)] += out
    for (t, kind) in events:
        _add(full, sfx(kind), t)
    full = full[:int(dur*SR)]
    peak = np.max(np.abs(full))
    if peak > 0.94:
        full *= 0.94/peak
    return full
