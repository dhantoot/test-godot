#!/usr/bin/env python3
"""Synthesizes every PITBORN sound from scratch (no samples, no licences).

Run:  python3 tools/gen_sfx.py   (from the pitborn folder; needs numpy)
Writes 16-bit mono WAVs into sfx/.
"""
import os
import wave

import numpy as np

SR = 22050
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sfx")
rng = np.random.default_rng(7)


# ---------------------------------------------------------------- helpers
def n_of(dur):
    return int(SR * dur)


def tt(dur):
    return np.arange(n_of(dur)) / SR


def noise(dur):
    return rng.uniform(-1.0, 1.0, n_of(dur))


def env(dur, attack=0.004, decay=0.2):
    t = tt(dur)
    a = np.clip(t / max(attack, 1e-5), 0, 1)
    d = np.exp(-np.maximum(t - attack, 0) / max(decay, 1e-5))
    return a * d


def lowpass(x, cutoff):
    """One-pole low-pass; cutoff may be a float or an array (sweeps)."""
    cut = np.broadcast_to(np.asarray(cutoff, dtype=float), x.shape)
    alpha = 1.0 - np.exp(-2.0 * np.pi * cut / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc += alpha[i] * (x[i] - acc)
        y[i] = acc
    return y


def highpass(x, cutoff):
    return x - lowpass(x, cutoff)


def bandpass(x, lo, hi):
    return lowpass(highpass(x, lo), hi)


def sweep(f0, f1, dur, shape="exp"):
    t = tt(dur)
    if shape == "exp":
        f = f0 * (f1 / f0) ** (t / dur)
    else:
        f = f0 + (f1 - f0) * (t / dur)
    return f


def osc(freq, dur, kind="sine", duty=0.5):
    f = np.broadcast_to(np.asarray(freq, dtype=float), (n_of(dur),))
    ph = np.cumsum(f) / SR
    frac = ph % 1.0
    if kind == "sine":
        return np.sin(2 * np.pi * ph)
    if kind == "square":
        return np.where(frac < duty, 1.0, -1.0)
    if kind == "saw":
        return 2.0 * frac - 1.0
    if kind == "tri":
        return 4.0 * np.abs(frac - 0.5) - 1.0
    raise ValueError(kind)


def grit(dur, density=180, start=0.0, end=None, level=0.6):
    """Sparse sand-grain clicks."""
    x = np.zeros(n_of(dur))
    end = dur if end is None else end
    count = int(density * (end - start))
    for _ in range(count):
        p = int(rng.uniform(start, end) * SR)
        ln = int(rng.uniform(0.002, 0.006) * SR)
        if p + ln >= len(x):
            continue
        x[p:p + ln] += rng.uniform(-1, 1, ln) * np.exp(-np.arange(ln) / (ln / 4)) * rng.uniform(0.3, 1.0)
    return highpass(x, 1800) * level


def pad(x, dur):
    out = np.zeros(n_of(dur))
    out[:min(len(x), len(out))] += x[:len(out)]
    return out


def place(dst, src, at):
    p = int(at * SR)
    end = min(len(dst), p + len(src))
    if end > p:
        dst[p:end] += src[: end - p]
    return dst


def drive(x, amount=2.0):
    return np.tanh(x * amount) / np.tanh(amount)


def note(name):
    names = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
    pitch, octave = name[:-1], int(name[-1])
    midi = 12 * (octave + 1) + names[pitch]
    return 440.0 * 2 ** ((midi - 69) / 12)


def pluck(freq, dur, kind="square", duty=0.25, decay=0.15, cutoff=3500):
    x = osc(freq, dur, kind, duty) * env(dur, 0.003, decay)
    return lowpass(x, cutoff)


def save(name, x, peak=0.89):
    x = np.asarray(x, dtype=float)
    fade = min(len(x), int(0.004 * SR))
    if fade > 0:
        x[-fade:] *= np.linspace(1, 0, fade)
    m = np.max(np.abs(x)) or 1.0
    x = x / m * peak
    data = (x * 32767).astype("<i2").tobytes()
    os.makedirs(OUT, exist_ok=True)
    with wave.open(os.path.join(OUT, name + ".wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data)


# ---------------------------------------------------------------- sounds
def flick():
    d = 0.32
    whoosh = bandpass(noise(d), sweep(400, 2600, d), sweep(1500, 6000, d)) * env(d, 0.012, 0.09)
    thup = osc(sweep(220, 70, 0.07), 0.07) * env(0.07, 0.001, 0.03)
    x = pad(whoosh * 1.4, d) + grit(d, 220, 0.03, 0.26, 0.9)
    place(x, thup * 0.9, 0.0)
    return drive(x, 1.6)


def sand_hit():
    d = 0.22
    thud = osc(sweep(140, 55, 0.08), 0.08) * env(0.08, 0.001, 0.035)
    body = lowpass(noise(d), 900) * env(d, 0.002, 0.05)
    x = pad(thud, d) + body * 1.2 + grit(d, 260, 0.0, 0.18, 0.8)
    return drive(x, 2.2)


def loose():
    d = 0.5
    slide = bandpass(noise(d), sweep(2400, 300, d), sweep(5000, 900, d)) * env(d, 0.01, 0.22)
    whoop = osc(sweep(760, 230, 0.32), 0.32, "tri") * env(0.32, 0.01, 0.12) * 0.35
    x = slide * 1.3 + grit(d, 300, 0.0, 0.4, 0.7)
    place(x, whoop, 0.02)
    return drive(x, 1.8)


def snap(heavy=True):
    d = 0.2 if heavy else 0.12
    click = highpass(noise(0.006), 2500) * np.linspace(1, 0, n_of(0.006))
    ring = (osc(2300, 0.05) + 0.6 * osc(3600, 0.05)) * env(0.05, 0.0005, 0.012)
    x = pad(click * 1.6, d)
    place(x, ring * 0.8, 0.0)
    if heavy:
        thump = osc(sweep(150, 55, 0.11), 0.11) * env(0.11, 0.001, 0.045)
        place(x, thump * 1.3, 0.003)
        place(x, highpass(noise(0.006), 3000) * 0.7, 0.045)  # double clack
    return drive(x, 3.0 if heavy else 2.0)


def thrash():
    d = 0.24
    scratch = bandpass(noise(d), 900, 3200) * (0.55 + 0.45 * np.sign(np.sin(2 * np.pi * 28 * tt(d))))
    x = scratch * env(d, 0.01, 0.09) + grit(d, 200, 0, 0.2, 0.5)
    return drive(x, 2.0)


def gulp():
    d = 0.55
    x = np.zeros(n_of(d))
    place(x, grit(0.08, 500, 0, 0.07, 1.0), 0.0)  # crunch
    for i, (at, f0) in enumerate([(0.05, 320), (0.22, 260)]):
        g = 0.16
        f = sweep(f0, 95, g) * (1 + 0.08 * np.sin(2 * np.pi * 30 * tt(g)))
        glug = osc(f, g) * env(g, 0.005, 0.06)
        place(x, glug * 1.2, at)
        place(x, lowpass(noise(0.08), 700) * env(0.08, 0.002, 0.03) * 0.5, at + 0.02)
    return drive(x, 2.5)


def ripple(heavy):
    if heavy:
        d = 0.22
        x = osc(sweep(75, 40, d), d) * env(d, 0.003, 0.07) + lowpass(noise(d), 250) * env(d, 0.002, 0.05) * 0.6
        return drive(x, 2.0)
    d = 0.06
    x = osc(950, d, "tri") * env(d, 0.001, 0.012) + highpass(noise(d), 3000) * env(d, 0.001, 0.006) * 0.4
    return x


def bird_warn():
    d = 0.75
    x = np.zeros(n_of(d))
    for at in (0.0, 0.11):  # wing flaps
        place(x, lowpass(noise(0.07), 600) * env(0.07, 0.004, 0.025) * 0.9, at)
    s = 0.5
    mod = np.sin(2 * np.pi * 70 * tt(s)) * 3.5
    car_f = sweep(2600, 1300, s) * (1 + 0.04 * mod)
    screech = osc(car_f, s, "saw") * env(s, 0.02, 0.2)
    screech = drive(bandpass(screech, 900, 5000) * 2.0, 2.5)
    place(x, screech * 0.9, 0.2)
    return x


def peck():
    d = 0.35
    boom = osc(sweep(180, 38, 0.22), 0.22) * env(0.22, 0.001, 0.08)
    crunch = bandpass(noise(0.12), 400, 3000) * env(0.12, 0.001, 0.03)
    x = pad(boom * 1.4, d)
    place(x, crunch, 0.0)
    place(x, grit(0.25, 400, 0, 0.2, 0.9), 0.01)
    return drive(x, 3.5)


def hurt():
    d = 0.38
    x = osc(sweep(150, 70, d), d, "square") * env(d, 0.004, 0.14)
    x = lowpass(x, 1400) + lowpass(noise(d), 500) * env(d, 0.001, 0.05)
    return drive(x, 3.0)


def chime(notes, step, tail=0.35, kind="sine"):
    d = step * len(notes) + tail
    x = np.zeros(n_of(d))
    for i, nm in enumerate(notes):
        f = note(nm)
        ln = tail + step
        tone = (osc(f, ln, kind) + 0.35 * osc(f * 2, ln) + 0.15 * osc(f * 3, ln)) * env(ln, 0.003, tail * 0.45)
        place(x, tone, i * step)
    return x


def hunker():
    d = 0.4
    x = lowpass(noise(d), sweep(1500, 180, d)) * env(d, 0.015, 0.15) * 1.5
    place(x, osc(sweep(110, 50, 0.12), 0.12) * env(0.12, 0.002, 0.05), 0.12)
    return drive(x, 1.8)


def overheat():
    d = 0.8
    hiss = highpass(noise(d), 3000) * env(d, 0.02, 0.35)
    whistle = osc(sweep(1600, 2600, d), d) * env(d, 0.05, 0.3) * 0.25
    x = hiss + whistle + grit(d, 120, 0.0, 0.6, 0.6)
    return drive(x, 1.5)


def too_hot():
    d = 0.16
    return lowpass(osc(190, d, "square") * env(d, 0.002, 0.07), 1800)


def stinger(notes, step, tail, duty=0.25, drums=False):
    d = step * len(notes) + tail
    x = np.zeros(n_of(d))
    for i, nm in enumerate(notes):
        last = i == len(notes) - 1
        ln = tail if last else step * 1.6
        tone = pluck(note(nm), ln, "square", duty, tail * 0.5 if last else step, 4500)
        tone += 0.4 * pluck(note(nm) * 2.0, ln, "tri", 0.5, step, 6000)
        place(x, tone, i * step)
    if drums:
        for at in (0.0, step * 2):
            place(x, osc(sweep(160, 50, 0.15), 0.15) * env(0.15, 0.001, 0.06) * 1.4, at)
    sparkle = highpass(noise(d), 6000) * env(d, 0.01, d * 0.4) * 0.12
    return drive(x + sparkle, 1.4)


def ui_tap():
    d = 0.05
    return osc(1300, d, "tri") * env(d, 0.001, 0.012) + highpass(noise(d), 4000) * env(d, 0.0005, 0.004) * 0.5


def escape():
    return stinger(["E5", "C5", "A4"], 0.09, 0.25, 0.5)


def music():
    """8 bars of A-minor desert groove at 112 bpm, loops seamlessly."""
    bpm = 112
    beat = 60.0 / bpm
    bars = 8
    total = beat * 4 * bars
    x = np.zeros(n_of(total) + n_of(2.0))  # tail wraps to the start
    kick = osc(sweep(130, 42, 0.25), 0.25) * env(0.25, 0.001, 0.09)
    snare = bandpass(noise(0.2), 900, 6000) * env(0.2, 0.001, 0.06) + pad(osc(190, 0.08) * env(0.08, 0.001, 0.03) * 0.5, 0.2)
    hat = highpass(noise(0.05), 7000) * env(0.05, 0.001, 0.012)
    shaker = highpass(noise(0.09), 5000) * env(0.09, 0.02, 0.02)
    bass_line = ["A2", "A2", "C3", "A2", "G2", "G2", "E2", "G2"]
    lead_a = ["A4", None, "C5", "D5", "E5", None, "D5", "C5", "A4", None, "G4", "A4", "C5", None, None, None]
    lead_b = ["E5", None, "G5", "E5", "D5", None, "C5", "D5", "E5", None, "D5", "C5", "A4", None, None, None]
    for bar in range(bars):
        b0 = bar * 4 * beat
        for at in ([0, 1.5, 2, 3.25] if bar % 2 else [0, 2, 2.5]):
            place(x, kick * 0.95, b0 + at * beat)
        for at in (1, 3):
            place(x, snare * 0.55, b0 + at * beat)
        for i in range(8):
            place(x, (hat if i % 2 else shaker) * (0.22 if i % 2 else 0.16), b0 + i * beat / 2)
        root = note(bass_line[bar])
        for i in range(8):
            f = root * (2.0 if i in (3, 7) else 1.0)
            tone = lowpass(osc(f, beat * 0.45, "saw"), 700) * env(beat * 0.45, 0.003, 0.12)
            place(x, tone * 0.55, b0 + i * beat / 2)
        if bar >= 2:
            lead = lead_a if bar % 2 == 0 else lead_b
            if bar >= 6:
                lead = lead_b if bar % 2 == 0 else lead_a
            for i, nm in enumerate(lead):
                if nm is None:
                    continue
                f = note(nm)
                ln = beat * 0.5
                tone = pluck(f, ln, "square", 0.3, 0.11, 3200) + 0.3 * pluck(f * 2.0, ln, "tri", 0.5, 0.06, 5000)
                place(x, tone * 0.32, b0 + i * beat / 4)
                place(x, tone * 0.1, b0 + i * beat / 4 + beat * 0.75)  # echo
    loop = x[: n_of(total)].copy()
    tail = x[n_of(total):]
    loop[: len(tail)] += tail
    return drive(loop * 0.9, 1.3)


def wind():
    """Soft desert wind, 8 s seamless loop."""
    d = 8.0
    n = n_of(d)
    base = noise(d + 1.0)
    w = lowpass(lowpass(base, 400), 600)
    t = tt(d + 1.0)
    swell = 0.55 + 0.45 * np.sin(2 * np.pi * t / 4.0) * np.sin(2 * np.pi * t / 8.0 + 1.0)
    w = w * swell
    out = w[:n].copy()
    fade = n_of(1.0)
    ramp = np.linspace(0, 1, fade)
    out[:fade] = out[:fade] * ramp + w[n:n + fade] * (1 - ramp)
    return out


# ------------------------------------------------- new bugs (Dec 24 upgrade)
def curl():
    """Pill Bug rolls into a ball: a quick clicky roll-up."""
    d = 0.3
    x = np.zeros(n_of(d))
    for i in range(6):
        at = 0.02 + i * 0.03
        place(x, (osc(1800 - i * 150, 0.02, "tri") * env(0.02, 0.0005, 0.005)) * 0.6, at)
    place(x, osc(sweep(260, 120, 0.12), 0.12) * env(0.12, 0.002, 0.05), 0.18)
    return drive(x, 1.8)


def crack_tap():
    """A knock on the armored shell."""
    d = 0.09
    knock = osc(sweep(900, 600, d), d, "tri") * env(d, 0.0005, 0.02)
    click = highpass(noise(d), 2500) * env(d, 0.0005, 0.004)
    return drive(knock + click * 0.8, 2.5)


def shell_break():
    d = 0.5
    x = pad(grit(0.3, 900, 0.0, 0.25, 1.2), d)
    place(x, osc(sweep(220, 60, 0.2), 0.2) * env(0.2, 0.001, 0.07) * 1.3, 0.0)
    place(x, highpass(noise(0.01), 2000) * 1.2, 0.0)
    place(x, highpass(noise(0.01), 2600) * 0.9, 0.05)
    return drive(x, 3.0)


def bubble():
    """Bombardier ripple: a wet bubbling pulse."""
    d = 0.12
    f = sweep(400, 1200, d)
    return osc(f, d) * env(d, 0.004, 0.035)


def acid():
    """Boiling spray: a pop then a hiss."""
    d = 0.7
    pop = osc(sweep(500, 120, 0.06), 0.06) * env(0.06, 0.0005, 0.02)
    hiss = bandpass(noise(d), 2500, 9000) * env(d, 0.01, 0.25)
    sizzle = grit(d, 500, 0.05, 0.6, 0.9)
    x = hiss * 1.2 + sizzle
    place(x, pop * 1.5, 0.0)
    return drive(x, 2.2)


def spider_thud():
    """A spider landing from a hop: a sharp, heavy thump."""
    d = 0.25
    x = osc(sweep(110, 35, d), d) * env(d, 0.001, 0.06) * 1.4
    x += lowpass(noise(d), 400) * env(d, 0.0005, 0.02) * 0.8
    return drive(x, 3.0)


def spider_warn():
    """Crouch telegraph: a dry rising rattle."""
    d = 0.6
    t = tt(d)
    rattle = bandpass(noise(d), 1500, 6000) * (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * sweep(18, 45, d) * t)))
    tone = osc(sweep(300, 700, d), d, "saw") * 0.25
    x = (rattle + lowpass(tone, 2000)) * env(d, 0.05, 0.4)
    return drive(x, 2.0)


def bite():
    d = 0.35
    x = pad(snap(True), d) * 0.8
    place(x, osc(sweep(400, 90, 0.2), 0.2, "square") * env(0.2, 0.002, 0.07) * 0.6, 0.02)
    place(x, lowpass(noise(0.15), 1200) * env(0.15, 0.001, 0.04), 0.0)
    return drive(x, 3.0)


def amber():
    return chime(["A5", "E6", "A6"], 0.06, 0.5)


def acid_ready():
    return chime(["E5", "G#5", "B5"], 0.05, 0.3, "tri")


NEW_SOUNDS = {
    "curl": curl,
    "crack_tap": crack_tap,
    "shell_break": shell_break,
    "bubble": bubble,
    "acid": acid,
    "spider_thud": spider_thud,
    "spider_warn": spider_warn,
    "bite": bite,
    "amber": amber,
    "acid_ready": acid_ready,
}


SOUNDS = {
    "flick": flick,
    "sand_hit": sand_hit,
    "loose": loose,
    "snap": lambda: snap(True),
    "snap_miss": lambda: snap(False),
    "thrash": thrash,
    "gulp": gulp,
    "ripple_light": lambda: ripple(False),
    "ripple_heavy": lambda: ripple(True),
    "bird_warn": bird_warn,
    "peck": peck,
    "hurt": hurt,
    "safe": lambda: chime(["E6", "B6"], 0.07, 0.4),
    "hunker": hunker,
    "overheat": overheat,
    "too_hot": too_hot,
    "perk_open": lambda: stinger(["C5", "E5", "G5", "C6"], 0.06, 0.35, 0.25),
    "perk_pick": lambda: chime(["G5", "C6", "E6"], 0.05, 0.45),
    "wave_start": lambda: stinger(["A4", "C5", "E5"], 0.1, 0.4, 0.3, drums=True),
    "wave_clear": lambda: stinger(["C5", "E5", "G5", "C6", "E6"], 0.08, 0.6, 0.25),
    "win": lambda: stinger(["C5", "E5", "G5", "C6", "G5", "C6", "E6"], 0.1, 0.9, 0.25, drums=True),
    "lose": lambda: stinger(["A4", "F4", "D4", "A3"], 0.16, 0.7, 0.5),
    "escape": escape,
    "ui_tap": ui_tap,
}

if __name__ == "__main__":
    for name, fn in SOUNDS.items():
        save(name, fn())
        print("wrote", name)
    save("music", music(), 0.8)
    print("wrote music")
    save("wind", wind(), 0.7)
    print("wrote wind")
    # New sounds use their own seed so the older files above stay identical.
    rng = np.random.default_rng(11)
    for name, fn in NEW_SOUNDS.items():
        save(name, fn())
        print("wrote", name)
