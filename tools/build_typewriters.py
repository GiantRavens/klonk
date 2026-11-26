#!/usr/bin/env python3
"""Build Klonk's two typewriter sets from real, CC0 recordings.

    ibm-selectric-ii     IBM Selectric II ("golf ball" electric), Freesound 224012
                         by secretmojo: a 2-minute take, motor running, recorded
                         12 inches above the platen.
    olivetti-lettra-22   Olivetti Lettra 22 manual portable, Freesound 123344 by
                         keithpeter: paper wound in, about 50 words typed with the
                         margin bell and carriage returns, paper wound out.

Both recordings are CC0 1.0 (public domain), so the sets ship inside the Spoon.
The public HQ previews are used (the originals need a Freesound login), pinned by
sound ID and preview SHA-256; the build refuses a preview whose hash changed.

How the roles are chosen (all by measurement, printed before anything is written):

  down1..8   isolated strikes (nothing else within ~80 ms before or ~120 ms after)
             whose peak sits closest to the take's median strike, spread across
             the whole take so the eight are eight different moments.
  space      a strike at roughly 40% of the median: on both machines the space bar
             only trips the escapement, with no typebar or element swing.
  enter      Lettra: the keystroke that rang the margin bell (3068 Hz ring) and,
             under its tail, a real carriage return from the same take (line-space
             lever, carriage slide, stop). Selectric: this take holds no
             identifiable carrier return and the recordist notes the bell is
             broken, so Return is the fullest single strike. Nothing is synthesized.
  backspace  a lighter strike (escapement only, like space).
  mouse      clicks are the punchiest strikes; on the Lettra, scroll is the
             platen knob's ratchet as the paper winds in and right-click is the
             line-space lever.

    python3 tools/build_typewriters.py [--dry-run] [--only NAME]

Needs numpy and macOS afconvert. Downloads land in ~/.cache/klonk/freesound.
"""
import hashlib, os, struct, subprocess, sys, urllib.request, wave
import numpy as np

SR = 44100
CACHE = os.path.expanduser("~/.cache/klonk/freesound")
OUT_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Klonk.spoon", "sounds")

SETS = {
    "ibm-selectric-ii": {
        "id": 224012,
        "page": "https://freesound.org/people/secretmojo/sounds/224012/",
        "preview": "https://cdn.freesound.org/previews/224/224012_82274-hq.mp3",
        "sha256": "07a7b323775cc6dd85b66282913afec9291afa6b0af4b1c8174b11f1809e857d",
        "title": "Typewriter, IBM Selectric II",
        "by": "secretmojo",
        "machine": "IBM Selectric II with correcting tape",
        "typing": (17.6, 107.5),   # motor on and typing; before is handling, after is idle hum
        "gap_before": 0.08, "gap_after": 0.11, "max_len": 0.20,
    },
    "olivetti-lettra-22": {
        "id": 123344,
        "page": "https://freesound.org/people/keithpeter/sounds/123344/",
        "preview": "https://cdn.freesound.org/previews/123/123344_1848966-hq.mp3",
        "sha256": "41a11f984f5894977a1a2c3c14d06b0038a90132f322f8c44d0d0c00cc448da2",
        "title": "typewriter-olivetti-lettra-22.wav",
        "by": "keithpeter",
        "machine": "Olivetti Lettra 22 manual portable",
        "typing": (13.5, 99.0),    # after the paper is wound in, before it is wound out
        "gap_before": 0.08, "gap_after": 0.14, "max_len": 0.26,
        "bell_hz": 3068,
        "ratchet": [(5.10, 5.60), (101.70, 102.05)],   # platen knob winding paper in / out
    },
}


# ---------------------------------------------------------------- audio io ---
def load(spec):
    os.makedirs(CACHE, exist_ok=True)
    sid = spec["id"]
    mp3, wav = os.path.join(CACHE, f"{sid}.mp3"), os.path.join(CACHE, f"{sid}.wav")
    if not os.path.exists(mp3):
        urllib.request.urlretrieve(spec["preview"], mp3)
    digest = hashlib.sha256(open(mp3, "rb").read()).hexdigest()
    if digest != spec["sha256"]:
        sys.exit(f"  {sid}: preview SHA-256 {digest} does not match the pinned "
                 f"{spec['sha256']}; inspect it before trusting it")
    if not os.path.exists(wav):
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@44100", "-c", "1", mp3, wav], check=True)
    with wave.open(wav) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768


def write_wav(path, s):
    s = np.clip(s, -1, 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(struct.pack("<%dh" % len(s), *(s * 32767).astype(np.int16)))


def shape(s, level, fade_in=0.002, fade_out=0.012):
    """Fade both edges (no clicks) and peak-normalize to `level`."""
    s = np.array(s, dtype=np.float32)
    a, b = min(len(s), int(fade_in * SR)), min(len(s), int(fade_out * SR))
    if a: s[:a] *= np.linspace(0, 1, a)
    if b: s[-b:] *= np.linspace(1, 0, b)
    peak = np.abs(s).max() or 1.0
    return s * (level / peak)


def expand_down(s, floor_db, ratio=2.0):
    """Gentle downward expander: lowers the room hiss between mechanism sounds
    when a quiet passage (the carriage slide) is brought up to playing level."""
    win = int(0.010 * SR)
    env = np.sqrt(np.convolve(s ** 2, np.ones(win) / win, mode="same")) + 1e-9
    db = 20 * np.log10(env)
    gain_db = np.where(db < floor_db, (db - floor_db) * (ratio - 1), 0.0)
    return s * 10 ** (np.maximum(gain_db, -24) / 20)


# ----------------------------------------------------------------- analysis ---
def onsets(x):
    """Spectral-flux onsets: sample index of each strike's attack."""
    n, hop = 1024, 256
    win = np.hanning(n)
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop]
    spec = np.log(np.abs(np.fft.rfft(frames * win, axis=1)) + 1e-6)
    flux = np.r_[0, np.maximum(0, np.diff(spec, axis=0)).sum(1)]
    k = 40
    pad = np.pad(flux, k, mode="edge")
    local = np.median(np.lib.stride_tricks.sliding_window_view(pad, 2 * k + 1), axis=1)[:len(flux)]
    thr = local + 2.5 * flux.std()
    out = []
    for i in range(2, len(flux) - 2):
        if flux[i] > thr[i] and flux[i] == flux[i - 2:i + 3].max():
            # refine to the first sample that reaches 30% of the local peak
            a, b = i * hop, min(len(x), i * hop + n)
            seg = np.abs(x[a:b])
            j = int(np.argmax(seg > 0.3 * seg.max())) if seg.size else 0
            out.append(max(0, a + j - int(0.003 * SR)))
    return np.array(out)


def tonality(x, start, hz, span=(0.03, 0.25)):
    """How far a narrow peak near `hz` stands above the 1.5-7 kHz median (dB)."""
    a, b = start + int(span[0] * SR), start + int(span[1] * SR)
    seg = x[a:b]
    if len(seg) < 2048:
        return 0.0
    f = np.fft.rfftfreq(len(seg), 1 / SR)
    db = 20 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) + 1e-9)
    band = (f > 1500) & (f < 7000)
    near = (f > hz - 60) & (f < hz + 60)
    return float(db[near].max() - np.median(db[band]))


def strikes(x, ons, spec):
    lo, hi = spec["typing"]
    out = []
    for k in range(1, len(ons) - 1):
        t = ons[k] / SR
        before, after = (ons[k] - ons[k - 1]) / SR, (ons[k + 1] - ons[k]) / SR
        if not (lo <= t <= hi) or before < spec["gap_before"] or after < spec["gap_after"]:
            continue
        end = ons[k] + int(min(after - 0.01, spec["max_len"]) * SR)
        seg = x[ons[k]:end]
        out.append({"t": t, "a": ons[k], "b": end, "peak": float(np.abs(seg).max()),
                    "attack": float(np.abs(seg[:int(0.03 * SR)]).max()),
                    "len": len(seg) / SR})
    return out


def spread_pick(cands, n):
    """n candidates in time order, evenly spaced through the list."""
    cands = sorted(cands, key=lambda c: c["t"])
    if len(cands) <= n:
        return cands
    step = len(cands) / n
    return [cands[int(i * step + step / 2)] for i in range(n)]


def carriage_returns(x, ons, spec, med):
    """Quiet mechanism passages in the long pauses after a line: lever, slide, stop.
    Pauses are measured between LOUD strikes only: the return's own lever and stop
    clacks register as onsets too, and would otherwise split the pause."""
    lo, hi = spec["typing"]
    att = int(0.03 * SR)
    ons = np.array([o for o in ons if np.abs(x[o:o + att]).max() >= 0.5 * med])
    win = int(0.010 * SR)
    found = []
    for k in range(len(ons) - 1):
        a, b = ons[k] / SR, ons[k + 1] / SR
        if b - a < 1.4 or not (lo <= a <= hi):
            continue
        s0, s1 = ons[k] + int(0.25 * SR), ons[k + 1] - int(0.05 * SR)   # skip the last strike's tail
        seg = x[s0:s1]
        env = 20 * np.log10(np.sqrt(np.convolve(seg ** 2, np.ones(win) / win, mode="valid")) + 1e-9)
        floor = np.percentile(env, 15)
        active = np.where(env > floor + 12)[0]
        if not active.size:
            continue
        a_i, b_i = active[0], active[-1]
        dur = (b_i - a_i) / SR
        if 0.6 <= dur <= 1.6:
            fill = float(np.mean(env[a_i:b_i] > floor + 6))
            found.append({"t": (s0 + a_i) / SR, "a": s0 + a_i - int(0.01 * SR),
                          "b": s0 + b_i + int(0.06 * SR), "len": dur, "fill": fill, "floor": floor})
    return found


def ratchet_ticks(x, windows):
    win = int(0.005 * SR)
    ticks = []
    for lo, hi in windows:
        seg = x[int(lo * SR):int(hi * SR)]
        env = 20 * np.log10(np.sqrt(np.convolve(seg ** 2, np.ones(win) / win, mode="same")) + 1e-9)
        floor = np.percentile(env, 10)   # the window is dense with ticks; the median is not the floor
        i = 0
        while i < len(env):
            if env[i] > floor + 12:
                j = i + int(0.02 * SR)
                pk = i + int(np.argmax(env[i:j]))
                ticks.append({"t": lo + pk / SR, "a": int(lo * SR) + max(0, i - int(0.003 * SR)),
                              "b": int(lo * SR) + i + int(0.035 * SR), "level": float(env[pk])})
                i = j
            else:
                i += 1
    return sorted(ticks, key=lambda q: -q["level"])


# -------------------------------------------------------------------- build ---
def build(name, spec, dry):
    x = load(spec)
    ons = onsets(x)
    pool = strikes(x, ons, spec)
    med = float(np.median([c["peak"] for c in pool]))
    print(f"\n  {name}: {len(x) / SR:.1f}s, {len(ons)} onsets, {len(pool)} isolated strikes, "
          f"median strike peak {med:.3f}")

    roles = {}     # file -> (samples, level, note)
    bell_hz = spec.get("bell_hz")
    for c in pool:
        c["bell"] = bell_hz is not None and tonality(x, c["a"], bell_hz) > 25
    plain = [c for c in pool if not c["bell"]]

    typical = sorted((c for c in plain if 0.6 * med <= c["peak"] <= 1.6 * med),
                     key=lambda c: abs(np.log(c["peak"] / med)))
    downs = spread_pick(typical[:32], 8)
    used = {c["t"] for c in downs}
    for i, c in enumerate(downs, 1):
        roles[f"down{i}.wav"] = (x[c["a"]:c["b"]], 0.9, f"strike at {c['t']:.2f}s")

    light = sorted((c for c in plain if 0.25 * med <= c["peak"] <= 0.55 * med and c["len"] >= 0.06
                    and c["t"] not in used), key=lambda c: abs(c["peak"] / med - 0.4))
    if len(light) < 2:
        sys.exit(f"  {name}: too few light strikes for space/backspace")
    space, back = light[0], light[1]
    roles["space.wav"] = (x[space["a"]:space["b"]], 0.62, f"light escapement strike at {space['t']:.2f}s")
    roles["backspace.wav"] = (x[back["a"]:back["b"]], 0.58, f"light escapement strike at {back['t']:.2f}s")
    used |= {space["t"], back["t"]}

    punchy = sorted((c for c in plain if c["t"] not in used and c["peak"] <= 1.6 * med),
                    key=lambda c: -c["attack"])[:4]
    for i, c in enumerate(punchy[:3], 1):
        roles[f"click{i}.wav"] = (x[c["a"]:c["a"] + int(0.18 * SR)], 0.95, f"strike at {c['t']:.2f}s")

    if bell_hz:
        bells = sorted((c for c in pool if c["bell"]), key=lambda c: -tonality(x, c["a"], bell_hz))
        returns = sorted(carriage_returns(x, ons, spec, med), key=lambda r: -r["fill"])
        # (no nested same-quote f-strings: they need Python 3.12; macOS ships 3.9)
        bell_list = ", ".join("%.2fs" % c["t"] for c in bells) or "none"
        return_list = ", ".join("%.2fs (%.2fs, fill %.2f)" % (r["t"], r["len"], r["fill"]) for r in returns) or "none"
        print(f"    margin-bell strikes: {bell_list}")
        print(f"    carriage returns:    {return_list}")
        if not bells or not returns:
            sys.exit(f"  {name}: need a bell strike and a carriage return")
        bell, cr = bells[0], returns[0]
        ding = shape(x[bell["a"]:bell["a"] + int(0.75 * SR)], 0.85, fade_out=0.12)
        ret = x[cr["a"]:cr["b"]]
        ret = shape(expand_down(ret, cr["floor"] + 10), 0.75, fade_out=0.04)
        start = int(0.42 * SR)
        mix = np.zeros(max(len(ding), start + len(ret)), dtype=np.float32)
        mix[:len(ding)] += ding
        mix[start:start + len(ret)] += ret
        roles["enter.wav"] = (mix, 0.92, f"margin-bell strike at {bell['t']:.2f}s, then carriage return "
                                         f"at {cr['t']:.2f}s from 0.42s")
        lever = x[cr["a"]:cr["a"] + int(0.16 * SR)]
        roles["rightclick.wav"] = (lever, 0.8, f"line-space lever at {cr['t']:.2f}s")
        ticks = ratchet_ticks(x, spec["ratchet"])
        print(f"    platen ratchet ticks: {len(ticks)}")
        for i, q in enumerate(ticks[:2], 1):
            roles[f"scroll{i}.wav"] = (x[q["a"]:q["b"]], 0.38, f"platen knob ratchet at {q['t']:.2f}s")
        q = ticks[2]
        roles["clickup.wav"] = (x[q["a"]:q["b"]], 0.32, f"platen knob ratchet at {q['t']:.2f}s")
    else:
        full = max((c for c in plain if c["peak"] <= 1.8 * med and c["t"] not in used),
                   key=lambda c: c["peak"] * c["len"])
        roles["enter.wav"] = (x[full["a"]:full["a"] + int(0.30 * SR)], 0.95,
                              f"fullest strike at {full['t']:.2f}s (no carrier return in this take)")
        c = punchy[3]
        roles["rightclick.wav"] = (x[c["a"]:c["a"] + int(0.18 * SR)], 0.85, f"strike at {c['t']:.2f}s")
        for i, c in enumerate(downs[:2], 1):
            roles[f"scroll{i}.wav"] = (x[c["a"]:c["a"] + int(0.04 * SR)], 0.3, f"first 40 ms of strike at {c['t']:.2f}s")
        roles["clickup.wav"] = (x[punchy[0]["a"]:punchy[0]["a"] + int(0.05 * SR)], 0.3,
                                f"first 50 ms of strike at {punchy[0]['t']:.2f}s")

    print("    assignment:")
    for f in sorted(roles):
        s, level, note = roles[f]
        print(f"      {f:15s} {len(s) / SR:5.2f}s  {note}")
    if dry:
        print("    --dry-run: nothing written")
        return

    out = os.path.normpath(os.path.join(OUT_ROOT, name))
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        if f.endswith(".wav"):
            os.remove(os.path.join(out, f))
    for f, (s, level, _) in roles.items():
        write_wav(os.path.join(out, f), shape(s, level))
    with open(os.path.join(out, "category"), "w") as f:
        f.write("keyboard\n")
    with open(os.path.join(out, "SOURCE.txt"), "w") as f:
        f.write(f"{spec['machine']}, recorded by {spec['by']} on Freesound.\n\n"
                f"Source: \"{spec['title']}\", {spec['page']}\n"
                f"License: CC0 1.0 Universal (public domain), "
                f"https://creativecommons.org/publicdomain/zero/1.0/\n"
                f"Audio used: the public HQ preview {spec['preview']}\n"
                f"Preview SHA-256: {spec['sha256']}\n"
                f"Conversion: mono 44.1 kHz 16-bit WAV; edge fades and peak normalization only"
                + (", plus a gentle downward expander on the quiet carriage-return passage"
                   if bell_hz else "") + ".\n"
                f"Regenerate: python3 tools/build_typewriters.py --only {name}\n\n"
                f"Roles (seconds into the source recording):\n")
        for fn in sorted(roles):
            f.write(f"  {fn:15s} {roles[fn][2]}\n")
    print(f"    -> {len(roles)} WAVs in {out}")


def main():
    argv = sys.argv[1:]
    dry = "--dry-run" in argv
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    if only and only not in SETS:
        sys.exit(f"unknown set {only}; choose from {', '.join(SETS)}")
    for name, spec in SETS.items():
        if not only or name == only:
            build(name, spec, dry)


if __name__ == "__main__":
    main()
