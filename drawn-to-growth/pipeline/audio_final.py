"""FINAL score for Drawn to Growth focus video — music chosen by scenario
activeness + theme (comparison/distraction race). Original procedural
composition only, no samples. Stereo, 34.0s.

Activeness arc (Raj: music based on scenario activeness + theme):
 0.0-1.0   hook crouch: tense sparse heartbeat pulse, anticipation
 1.0-6.5   launch/race: HIGH activeness, 156 BPM driving beat matched to
           running cadence (kick/snare/hats, bass 8ths, piano arp, motif)
 6.5-9.5   sideways look + stumble: beat falters/stutters, dissonant dip,
           tempo drags to half-time as he slows (activeness falls with him)
 9.5-13.0  recovery: thinner 132 BPM, tentative
 13.0-20.0 copying stride: syncopated/wrong-rhythm accents, frustrated
           minor-2nd grace notes, knee-drop silence dip at 17.6
 20.0-26.0 watching/cone: low activeness, thin pluck, heartbeat returns
 26.0-27.82 refocus/comeback: riser + snare roll, rising melody, 156 BPM
           returns stronger, activeness peaks
 27.82-29.5 finish: triumphant major hit, crowd, confetti pops, claps
 29.5-34.0 moral tableau: warm calm piano/pad resolve, tagline held
"""
import math
import numpy as np

SR = 48000
DUR = 34.0
rng = np.random.default_rng(20270101)
OUT = np.zeros((int(DUR * SR), 2))

def note(name):
    base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    semi = base[name[0]] + (1 if "#" in name else 0) - (1 if "b" in name else 0)
    midi = 12 * (int(name[-1]) + 1) + semi
    return 440.0 * 2 ** ((midi - 69) / 12)

def add(y, at, pan=0.0):
    i = int(at * SR); j = min(len(OUT), i + len(y))
    if j <= i: return
    seg = y[:j - i]
    OUT[i:j, 0] += seg * math.sqrt((1 - pan) / 2) * math.sqrt(2)
    OUT[i:j, 1] += seg * math.sqrt((1 + pan) / 2) * math.sqrt(2)

def tone(freq, dur, vol=0.2, kind="piano", attack=0.01, decay=2.4):
    n = int(dur * SR); t = np.arange(n) / SR
    if kind == "piano":
        y = (np.sin(2*np.pi*freq*t) + 0.42*np.sin(4*np.pi*freq*t)
             + 0.16*np.sin(6*np.pi*freq*t) + 0.05*np.sin(8*np.pi*freq*t))
        env = np.minimum(1, t/attack) * np.exp(-t*decay)
    elif kind == "pad":
        y = (np.sin(2*np.pi*freq*t) + 0.35*np.sin(2*np.pi*freq*1.004*t)
             + 0.18*np.sin(4*np.pi*freq*t))
        env = np.minimum(1, t/0.45) * np.minimum(1, np.maximum(0, dur-t)/0.45)
    elif kind == "bass":
        y = np.sin(2*np.pi*freq*t) + 0.32*np.sin(4*np.pi*freq*t) + 0.1*np.sin(6*np.pi*freq*t)
        env = np.minimum(1, t/0.012) * np.exp(-t*2.6)
    elif kind == "pluck":
        y = np.sin(2*np.pi*freq*t) + 0.5*np.sin(4*np.pi*freq*t)
        env = np.minimum(1, t/0.005) * np.exp(-t*5.5)
    elif kind == "brass":  # soft saw stack, lowpassed by harmonic rolloff
        y = sum(np.sin(2*np.pi*freq*k*t) / (k*k) for k in range(1, 7))
        env = np.minimum(1, t/0.06) * np.minimum(1, np.maximum(0, dur-t)/0.25)
    elif kind == "string":
        y = sum(np.sin(2*np.pi*freq*k*t + 0.15*np.sin(2*np.pi*5.2*t)) / (k**1.6)
                for k in range(1, 6))
        env = np.minimum(1, t/0.18) * np.minimum(1, np.maximum(0, dur-t)/0.3)
    return y * env * vol

def kick(vol=0.5, dur=0.22):
    n = int(dur*SR); t = np.arange(n)/SR
    f = 145*np.exp(-t*26) + 48
    return np.sin(np.cumsum(2*np.pi*f/SR)) * np.exp(-t*13) * vol

def snare(vol=0.28):
    n = int(0.16*SR); t = np.arange(n)/SR
    noise = rng.standard_normal(n)
    bp = np.convolve(noise, np.ones(5)/5, mode="same")
    body = np.sin(2*np.pi*190*t) * np.exp(-t*28) * 0.5
    return (bp*np.exp(-t*24) + body) * vol

def clap(vol=0.22):
    y = np.zeros(int(0.28*SR))
    for off in (0, 0.018, 0.036, 0.07):
        n = int(0.12*SR); t = np.arange(n)/SR
        noise = np.convolve(rng.standard_normal(n), np.ones(4)/4, mode="same")
        i = int(off*SR); y[i:i+n] += noise*np.exp(-t*30)
    return y * vol

def hat(vol=0.07, open_=False):
    d = 0.16 if open_ else 0.045
    n = int(d*SR); t = np.arange(n)/SR
    noise = np.diff(np.concatenate([[0], rng.standard_normal(n)]))
    return noise * np.exp(-t*(28 if open_ else 95)) * vol

def heartbeat(vol=0.42):
    y = np.zeros(int(0.42*SR))
    for off, v in ((0, 1.0), (0.17, 0.62)):
        n = int(0.16*SR); t = np.arange(n)/SR
        f = 68*np.exp(-t*18) + 42
        i = int(off*SR)
        y[i:i+n] += np.sin(np.cumsum(2*np.pi*f/SR))*np.exp(-t*16)*v
    return y * vol

# chords: race Dm Bb F C | frustrated Dm Dm Bb A | lift F C Dm Bb | warm F C Dm Bb
RACE = [("D2", ["D4","F4","A4"]), ("A#1", ["D4","F4","A#4"]),
        ("F2", ["F4","A4","C5"]), ("C3", ["E4","G4","C5"])]
FRUST = [("D2", ["D4","F4","A4"]), ("D2", ["D4","F4","G#4"]),
         ("A#1", ["D4","F4","A#4"]), ("A1", ["C#4","E4","A4"])]

def driving_bar(t0, bpm, root, chord, inten, syncopate=False, thin=False):
    beat = 60.0/bpm; bar = beat*4
    for cn in chord:
        add(tone(note(cn)/2, bar, 0.045*(0.4+0.6*inten), "pad"), t0, pan=-0.15)
    for b in range(4):
        bt = t0 + b*beat
        add(kick(0.46*inten), bt)
        if b in (1, 3):
            add(snare(0.30*inten), bt, pan=0.08)
            if inten > 0.8: add(clap(0.13*inten), bt, pan=-0.1)
        # hats: 8ths, 16ths when high activeness
        steps = 4 if (inten > 0.75 and not thin) else 2
        for s in range(steps):
            add(hat(0.055*inten*(1.0 if s % 2 == 0 else 0.65),
                    open_=(s == steps-1 and b == 3)),
                bt + s*beat/steps, pan=0.25 if s % 2 else -0.25)
    # bass 8ths (syncopated = wrong rhythm for copying beat)
    for s8 in range(8):
        bt = t0 + s8*beat/2 + (beat*0.18 if (syncopate and s8 % 2 == 1) else 0)
        if thin and s8 % 2 == 1: continue
        add(tone(note(root), beat*0.44, 0.20*inten, "bass"), bt)
    # piano arp 16ths
    pat = [0,1,2,1,2,1,0,1,0,1,2,1,2,1,2,1]
    for s16, ci in enumerate(pat):
        if thin and s16 % 2 == 1: continue
        bt = t0 + s16*beat/4 + (beat*0.12 if (syncopate and s16 % 4 == 2) else 0)
        oct_up = 2 if s16 in (6, 14) else 1
        add(tone(note(chord[ci])*oct_up, beat*1.3,
                 0.075*(0.35+0.65*inten), "piano"),
            bt, pan=(-0.3 if s16 % 2 == 0 else 0.3))

def build():
    # ---- 0.0-1.0 hook: heartbeat + sparse tense piano, rising tick ----
    for cn in ["D4","F4","A4"]:
        add(tone(note(cn)/2, 1.05, 0.035, "pad"), 0.0, pan=-0.1)
    add(heartbeat(0.40), 0.06)
    add(heartbeat(0.46), 0.55)
    add(tone(note("D5"), 0.7, 0.055, "piano"), 0.12, pan=0.2)
    add(tone(note("A4"), 0.6, 0.05, "piano"), 0.62, pan=-0.2)
    for i, tt in enumerate((0.78, 0.88, 0.96)):
        add(hat(0.05 + 0.02*i), tt)

    # ---- 1.0-6.5 launch/race: 156 BPM driving, activeness HIGH ----
    bpm = 156.0; bar = 60.0/bpm*4
    t = 1.0; i = 0
    add(kick(0.55), 1.0)  # launch impact with whistle
    while t < 6.5:
        root, chord = RACE[i % 4]
        driving_bar(t, bpm, root, chord, inten=0.92 if t > 1.6 else 0.8)
        # heroic motif on top every other bar
        if i % 2 == 0:
            for j, cn in enumerate(["D5","F5","A5"]):
                add(tone(note(cn), 0.5, 0.06, "string"), t + j*(60.0/bpm), pan=0.12)
        t += bar; i += 1

    # ---- 6.5-9.5 sideways/stumble: falter, stutter, dissonant dip, drag ----
    # last driving beats stutter and pitch-fall (detuned piano slide)
    for j, tt in enumerate((6.5, 6.73, 6.90)):
        add(kick(0.40 - 0.09*j), tt)
        add(hat(0.05), tt + 0.1, pan=0.2)
    for j, cn in enumerate(["A4","G#4","G4","F#4"]):  # chromatic fall = losing it
        add(tone(note(cn), 0.55, 0.085, "piano", decay=3.2), 6.55 + j*0.19,
            pan=0.25 - 0.15*j)
    add(tone(note("D#3"), 1.4, 0.10, "pad"), 7.3, pan=-0.15)   # dissonant dip
    add(tone(note("D3"), 1.4, 0.09, "pad"), 7.3, pan=0.15)
    # half-time drag ~78 BPM feel while he stumbles/recovers
    for tt in (7.45, 8.22, 8.95):
        add(kick(0.34), tt)
    add(snare(0.16), 8.22, pan=0.08)
    for j, cn in enumerate(["F4","E4","D4"]):
        add(tone(note(cn), 0.8, 0.06, "piano", decay=2.8), 7.9 + j*0.42, pan=-0.15)

    # ---- 9.5-13.0 recovery: thinner 132 BPM, tentative ----
    bpm = 132.0; bar = 60.0/bpm*4; t = 9.5; i = 0
    while t < 12.95:
        root, chord = RACE[i % 4]
        driving_bar(t, bpm, root, chord, inten=0.55, thin=True)
        t += bar; i += 1

    # ---- 13.0-20.0 copying: syncopated wrong rhythm, frustrated ----
    bpm = 140.0; bar = 60.0/bpm*4; t = 13.0; i = 0
    while t < 19.9:
        root, chord = FRUST[i % 4]
        inten = 0.62
        if 17.55 < t + bar and t < 18.3:
            inten = 0.30  # knee-drop hole
        driving_bar(t, bpm, root, chord, inten=inten, syncopate=True, thin=(i % 2 == 1))
        # minor-2nd grace-note stabs = frustration
        for tt in (t + bar*0.47, t + bar*0.97):
            if tt < 19.9 and not (17.55 < tt < 18.25):
                add(tone(note("E5"), 0.22, 0.045, "pluck"), tt, pan=0.3)
                add(tone(note("D#5"), 0.3, 0.05, "pluck"), tt + 0.07, pan=0.3)
        t += bar; i += 1
    # knee-drop: thud handled in SFX; brief near-silence then heartbeat
    add(heartbeat(0.34), 18.35)

    # ---- 20.0-26.0 watching/cone: LOW activeness, thin pluck + heartbeat ----
    bpm = 112.0; bar = 60.0/bpm*4; t = 20.0; i = 0
    while t < 25.95:
        root, chord = RACE[i % 4]
        for cn in chord:
            add(tone(note(cn)/2, bar, 0.032, "pad"), t, pan=-0.12)
        add(kick(0.26), t); add(kick(0.20), t + bar/2)
        add(snare(0.13), t + bar*0.75, pan=0.08)
        for s8 in range(0, 8, 2):
            add(tone(note(root), 0.4, 0.11, "bass"), t + s8*bar/8)
        for j, ci in enumerate([0, 2, 1, 2]):
            add(tone(note(chord[ci])*2, 0.7, 0.045, "pluck"),
                t + j*bar/4 + bar/8, pan=0.28 if j % 2 else -0.28)
        t += bar; i += 1
    add(heartbeat(0.36), 23.55)   # after cone: shame heartbeat
    add(heartbeat(0.40), 25.15)

    # ---- 26.0-27.82 refocus/comeback: riser, snare roll, rising melody ----
    bpm = 156.0; bar = 60.0/bpm*4
    driving_bar(26.0, bpm, *RACE[2], inten=0.95)
    # noise riser
    n = int(1.75*SR); tt = np.arange(n)/SR
    noise = np.convolve(rng.standard_normal(n), np.ones(24)/24, mode="same")
    add(noise * (tt/1.75)**2 * 0.14, 26.05)
    # accelerating snare roll into ribbon
    rt = 26.9; gap = 0.16
    while rt < 27.78:
        add(snare(0.10 + 0.16*(rt-26.9)/0.88), rt, pan=0.05)
        rt += gap; gap = max(0.045, gap*0.86)
    for j, cn in enumerate(["F5","G5","A5","C6"]):  # rising = eyes forward
        add(tone(note(cn), 0.65, 0.085, "string"), 26.1 + j*0.385, pan=0.12)
    add(kick(0.5), 27.55)

    # ---- 27.82-29.5 finish: triumphant major hit + celebration ----
    for cn in ["F3","A3","C4","F4"]:
        add(tone(note(cn), 1.7, 0.11, "brass"), 27.82)
    add(kick(0.55), 27.82); add(clap(0.26), 27.82, pan=-0.08); add(clap(0.24), 28.2, pan=0.1)
    for j, cn in enumerate(["F5","A5","C6","F6"]):
        add(tone(note(cn), 1.5, 0.095, "piano"), 27.86 + j*0.13, pan=-0.2 + 0.13*j)
    bpm = 156.0; beat = 60.0/bpm
    for b in range(4):
        bt = 28.2 + b*beat
        if bt < 29.45:
            add(kick(0.42), bt); add(clap(0.18), bt + beat/2, pan=0.12)
            add(hat(0.07, open_=True), bt + beat/2, pan=-0.2)
    for cn in ["F4","A4","C5"]:
        add(tone(note(cn)/2, 1.8, 0.05, "pad"), 27.82, pan=0.1)

    # ---- 29.5-34.0 moral tableau: warm calm resolve ----
    warm = [("F2", ["F4","A4","C5","E5"]), ("C3", ["E4","G4","C5","D5"]),
            ("D3", ["D4","F4","A4","C5"]), ("A#2", ["D4","F4","A#4","C5"])]
    t = 29.5
    for root, chord in warm:
        if t >= 34.0: break
        add(tone(note(root), 1.5, 0.09, "bass"), t)
        for k, cn in enumerate(chord):
            add(tone(note(cn), 1.9, 0.062, "piano", decay=1.7),
                t + k*0.16, pan=-0.25 + 0.16*k)
            add(tone(note(cn)/2, 1.6, 0.030, "pad"), t, pan=0.1)
        t += 1.55
    for j, cn in enumerate(["D5","F5","A5"]):  # moral chime 30.6
        add(tone(note(cn), 2.4, 0.075, "piano", decay=1.5), 30.62 + j*0.24,
            pan=-0.15 + 0.15*j)

    return OUT

# ---------------- SFX (synced, original) ----------------
def sfx(kind):
    if kind == "whistle":
        d = 0.42; t = np.arange(int(d*SR))/SR
        f = 2350 + 260*np.sin(2*np.pi*28*t)
        return np.sin(np.cumsum(2*np.pi*f/SR)) * np.minimum(1, t/0.02) * np.exp(-t*3.2) * 0.15
    if kind in ("thud", "stumble"):
        d = 0.42; n = int(d*SR); t = np.arange(n)/SR
        f = 105*np.exp(-t*15) + 44
        y = np.sin(np.cumsum(2*np.pi*f/SR))*np.exp(-t*11)
        y += rng.standard_normal(n)*np.exp(-t*42)*0.22
        if kind == "stumble":  # shoe scuff
            sc = np.convolve(rng.standard_normal(n), np.ones(30)/30, mode="same")
            y += sc * np.minimum(1, t/0.05) * np.exp(-t*6) * 0.5
        return y * (0.52 if kind == "thud" else 0.42)
    if kind == "cone":
        d = 0.55; n = int(d*SR); t = np.arange(n)/SR; y = np.zeros(n)
        for at, fr, v in ((0,840,0.20),(0.09,620,0.16),(0.2,470,0.12),(0.34,380,0.08)):
            i = int(at*SR); tt = t[:n-i]
            y[i:] += np.sin(2*np.pi*fr*tt)*np.exp(-tt*22)*v
        return y + rng.standard_normal(n)*np.exp(-t*30)*0.10
    if kind == "ribbon":
        d = 0.5; n = int(d*SR); t = np.arange(n)/SR
        noise = np.convolve(rng.standard_normal(n), np.ones(6)/6, mode="same")
        return noise * np.minimum(1, t/0.01) * np.exp(-t*7) * 0.5
    if kind == "cheer":
        d = 2.7; n = int(d*SR); t = np.arange(n)/SR
        noise = np.convolve(rng.standard_normal(n), np.ones(90)/90, mode="same") * 3.2
        env = np.minimum(1, t/0.3) * np.exp(-t*1.05)
        return noise * env * (0.8 + 0.2*np.sin(2*np.pi*7*t)) * 0.17
    if kind == "confetti":
        y = np.zeros(int(1.1*SR))
        for _ in range(26):
            at = rng.uniform(0, 0.85); i = int(at*SR)
            n = int(0.03*SR); t = np.arange(n)/SR
            y[i:i+n] += rng.standard_normal(n)*np.exp(-t*120)*rng.uniform(0.05, 0.14)
        return y
    if kind == "step":
        d = 0.09; n = int(d*SR); t = np.arange(n)/SR
        return (np.sin(2*np.pi*82*t)*np.exp(-t*55)
                + rng.standard_normal(n)*np.exp(-t*90)*0.35) * 0.085
    if kind == "chime":
        y = np.zeros(int(1.4*SR))
        for i, cn in enumerate(["A5","D6"]):
            n = int(1.2*SR); seg = tone(note(cn), 1.2, 0.06, "piano")
            j = int(i*0.16*SR); y[j:j+len(seg)] += seg[:len(y)-j]
        return y
    return np.zeros(1)

def mix(events):
    build()
    for (t, kind) in events:
        pan = 0.0
        if kind == "step": pan = 0.18
        if kind == "cone": pan = -0.25
        if kind == "cheer": pan = 0.0
        add(sfx(kind), t, pan=pan)
    add(sfx("confetti"), 27.88, pan=0.15)
    add(sfx("confetti"), 28.25, pan=-0.15)
    # activeness trim (measured): watching section sits clearly below
    # race/copying; recovery lifted slightly. Smooth 0.25s ramps.
    for (a, b, g) in ((9.5, 13.0, 1.15), (20.0, 26.0, 0.72)):
        i0, i1 = int(a*SR), int(b*SR); ramp = int(0.25*SR)
        env = np.full(i1-i0, g)
        env[:ramp] = np.linspace(1.0, g, ramp)
        env[-ramp:] = np.linspace(g, 1.0, ramp)
        OUT[i0:i1] *= env[:, None]
    # master fades
    fi = int(0.12*SR); OUT[:fi] *= np.linspace(0, 1, fi)[:, None]
    fo = int(2.0*SR); OUT[-fo:] *= (np.linspace(1, 0, fo)**1.35)[:, None]
    peak = np.max(np.abs(OUT))
    if peak > 0.92:
        OUT[:] *= 0.92/peak
    return OUT
