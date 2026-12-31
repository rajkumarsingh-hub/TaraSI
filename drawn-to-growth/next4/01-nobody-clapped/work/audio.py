"""Original procedural music + SFX for Nobody Clapped (wordless).
Music chosen by scenario activeness + theme (Raj rule): discipline =
steady determined pulse that builds over days. Sparse dawn piano Day 1
(A minor, 96 BPM), loud-run build, dip at snooze/empty street, driving
pulse (bass 8ths + kick) through rain/fog repetitions, peak at Day 30 /
worn-shoe close-up, calm C-major resolve + payoff chime on moral (29.7s).
Sparse synced SFX: alarm bells, snooze clicks, footfalls, rain bed,
splashes, dawn chirps, loop alarm.
"""
import math
import numpy as np

SR = 44100
DUR = 36.0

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
        env = np.minimum(1, t/attack) * np.exp(-t*2.2)
    elif kind == "pad":
        y = np.sin(2*np.pi*freq*t) + 0.35*np.sin(2*np.pi*freq*1.004*t) + 0.2*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.6) * np.minimum(1, (dur-t)/0.6)
    elif kind == "bass":
        y = np.sin(2*np.pi*freq*t) + 0.3*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.015) * np.exp(-t*1.8)
    elif kind == "pluck":
        y = np.sin(2*np.pi*freq*t) + 0.5*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.005) * np.exp(-t*5.0)
    return y * env * vol

def _add(out, y, at):
    i = int(at * SR); j = min(len(out), i + len(y))
    if j > i:
        out[i:j] += y[:j-i]

def intensity(t):
    """0..1 drive envelope = scene activeness (Raj music rule: choose music
    by scenario activeness + theme). Discipline = steady determined pulse
    that builds over days: sparse dawn piano Day 1, loud-run build, energy
    dip at snooze/empty street, driving pulse through rain/fog repetitions,
    peak at Day 30 / worn-shoe close-up, calm resolve on the moral."""
    if t < 2.3: return 0.18                    # Day 1 bedroom: sparse piano
    if t < 6.9: return 0.38 + 0.44*(t-2.3)/4.6  # loud run: pulse builds
    if t < 10.3: return 0.20                   # Day 3 snooze: energy dip
    if t < 14.6: return 0.34                   # empty street: low, lonely
    if t < 19.9: return 0.68                   # rain: driving determined pulse
    if t < 24.9: return 0.78                   # fog/Day 30: pulse stronger
    if t < 29.2: return 0.92                   # worn-shoe close-up: peak
    if t < 31.6: return 0.66                   # tableau tie: warm, easing
    return 0.46                                # moral: calm resolve

# dawn grind: Am - F - C - G ; tableau from 29.2: C - G - Am - F (major lift)
GRIND = [("A1", ["A3", "C4", "E4"]), ("F2", ["F3", "A3", "C4"]),
         ("C3", ["C4", "E4", "G4"]), ("G2", ["G3", "B3", "D4"])]
LIFT = [("C3", ["C4", "E4", "G4"]), ("G2", ["G3", "B3", "D4"]),
        ("A2", ["A3", "C4", "E4"]), ("F2", ["F3", "A3", "C4"])]

def music(dur=DUR):
    tempo = 96.0; beat = 60.0/tempo; bar = beat*4
    out = np.zeros(int(dur*SR) + SR)
    rng = np.random.default_rng(11)
    t = 0.0; bar_i = 0
    while t < dur:
        lift = t >= 29.2
        prog = LIFT if lift else GRIND
        root, chord = prog[bar_i % 4]
        inten = intensity(t + bar/2)
        for cn in chord:  # pad
            _add(out, tone(note(cn)/2, bar, 0.052*(0.4+0.6*inten), "pad"), t)
        for s8 in range(8):  # bass pulse on 8ths when driving
            bt = t + s8*beat/2
            if intensity(bt) > 0.40:
                _add(out, tone(note(root), beat*0.46, 0.16*inten, "bass"), bt)
        _add(out, tone(note(root), bar*0.9, 0.10, "bass"), t)
        # piano arpeggio 8ths (sparser than race video), density by intensity
        pat = [0, 1, 2, 1, 2, 1, 0, 1]
        for s8, ci in enumerate(pat):
            bt = t + s8*beat/2
            if intensity(bt) < 0.30 and s8 % 2 != 0:
                continue
            oct_up = 2 if s8 in (4,) else 1
            _add(out, tone(note(chord[ci])*oct_up, beat*1.5,
                           0.088*(0.35+0.65*intensity(bt)), "piano"), bt)
        # soft kick + hats only in the loud run / tableau
        for b in range(4):
            bt = t + b*beat
            if intensity(bt) > 0.55:
                n = int(0.15*SR); tt = np.arange(n)/SR
                f = 120*np.exp(-tt*24) + 48
                _add(out, np.sin(np.cumsum(2*np.pi*f/SR))*np.exp(-tt*15)*0.30*intensity(bt), bt)
            if intensity(bt) > 0.65:
                n = int(0.045*SR)
                noise = np.diff(np.concatenate([[0], rng.standard_normal(n)]))
                _add(out, noise*np.exp(-np.arange(n)/SR*95)*0.045*intensity(bt), bt+beat/2)
        t += bar; bar_i += 1
    # payoff chime arpeggio at moral + resolve
    for i, cn in enumerate(["C5", "E5", "G5", "C6"]):
        _add(out, tone(note(cn), 1.8, 0.10, "piano"), 29.75 + i*0.14)
    for i, cn in enumerate(["E5", "G5", "C6"]):
        _add(out, tone(note(cn), 2.4, 0.075, "piano"), 32.95 + i*0.24)
    out = out[:int(dur*SR)]
    fi = int(0.25*SR); out[:fi] *= np.linspace(0, 1, fi)
    fo = int(1.6*SR); out[-fo:] *= np.linspace(1, 0, fo)**1.3
    return out

def sfx(kind):
    rng = np.random.default_rng(abs(hash(kind)) % 9999)
    if kind in ("alarm", "alarm_soft"):
        # twin-bell metallic ring, ~1.4s, decaying strikes
        d = 1.45; n = int(d*SR); t = np.arange(n)/SR
        y = np.zeros(n)
        for k in range(22):
            at = k * 0.062
            i = int(at*SR); tt = t[:n-i]
            fr = 2093 if k % 2 == 0 else 2637
            y[i:] += (np.sin(2*np.pi*fr*tt) + 0.4*np.sin(2*np.pi*fr*2.76*tt)) \
                     * np.exp(-tt*38) * (0.16 if kind == "alarm" else 0.09)
        y *= np.minimum(1, t/0.01) * np.exp(-t*1.1)
        return y
    if kind == "click":  # snooze slam
        d = 0.22; n = int(d*SR); t = np.arange(n)/SR
        y = np.sin(2*np.pi*340*t)*np.exp(-t*46)
        y += rng.standard_normal(n)*np.exp(-t*70)*0.5
        return y * 0.30
    if kind == "rain":
        d = 5.5; n = int(d*SR); t = np.arange(n)/SR
        noise = rng.standard_normal(n)
        y = np.convolve(noise, np.ones(14)/14, mode="same") * 1.6
        env = np.minimum(1, t/0.5) * np.minimum(1, (d-t)/0.6)
        return y * env * 0.055
    if kind == "splash":
        d = 0.16; n = int(d*SR); t = np.arange(n)/SR
        noise = rng.standard_normal(n)
        y = np.convolve(noise, np.ones(5)/5, mode="same")
        return y * np.exp(-t*34) * 0.20
    if kind == "chirp":  # dawn bird, two-note
        y = np.zeros(int(0.7*SR))
        for at, f0, f1 in ((0.0, 3400, 4300), (0.24, 3900, 3100)):
            n = int(0.16*SR); tt = np.arange(n)/SR
            f = f0 + (f1-f0)*(tt/0.16)
            seg_y = np.sin(np.cumsum(2*np.pi*f/SR)) * np.sin(np.pi*tt/0.16)**2 * 0.055
            _add(y, seg_y, at)
        return y
    if kind == "chime":
        y = np.zeros(int(1.6*SR))
        for i, cn in enumerate(["G5", "C6"]):
            _add(y, tone(note(cn), 1.4, 0.07, "piano"), i*0.17)
        return y
    if kind == "step":
        d = 0.09; n = int(d*SR); t = np.arange(n)/SR
        y = np.sin(2*np.pi*80*t)*np.exp(-t*55)
        y += rng.standard_normal(n)*np.exp(-t*90)*0.32
        return y * 0.09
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
