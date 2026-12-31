"""Original procedural music + sparse SFX for Red Scarf (music only).
Gentle piano/pad in A minor -> C major warmth; soft swell at the return
(29.4s), warm resolve on tableau. Wind, soft snow steps, cup clink, chime.
No narration, no samples.
"""
import math
import numpy as np

SR = 44100
DUR = 38.0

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
        env = np.minimum(1, t/0.9) * np.minimum(1, (dur-t)/0.9)
    elif kind == "bass":
        y = np.sin(2*np.pi*freq*t) + 0.3*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.02) * np.exp(-t*1.4)
    return y * env * vol

def _add(out, y, at):
    i = int(at * SR); j = min(len(out), i + len(y))
    if j > i:
        out[i:j] += y[:j-i]

def intensity(t):
    """Emotional arc: cold sparse -> tender wrap -> lonely seasons ->
    duck before return -> soft swell -> warm tableau."""
    if t < 6.8: return 0.34
    if t < 9.6: return 0.34 + 0.18 * (t - 6.8) / 2.8
    if t < 13.4: return 0.52 - 0.20 * (t - 9.6) / 3.8      # softens for wrap
    if t < 16.2: return 0.32 + 0.30 * (t - 13.4) / 2.8      # small runs warm
    if t < 23.4: return 0.62 - 0.34 * (t - 16.2) / 7.2      # seasons, lonely
    if t < 29.2: return 0.28 + 0.10 * (t - 23.4) / 5.8      # older, colder
    if t < 29.7: return 0.38 - 0.20 * (t - 29.2) / 0.5      # held breath
    if t < 33.6: return 0.18 + 0.72 * (t - 29.7) / 3.9      # swell at return
    return 0.90 - 0.38 * min(1.0, (t - 33.6) / 4.4)         # warm resolve

# Am - F - C - G (winter) ; return lift C - G - Am - F with major melody
WINTER = [("A2", ["A3", "C4", "E4"]), ("F2", ["F3", "A3", "C4"]),
          ("C3", ["C4", "E4", "G4"]), ("G2", ["G3", "B3", "D4"])]
RETURN = [("C3", ["C4", "E4", "G4"]), ("G2", ["G3", "B3", "D4"]),
          ("A2", ["A3", "C4", "E4"]), ("F2", ["F3", "A3", "C4"])]
# sparse original piano melody, one phrase per 2 bars (bar, beat, note)
MELODY = [(0,0,"E5"),(0,2,"C5"),(1,0,"A4"),(1,3,"C5"),
          (2,0,"E5"),(2,2,"G5"),(3,1,"E5"),(3,3,"D5"),
          (4,0,"C5"),(4,2,"A4"),(5,0,"F4"),(5,2,"A4"),
          (6,0,"G4"),(6,3,"B4"),(7,0,"E5")]

def music(dur=DUR):
    tempo = 72.0; beat = 60.0/tempo; bar = beat*4
    out = np.zeros(int(dur*SR) + SR)
    t = 0.0; bar_i = 0
    while t < dur:
        lift = t >= 29.7
        prog = RETURN if lift else WINTER
        root, chord = prog[bar_i % 4]
        inten = intensity(t + bar/2)
        for cn in chord:  # pad
            _add(out, tone(note(cn), bar, 0.055*(0.35+0.65*inten), "pad"), t)
        _add(out, tone(note(root), bar*0.95, 0.11*(0.4+0.6*inten), "bass"), t)
        _add(out, tone(note(root)*1.5, beat*1.8, 0.05*inten, "bass"), t + beat*2)
        # gentle piano arpeggio, eighth notes, sparse when cold
        pat = [0, 1, 2, 1, 0, 1, 2, 1]
        for s8, ci in enumerate(pat):
            bt = t + s8*beat/2
            if intensity(bt) < 0.42 and s8 % 2 == 1:
                continue
            _add(out, tone(note(chord[ci])*2, beat*1.6,
                           0.062*(0.35+0.65*intensity(bt)), "piano"), bt)
        t += bar; bar_i += 1
    # melody phrases, repeated with lift octave at return
    for rep, t_off in enumerate((0.85, 0.85 + 8*bar, 0.85 + 16*bar)):
        for (b, bt, cn) in MELODY:
            at = t_off + b*bar + bt*beat
            if at >= dur - 1.5: continue
            vol = 0.105 * (0.45 + 0.55*intensity(at))
            _add(out, tone(note(cn), 2.4, vol, "piano"), at)
    # return swell: warm pad crescendo + chime arpeggio
    for i, cn in enumerate(["C5", "E5", "G5", "C6"]):
        _add(out, tone(note(cn), 2.6, 0.085, "piano"), 29.85 + i*0.17)
    for cn in ["C4", "E4", "G4", "C5"]:
        _add(out, tone(note(cn), 4.2, 0.045, "pad"), 29.7)
    # moral chime
    for i, cn in enumerate(["E5", "G5", "C6"]):
        _add(out, tone(note(cn), 2.4, 0.075, "piano"), 34.25 + i*0.22)
    out = out[:int(dur*SR)]
    fi = int(0.5*SR); out[:fi] *= np.linspace(0, 1, fi)
    fo = int(2.6*SR); out[-fo:] *= np.linspace(1, 0, fo)**1.4
    return out

def wind(dur=DUR):
    """Filtered noise wind, stronger in winter, calms at tableau."""
    rng = np.random.default_rng(31)
    n = int(dur*SR)
    noise = rng.standard_normal(n)
    # heavy lowpass via cumulative smoothing (two passes)
    k = 900
    y = np.convolve(noise, np.ones(k)/k, mode="same")
    y = np.convolve(y, np.ones(k)/k, mode="same")
    y /= (np.max(np.abs(y)) + 1e-9)
    t = np.arange(n)/SR
    gust = 0.55 + 0.45*np.sin(2*np.pi*0.07*t + 1.2*np.sin(2*np.pi*0.023*t))
    env = np.ones(n)
    for i, tt in enumerate(t):
        if tt < 18.8: e = 0.085
        elif tt < 21.7: e = 0.085 - 0.05*(tt-18.8)/2.9     # spring calm
        elif tt < 23.4: e = 0.035 + 0.06*(tt-21.7)/1.7     # winter returns
        elif tt < 29.4: e = 0.095                          # coldest
        elif tt < 34.0: e = 0.095 - 0.065*(tt-29.4)/4.6    # warmth
        else: e = 0.030
        env[i] = e
    fi = int(0.8*SR); env[:fi] *= np.linspace(0, 1, fi)
    fo = int(2.6*SR); env[-fo:] *= np.linspace(1, 0, fo)
    return y * gust * env

def sfx(kind):
    rng = np.random.default_rng(abs(hash(kind)) % 9999)
    if kind == "step":   # soft snow crunch
        d = 0.16; n = int(d*SR); t = np.arange(n)/SR
        noise = np.convolve(rng.standard_normal(n), np.ones(24)/24, mode="same")
        y = noise*np.exp(-t*26)*0.9 + np.sin(2*np.pi*74*t)*np.exp(-t*40)*0.35
        return y * 0.11
    if kind == "scarf":  # soft fabric whoosh
        d = 1.6; n = int(d*SR); t = np.arange(n)/SR
        noise = np.convolve(rng.standard_normal(n), np.ones(160)/160, mode="same")
        env = np.sin(np.pi*np.minimum(1, t/d))**2
        return noise * env * 0.55
    if kind in ("cup", "cup_clink"):
        d = 0.7; n = int(d*SR); t = np.arange(n)/SR
        y = np.zeros(n)
        for fr, v in ((2630, 0.16), (3520, 0.10), (4690, 0.05)):
            y += np.sin(2*np.pi*fr*t)*np.exp(-t*16)*v
        if kind == "cup_clink":
            y2 = np.zeros(n)
            for fr, v in ((2960, 0.13), (3950, 0.08)):
                y2 += np.sin(2*np.pi*fr*t)*np.exp(-t*18)*v
            y[ int(0.09*SR): ] += y2[: n-int(0.09*SR) ]
        return y
    if kind in ("chime", "chime_soft"):
        y = np.zeros(int(1.8*SR))
        notes = ["G5", "C6"] if kind == "chime" else ["E5", "G5"]
        for i, cn in enumerate(notes):
            _add(y, tone(note(cn), 1.5, 0.065, "piano"), i*0.18)
        return y
    return np.zeros(1)

def mix(events, dur=DUR):
    out = music(dur) + wind(dur)
    full = np.zeros(int(dur*SR) + SR)
    full[:len(out)] += out
    for (t, kind) in events:
        if kind == "wind":
            continue
        _add(full, sfx(kind), t)
    full = full[:int(dur*SR)]
    peak = np.max(np.abs(full))
    if peak > 0.94:
        full *= 0.94/peak
    return full
