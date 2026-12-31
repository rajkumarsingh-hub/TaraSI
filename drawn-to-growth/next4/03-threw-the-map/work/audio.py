"""Original procedural music + SFX + narration mix for #3 Threw the Map.
Music chosen by scenario activeness/theme (Raj rule):
 0-8s    confident/brash striding march (map throw, 'I know the way')
 8-14.5  striding continues, tension builds through sign 2 + bushes
 14.5-19 quiet listening (sparse pluck, owl) — learning theme enters
 19-23.5 humbling dip: music falls to near-silence in the mud
 23.5-29 warmth enters at the hand reach (major pad, soft piano)
 29-34.5 hopeful lift walking home
 34.5-39 calm resolve on moral/tableau
Ducked under narration throughout (envelope from chunk intervals).
Voice: edge-tts en-US-GuyNeural -12%, chunks trimmed & placed at scene times.
Sparse SFX: paper crumple/throw/catch, sign creaks, bush scratch, hat flop,
owl, mud squelch/splash, hand clasp, pull release, moral chime."""
import json, math, os, subprocess
import numpy as np
import scene

SR = 44100
DUR = scene.DUR
WORK = os.path.dirname(os.path.abspath(__file__))

def note(name):
    base = {"C":0,"D":2,"E":4,"F":5,"G":7,"A":9,"B":11}
    semi = base[name[0]] + (1 if "#" in name else 0) - (1 if "b" in name else 0)
    midi = 12*(int(name[-1])+1)+semi
    return 440.0*2**((midi-69)/12)

def tone(freq, dur, vol=0.2, kind="piano", attack=0.01):
    n = int(dur*SR); t = np.arange(n)/SR
    if kind == "piano":
        y = (np.sin(2*np.pi*freq*t)+0.42*np.sin(4*np.pi*freq*t)
             +0.16*np.sin(6*np.pi*freq*t)+0.06*np.sin(8*np.pi*freq*t))
        env = np.minimum(1,t/attack)*np.exp(-t*2.4)
    elif kind == "pad":
        y = np.sin(2*np.pi*freq*t)+0.35*np.sin(2*np.pi*freq*1.004*t)+0.2*np.sin(4*np.pi*freq*t)
        env = np.minimum(1,t/0.5)*np.minimum(1,(dur-t)/0.5)
    elif kind == "bass":
        y = np.sin(2*np.pi*freq*t)+0.3*np.sin(4*np.pi*freq*t)
        env = np.minimum(1,t/0.015)*np.exp(-t*2.0)
    elif kind == "pluck":
        y = np.sin(2*np.pi*freq*t)+0.5*np.sin(4*np.pi*freq*t)
        env = np.minimum(1,t/0.005)*np.exp(-t*5.0)
    elif kind == "brass":  # brash striding stab (saw-ish, lowpassed by harmonics falloff)
        y = sum(np.sin(2*np.pi*freq*k*t)/k**1.6 for k in range(1,7))
        env = np.minimum(1,t/0.03)*np.minimum(1,(dur-t)/0.08)*np.exp(-t*1.1)
    elif kind == "string":  # tense tremolo
        y = sum(np.sin(2*np.pi*freq*k*t)/k**1.3 for k in range(1,6))
        env = np.minimum(1,t/0.4)*np.minimum(1,(dur-t)/0.4)*(0.75+0.25*np.sin(2*np.pi*9*t))
    return y*env*vol

def _add(out, y, at):
    i = int(at*SR); j = min(len(out), i+len(y))
    if j > i: out[i:j] += y[:j-i]

def _env(t, keys):
    if t <= keys[0][0]: return keys[0][1]
    if t >= keys[-1][0]: return keys[-1][1]
    for (t0,v0),(t1,v1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            k = (t-t0)/(t1-t0); k = k*k*(3-2*k)
            return v0+(v1-v0)*k

# musical drive by story section
DRIVE = [(0,0.55),(3.5,0.8),(8,0.85),(12.5,0.95),(14.5,0.4),(17,0.35),
         (19.3,0.5),(20.2,0.06),(23.5,0.08),(24.5,0.45),(27,0.6),
         (29.5,0.85),(33,0.7),(35,0.42),(39,0.30)]
BRASH = [("D2",["D4","F#4","A4"]),("A1",["C#4","E4","A4"]),
         ("B1",["D4","F#4","B4"]),("G2",["D4","G4","B4"])]      # D major, confident
TENSE = [("D2",["D4","F4","A4"]),("A#1",["D4","F4","A#4"]),
         ("G2",["D4","G4","A#4"]),("A1",["C#4","E4","G4"])]     # minor tension
WARM  = [("G2",["D4","G4","B4"]),("D3",["D4","F#4","A4"]),
         ("A2",["C#4","E4","A4"]),("D3",["D4","F#4","A4"])]     # warm major lift

def music(dur=DUR):
    tempo = 112.0; beat = 60.0/tempo; bar = beat*4
    out = np.zeros(int(dur*SR)+SR); rng = np.random.default_rng(7)
    t = 0.0; bar_i = 0
    while t < dur:
        if t < 11.5: prog = BRASH
        elif t < 19.3: prog = TENSE
        elif t < 23.5: prog = TENSE
        else: prog = WARM
        root, chord = prog[bar_i % 4]
        inten = _env(t+bar/2, DRIVE)
        if inten > 0.03:
            for cn in chord:
                _add(out, tone(note(cn)/2, bar, 0.045*(0.4+0.6*inten), "pad"), t)
            if 11.5 <= t < 19.3:  # tension strings under bushes/listening
                _add(out, tone(note(chord[0]), bar, 0.020*inten, "string"), t)
            for s8 in range(8):   # striding bass 8ths
                bt = t+s8*beat/2
                if _env(bt, DRIVE) > 0.45:
                    _add(out, tone(note(root), beat*0.46, 0.15*_env(bt,DRIVE), "bass"), bt)
            _add(out, tone(note(root), bar*0.9, 0.09*max(inten,0.25), "bass"), t)
            # brash brass stabs on 1 & the 'and of 3' while ego strides
            if t < 14.5:
                for off in (0, beat*2.5):
                    if _env(t+off, DRIVE) > 0.5:
                        for cn in chord:
                            _add(out, tone(note(cn), beat*0.7, 0.030*_env(t+off,DRIVE), "brass"), t+off)
            pat = [0,1,2,1,2,1,0,1,0,1,2,1,2,1,2,1]
            for s16, ci in enumerate(pat):
                bt = t+s16*beat/4
                if _env(bt, DRIVE) < 0.35 and s16 % 4 != 0: continue
                oct_up = 2 if s16 in (6,14) else 1
                kind = "pluck" if 14.5 <= bt < 23.5 else "piano"
                _add(out, tone(note(chord[ci])*oct_up, beat*1.4,
                               0.075*(0.35+0.65*_env(bt,DRIVE)), kind), bt)
            for b in range(4):
                bt = t+b*beat
                if _env(bt, DRIVE) > 0.45:  # marching kick
                    n = int(0.15*SR); tt = np.arange(n)/SR
                    f = 125*np.exp(-tt*24)+48
                    _add(out, np.sin(np.cumsum(2*np.pi*f/SR))*np.exp(-tt*15)*0.30*_env(bt,DRIVE), bt)
                if _env(bt, DRIVE) > 0.6:
                    n = int(0.045*SR)
                    noise = np.diff(np.concatenate([[0], rng.standard_normal(n)]))
                    _add(out, noise*np.exp(-np.arange(n)/SR*95)*0.045*_env(bt,DRIVE), bt+beat/2)
        t += bar; bar_i += 1
    # single humbled piano note in the mud silence + warmth/moral chimes
    _add(out, tone(note("D4"), 2.4, 0.055, "piano"), 21.8)
    for i, cn in enumerate(["G4","B4","D5"]):
        _add(out, tone(note(cn), 1.8, 0.06, "piano"), 24.6+i*0.22)
    for i, cn in enumerate(["D5","F#5","A5","D6"]):
        _add(out, tone(note(cn), 2.4, 0.07, "piano"), 30.7+i*0.24)
    out = out[:int(dur*SR)]
    fi = int(0.3*SR); out[:fi] *= np.linspace(0,1,fi)
    fo = int(2.4*SR); out[-fo:] *= np.linspace(1,0,fo)**1.4
    return out

def sfx(kind):
    rng = np.random.default_rng(abs(hash(kind)) % 9999)
    if kind == "crumple":
        d=0.55; n=int(d*SR); t=np.arange(n)/SR
        y=np.convolve(rng.standard_normal(n), np.ones(3)/3, mode="same")
        env=np.zeros(n)
        for at in (0,0.09,0.2,0.31,0.42):
            i=int(at*SR); env[i:i+int(0.07*SR)] += np.exp(-np.arange(int(0.07*SR))/SR*60)
        return y*env*0.35
    if kind == "throw":
        d=0.8; n=int(d*SR); t=np.arange(n)/SR
        y=np.convolve(rng.standard_normal(n), np.ones(24)/24, mode="same")*4
        return y*np.sin(np.pi*t/d)**1.5*0.22
    if kind == "catch":
        d=0.25; n=int(d*SR); t=np.arange(n)/SR
        y=np.convolve(rng.standard_normal(n), np.ones(8)/8, mode="same")
        return y*np.exp(-t*26)*0.5
    if kind == "unfold":
        d=0.7; n=int(d*SR); t=np.arange(n)/SR
        y=np.convolve(rng.standard_normal(n), np.ones(4)/4, mode="same")
        env=np.sin(np.pi*t/d)**2*(0.6+0.4*np.sin(2*np.pi*7*t))
        return y*env*0.16
    if kind == "creak":
        d=0.6; n=int(d*SR); t=np.arange(n)/SR
        f=210+130*np.sin(2*np.pi*2.2*t)+40*np.sin(2*np.pi*13*t)
        y=np.sin(np.cumsum(2*np.pi*f/SR))+0.4*np.sin(2*np.cumsum(2*np.pi*f/SR))
        return y*np.sin(np.pi*t/d)**1.4*0.075
    if kind == "scratch":
        d=1.0; n=int(d*SR); t=np.arange(n)/SR
        y=np.diff(np.concatenate([[0],rng.standard_normal(n)]))
        env=np.zeros(n)
        for at in (0,0.18,0.4,0.62):
            i=int(at*SR); m=int(0.16*SR); env[i:i+m]+=np.sin(np.pi*np.arange(m)/m)
        return y*env*0.20
    if kind == "hat":
        d=0.35; n=int(d*SR); t=np.arange(n)/SR
        y=np.convolve(rng.standard_normal(n), np.ones(14)/14, mode="same")*3
        return y*np.exp(-t*20)*0.28
    if kind == "owl":
        y=np.zeros(int(1.5*SR))
        for at,fr in ((0,392),(0.55,370)):
            n=int(0.34*SR); t=np.arange(n)/SR
            seg=np.sin(2*np.pi*fr*t)*(1+0.15*np.sin(2*np.pi*fr*2*t))
            _add(y, seg*np.sin(np.pi*t/0.34)**1.5*0.10, at)
        return y
    if kind in ("squelch","pull","splash"):
        d=0.7 if kind!="splash" else 0.5; n=int(d*SR); t=np.arange(n)/SR
        y=np.convolve(rng.standard_normal(n), np.ones(30)/30, mode="same")*4.5
        f=160*np.exp(-t*6)+55
        y+=np.sin(np.cumsum(2*np.pi*f/SR))*0.5
        env=np.sin(np.pi*np.minimum(t/d,1))**1.2
        return y*env*(0.30 if kind=="squelch" else 0.24)
    if kind == "clasp":
        d=0.3; n=int(d*SR); t=np.arange(n)/SR
        y=np.sin(2*np.pi*180*t)*np.exp(-t*24)
        y+=np.convolve(rng.standard_normal(n),np.ones(6)/6,mode="same")*np.exp(-t*40)*0.6
        return y*0.30
    if kind == "chime":
        y=np.zeros(int(1.6*SR))
        for i,cn in enumerate(["A5","D6"]):
            _add(y, tone(note(cn),1.4,0.06,"piano"), i*0.16)
        return y
    return np.zeros(1)

# ---------------- narration ----------------
def _load_chunk(i):
    raw = subprocess.check_output(["ffmpeg","-v","error","-i",
        os.path.join(WORK,f"chunk{i}.mp3"),"-ar",str(SR),"-ac","1","-f","s16le","-"])
    y = np.frombuffer(raw, dtype=np.int16).astype(np.float64)/32768
    w = int(0.02*SR)
    rms = np.array([np.sqrt((y[j:j+w]**2).mean()) for j in range(0,len(y)-w,w)])
    idx = np.where(rms > 0.02)[0]
    a = max(0, idx[0]*w-int(0.06*SR)); b = min(len(y), (idx[-1]+1)*w+int(0.10*SR))
    y = y[a:b]
    f = int(0.012*SR); y[:f] *= np.linspace(0,1,f); y[-f:] *= np.linspace(1,0,f)
    return y

def voice_track():
    out = np.zeros(int(DUR*SR)); spans = []
    for i, (ts, text, _acc) in enumerate(scene.CHUNKS):
        y = _load_chunk(i)
        _add(out, y, ts); spans.append((ts, ts+len(y)/SR, text))
    return out, spans

def duck_envelope(spans, depth=0.24):
    """Music gain: depth during speech, 1.0 in pauses, smooth ramps."""
    n = int(DUR*SR); g = np.ones(n)
    for a, b, _ in spans:
        i0, i1 = int((a-0.12)*SR), int((b+0.25)*SR)
        g[max(0,i0):min(n,i1)] = depth
    # smooth with 90ms moving average
    k = int(0.09*SR); ker = np.ones(k)/k
    return np.convolve(np.pad(g,(k,k),mode="edge"), ker, mode="same")[k:-k]

def mix():
    mus = music()
    vox, spans = voice_track()
    # level voice to RMS ~ -19 dBFS over speech; music pauses ~14dB below that
    speech = np.concatenate([vox[int(a*SR):int(b*SR)] for a,b,_ in spans])
    vox *= 0.115/np.sqrt((speech**2).mean())
    g = duck_envelope(spans)
    # scale music so its unducked RMS sits ~13-15 dB below voice speech RMS
    mus_rms = np.sqrt((mus**2).mean())
    mus *= (0.115*10**(-21/20))/mus_rms
    out = vox + mus*g
    for (t, kind) in scene.EVENTS:
        _add(out, sfx(kind)*0.9, t)
    peak = np.max(np.abs(out))
    if peak > 0.94: out *= 0.94/peak
    info = {"spans": spans, "voice_rms_db": 20*np.log10(0.115),
            "music_pause_rms_db": 20*np.log10(0.115)-21}
    return out, info
