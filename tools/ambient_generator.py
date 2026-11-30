#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "soundfile", "torch", "transformers"]
# ///
"""
ambient_generator.py - turn a film's score into a slow, held-note ambient loop for Klonk.

The audio companion to backdrop_reel.py: the reel slows a film's best shots 8x into a
moving desktop; this finds the film's best music and stretches it 8x into a bed for
Klonk's Ambient sound setting. Pitch is kept; time is not.

    ambient_generator.py select WORK [--budget 270] [--max-per-run 90]
    ambient_generator.py stretch SOURCE OUT (--spans WORK/music/candidates.json | --start S --dur D)
    ambient_generator.py make WORK [--name NAME]          select, then stretch the chosen spans

WORK is a backdrop_reel.py work folder: meta.json names the source and its film_start,
speech.json (backdrop_reel.py's speech stage) says where the dialogue is.
The loop lands in WORK/music/NAME.flac and NAME.m4a; copy the .m4a to
~/Music/Klonk/ambient/<name>.m4a and it joins the Ambient sound list.

SELECT - which parts of the film are music worth stretching
  Paulstretch keeps a sound's spectrum and throws its timing away. Tonal music becomes
  held chords; anything noisy (explosions, cannon, engines, surf, screaming) becomes
  louder noise, and silence stays silence. So every CELL-second cell of the film's audio
  (the same centre-less downmix the stretch uses) is rejected, in this order, if it:
    before film   starts before film_start (studio logos carry their own fanfares)
    speech        overlaps dialogue in speech.json (0.5 s margin)
    quiet         is below QUIET_DBFS
    noisy         has spectral flatness >= FLAT_MAX (see the constant)
    sfx           scores >= SFX_MAX on an AudioSet effects label (AST classifier)
    not music     scores < MUSIC_MIN on an AudioSet music label
  Kept cells join into runs (one rejected cell inside a run is bridged); runs under
  --min-run are dropped; runs rank by length x mean(music - sfx); the best are taken,
  at most --max-per-run seconds each, until --budget seconds of source, in film order.
  Writes WORK/music/candidates.json: every cell's verdict and scores, and the spans.
  The decoded audio and the AST scores are cached in WORK/music, so a re-run with
  other budgets or caps takes seconds (the first run: decode ~15-70 min for a 7.1
  TrueHD track, AST ~30 min on CPU for a 2.5 h film).

STRETCH - Paulstretch each span into a loop
  Each span is a scene, often in its own key, so each is stretched on its own,
  matched in loudness, and joined with a dip (fade out to silence, a breath, fade in)
  so two keys never sound together. The loop wraps the same way. A single span
  (--start/--dur) instead loops seamlessly with an equal-power crossfade.

Choices, and the listening tests behind them (2026-11-29, Blade Runner, Master and
Commander, Dune):
  --window 0.5  "held": each harmony stays clean and the melody keeps its shape.
                2 s "wash" stacks successive chords into dissonance (judged jarring).
  --stretch 8   matches the reels' 8x on screen. Battle scenes were unintelligible at
                8x and still mud at 2x and 4x: effects-heavy audio is a selection
                problem, not a stretch setting.
  FLAT_MAX      the noise gate that made selection work. AST alone called the M&C
                battle "Music" (sfx 0.08); its flatness, 0.053, gives it away.
  --max-per-run 90  mixes scenes across the film (the Dune loop: the stillsuit tent,
                Paul's vision of Chani, the end credits); 0 lets one long run fill it.
  dips          8 s fade, 1 s of silence: the audio twin of the reels' dip to black.

Output is derived from the film: for personal use, never committed to this repo.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

# ------------------------------------------------------------------ shared
# 7.1 / 5.1 without the centre channel, where films carry dialogue: fronts, plus the
# surrounds at -3 dB for room. Stereo and mono sources pass through unchanged.
DOWNMIX_SURROUND = "pan=stereo|FL=FL+0.707*SL+0.707*BL|FR=FR+0.707*SR+0.707*BR"
DOWNMIX_51_SIDE = "pan=stereo|FL=FL+0.707*SL|FR=FR+0.707*SR"     # 5.1(side)
DOWNMIX_51_BACK = "pan=stereo|FL=FL+0.707*BL|FR=FR+0.707*BR"     # 5.1 (back surrounds)
HEAD_GUARD_S = 90.0     # default film_start; same key and rule as backdrop_reel.py's pick stage


def event(_event: str, **kw):
    print(json.dumps({"event": _event, **kw}), flush=True)


def downmix(src: Path, stream: int) -> list[str]:
    """ffmpeg -af chain that drops the centre channel of a surround track."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"a:{stream}",
                          "-show_entries", "stream=channels,channel_layout", "-of", "json", str(src)],
                         capture_output=True, text=True, check=True).stdout
    st = (json.loads(out).get("streams") or [{}])[0]
    ch, layout = st.get("channels", 2), st.get("channel_layout", "")
    if ch >= 8:
        return ["-af", DOWNMIX_SURROUND]
    if ch >= 6:
        return ["-af", DOWNMIX_51_SIDE if "side" in layout else DOWNMIX_51_BACK]
    return ["-ac", "2"]


def work_meta(work: Path) -> dict:
    return json.loads((work / "meta.json").read_text())


# ------------------------------------------------------------------ select
MODEL = "MIT/ast-finetuned-audioset-10-10-0.4593"   # AST, 527 AudioSet labels, sigmoid scores
SEL_SR = 16000
QUIET_DBFS = -50.0       # -38 cut the M&C credits' quiet strings; the stretch renormalizes level
# Spectral flatness (geometric / arithmetic mean of the power spectrum, 100 Hz-6 kHz, the cell's
# loud frames): ~0 for tones, ~1 for white noise. Calibrated on judged passages: BR opening 0.002,
# BR piano 0.003, M&C credits 0.007, M&C min 52-54 0.016, M&C battle 0.053 ("mud").
# Onset sharpness did not separate the battle (5.5) from the BR opening (6.2); flatness does.
FLAT_MAX = 0.03
MUSIC_MIN = 0.35
SFX_MAX = 0.15
MUSIC_WORDS = ["Music", "Orchestra", "Musical instrument", "Bowed string instrument", "String section",
               "Violin, fiddle", "Cello", "Piano", "Synthesizer", "Ambient music", "Soundtrack music",
               "Background music", "Theme music", "Choir", "Classical music", "Electronic music",
               "Brass instrument", "Saxophone", "Harp", "Organ"]
SFX_WORDS = ["Explosion", "Gunshot, gunfire", "Artillery fire", "Machine gun", "Fusillade", "Cap gun",
             "Boom", "Burst, pop", "Eruption", "Screaming", "Shout", "Yell", "Crash", "Shatter",
             "Smash, crash", "Fireworks", "Thunder", "Engine", "Vehicle", "Aircraft", "Siren",
             "Breaking", "Wood", "Bang", "Slam", "Whack, thwack", "Crack"]


def load_mono16k(src: Path, stream: int) -> np.ndarray:
    # Everything becomes stereo inside the filter graph, then mono. An output "-ac 2" here would
    # override the pan and emit interleaved stereo read as mono at twice the length (2001, 11-29).
    dm = downmix(src, stream)
    af = (dm[1] if dm[0] == "-af" else "aformat=channel_layouts=stereo") + ",pan=mono|c0=0.5*c0+0.5*c1"
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-map", f"0:a:{stream}",
                          "-af", af, "-ar", str(SEL_SR), "-f", "f32le", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def check_length(x: np.ndarray, src: Path, cache: Path):
    """Silent-failure detector: decoded audio must match the container's duration (2%)."""
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                str(src)], check=True, capture_output=True, text=True).stdout.strip())
    got = len(x) / SEL_SR
    if abs(got - dur) > 0.02 * dur:
        sys.exit(f"STALLED: decoded audio is {got:.0f} s but {src.name} runs {dur:.0f} s "
                 f"(ratio {got / dur:.2f}); {cache} is wrong: set it and ast_cells.json aside and rerun")


def flatness(seg: np.ndarray) -> float:
    w, hop = 2048, 1024
    n = (len(seg) - w) // hop
    if n < 1:
        return 1.0
    fr = np.stack([seg[i * hop:i * hop + w] for i in range(n)]) * np.hanning(w)
    f = np.fft.rfftfreq(w, 1 / SEL_SR)
    P = np.abs(np.fft.rfft(fr, axis=1))[:, (f >= 100) & (f <= 6000)] ** 2 + 1e-12
    flat = np.exp(np.mean(np.log(P), axis=1)) / np.mean(P, axis=1)
    loud = 10 * np.log10(np.mean(fr ** 2, axis=1) + 1e-10)
    return float(np.median(flat[loud > loud.max() - 30]))


def runs_of(keep: list[bool], max_gap: int = 1) -> list[tuple[int, int]]:
    runs, start, gap = [], None, 0
    for i, k in enumerate(keep + [False] * (max_gap + 1)):
        if k:
            start = i if start is None else start
            gap = 0
        elif start is not None:
            gap += 1
            if gap > max_gap:
                runs.append((start, i - gap + 1))
                start, gap = None, 0
    return runs


def cmd_select(work: Path, budget: float, cell: float, min_run: float, max_per_run: float,
               stream: int) -> dict:
    t0 = time.time()
    meta = work_meta(work)
    film_start = float(meta.get("film_start", HEAD_GUARD_S))
    sp_file = work / "speech.json"
    if not sp_file.exists():
        sys.exit(f"STALLED: no {sp_file}: run backdrop_reel.py speech --work {work} first")
    speech = json.loads(sp_file.read_text())["segments"]
    out = work / "music"
    out.mkdir(exist_ok=True)
    cache = out / f"audio16k-s{stream}.npy"
    event("ambient.select.start", work=str(work), source=meta["source"], cached_audio=cache.exists(),
          film_start=film_start, budget_s=budget, max_per_run_s=max_per_run)
    if cache.exists():
        x = np.load(cache).astype(np.float32)
    else:
        x = load_mono16k(Path(meta["source"]), stream)
        np.save(cache, x.astype(np.float16))
    check_length(x, Path(meta["source"]), cache)
    ast_cache = out / "ast_cells.json"
    scored = json.loads(ast_cache.read_text()) if ast_cache.exists() else {}
    t_load = time.time() - t0

    n = int(len(x) / SEL_SR // cell)
    cells, todo = [], []
    sp = np.array(speech) if speech else np.zeros((0, 2))
    for i in range(n):
        t = i * cell
        seg = x[int(t * SEL_SR):int((t + cell) * SEL_SR)]
        db = float(20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-9))
        c = {"t": t, "dbfs": round(db, 1), "keep": False}
        cells.append(c)
        if t < film_start:
            c["why"] = "before film"
        elif len(sp) and ((sp[:, 0] < t + cell + 0.5) & (sp[:, 1] > t - 0.5)).any():
            c["why"] = "speech"
        elif db < QUIET_DBFS:
            c["why"] = "quiet"
        else:
            c["flat"] = round(flatness(seg), 4)
            if c["flat"] >= FLAT_MAX:
                c["why"] = "noisy"
            elif str(t) not in scored:
                todo.append((i, seg))

    if todo:                                            # AST only for cells no cheaper test rejected
        import torch
        from transformers import ASTFeatureExtractor, ASTForAudioClassification
        fe = ASTFeatureExtractor.from_pretrained(MODEL)
        model = ASTForAudioClassification.from_pretrained(MODEL).eval()
        labels = model.config.id2label
        mus_ids = [i for i, nm in labels.items() if nm in MUSIC_WORDS]
        sfx_ids = [i for i, nm in labels.items() if nm in SFX_WORDS]
        torch.set_num_threads(8)
        for b in range(0, len(todo), 16):
            batch = todo[b:b + 16]
            with torch.no_grad():
                p = torch.sigmoid(model(**fe([s for _, s in batch], sampling_rate=SEL_SR,
                                             return_tensors="pt")).logits).numpy()
            for j, (i, _) in enumerate(batch):
                scored[str(cells[i]["t"])] = {"music": round(float(p[j, mus_ids].max()), 3),
                                              "sfx": round(float(p[j, sfx_ids].max()), 3),
                                              "top": labels[int(p[j].argmax())]}
            ast_cache.write_text(json.dumps(scored))    # resumable: scores survive an interruption
    for c in cells:
        if "why" in c:
            continue
        c.update(scored[str(c["t"])])
        c["keep"] = c["music"] >= MUSIC_MIN and c["sfx"] < SFX_MAX
        if not c["keep"]:
            c["why"] = "sfx" if c["sfx"] >= SFX_MAX else "not music"

    min_cells = int(np.ceil(min_run / cell))
    runs = []
    for s, e in runs_of([c["keep"] for c in cells]):
        if e - s < min_cells:
            continue
        kept = [c for c in cells[s:e] if c["keep"]]
        q = float(np.mean([c["music"] - c["sfx"] for c in kept]))
        runs.append({"start": s * cell, "end": e * cell, "dur": (e - s) * cell, "quality": round(q, 3),
                     "rank": round((e - s) * cell * q, 1)})
    chosen, total = [], 0.0
    for r in sorted(runs, key=lambda r: -r["rank"]):
        if total >= budget:
            break
        take = min(r["dur"], budget - total, max_per_run or r["dur"])
        if take < min_run:
            continue
        mid = (r["start"] + r["end"]) / 2                  # a long run is trimmed around its middle
        chosen.append(dict(r, start=round(mid - take / 2, 1), end=round(mid + take / 2, 1), dur=take))
        total += take
    chosen.sort(key=lambda r: r["start"])

    why: dict[str, int] = {}
    for c in cells:
        why[c.get("why", "kept")] = why.get(c.get("why", "kept"), 0) + 1
    rep = {"source": meta["source"], "model": MODEL, "cell_s": cell, "film_start": film_start,
           "thresholds": {"quiet_dbfs": QUIET_DBFS, "flat_max": FLAT_MAX, "music_min": MUSIC_MIN,
                          "sfx_max": SFX_MAX, "max_per_run": max_per_run},
           "cells_by_verdict": why, "runs": len(runs), "chosen_s": total, "spans": chosen, "cells": cells}
    (out / "candidates.json").write_text(json.dumps(rep, indent=1))
    event("ambient.select.finish", cells=n, by_verdict=why, runs=len(runs), chosen_s=total,
          spans=len(chosen), load_s=round(t_load), seconds=round(time.time() - t0))
    if not chosen:                                      # silent-failure detector: nothing to stretch
        event("ambient.select.empty", why="no run of kept cells reached --min-run")
    for r in chosen:
        print(f"  {r['start'] / 60:6.2f}-{r['end'] / 60:6.2f} min  {r['dur']:5.0f} s  quality {r['quality']}")
    return rep


# ------------------------------------------------------------------ stretch
SR = 48000


def extract(src: Path, start: float, dur: float, wav: Path, stream: int):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(start), "-t", str(dur), "-i", str(src),
                    "-map", f"0:a:{stream}", *downmix(src, stream), "-ar", str(SR), "-c:a", "pcm_f32le",
                    str(wav)], check=True)


def paulstretch(x: np.ndarray, stretch: float, window_s: float, seed: int = 0) -> np.ndarray:
    """Paul Nasca's extreme time-stretch. x: (n, ch). Returns about (n * stretch, ch).
    Each windowed FFT frame keeps its magnitudes and gets random phases; the input hop is
    the output hop divided by the stretch. Pitch stays put; transients smear into chords."""
    rng = np.random.default_rng(seed)
    win = int(window_s * SR) // 2 * 2
    half = win // 2
    w = np.hanning(win) ** 0.5            # sqrt-Hann on both sides: constant overlap-add at 50%
    x = np.concatenate([np.zeros((half, x.shape[1])), x, np.zeros((win, x.shape[1]))])
    hop_in = half / stretch
    n_out = int((len(x) - win) / hop_in)
    out = np.zeros((n_out * half + win, x.shape[1]))
    pos = 0.0
    for k in range(n_out):
        i = int(pos)
        mag = np.abs(np.fft.rfft(x[i:i + win] * w[:, None], axis=0))
        ph = rng.uniform(0, 2 * np.pi, mag.shape[0])[:, None]   # same phases both channels: stable image
        out[k * half:k * half + win] += np.fft.irfft(mag * np.exp(1j * ph), n=win, axis=0) * w[:, None]
        pos += hop_in
    return out[half:]


def loop_xfade(y: np.ndarray, xfade_s: float) -> np.ndarray:
    """Seamless loop: the end crossfades (equal power) into the start."""
    n = int(xfade_s * SR)
    t = np.linspace(0, np.pi / 2, n)[:, None]
    head, tail = y[:n], y[-n:]
    body = y[n:-n].copy() if len(y) > 3 * n else y[n:].copy()
    return np.concatenate([body, tail * np.cos(t) + head * np.sin(t)])


def fade(y: np.ndarray, fade_s: float) -> np.ndarray:
    """Raised-cosine fade in at the head and out at the tail (output time)."""
    n = min(int(fade_s * SR), len(y) // 2)
    r = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n)))[:, None]
    y = y.copy()
    y[:n] *= r
    y[-n:] *= r[::-1]
    return y


def dip_join(parts: list[np.ndarray], fade_s: float, gap_s: float) -> np.ndarray:
    """Scenes never overlap: each fades out to silence, a breath, then the next fades in,
    like the reels' dip to black. The loop wraps the same way (last out, first in)."""
    gap = np.zeros((int(gap_s * SR), parts[0].shape[1]))
    out = []
    for p in parts:
        out += [fade(p, fade_s), gap]
    return np.concatenate(out)


def cmd_stretch(source: Path, out: Path, spans: list[dict], stretch: float, window: float,
                fade_s: float, gap_s: float, xfade_s: float, stream: int, name: str) -> dict:
    import soundfile as sf
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    event("ambient.stretch.start", source=str(source), spans=len(spans), stretch=stretch, window=window,
          predicted_min=round(sum(s["end"] - s["start"] for s in spans) * stretch / 60, 1))
    wav = out / f"{name}.src.wav"
    parts, src_s = [], 0.0
    for k, sp in enumerate(spans):
        extract(source, sp["start"], sp["end"] - sp["start"], wav, stream)
        x, _ = sf.read(wav, always_2d=True)
        src_s += len(x) / SR
        p = paulstretch(x, stretch, window, seed=k)
        # Equal loudness per scene (RMS -20 dBFS): one global peak norm left a quiet
        # scene 20 dB under the credits (M&C). The final peak norm sets the overall level.
        parts.append(p * (0.1 / max(np.sqrt(np.mean(p ** 2)), 1e-9)))
    wav.unlink()
    y = loop_xfade(parts[0], xfade_s) if len(parts) == 1 else dip_join(parts, fade_s, gap_s)
    y *= 0.89 / max(np.abs(y).max(), 1e-9)               # peak -1 dBFS
    flac, m4a = out / f"{name}.flac", out / f"{name}.m4a"
    sf.write(flac, y.astype(np.float32), SR, subtype="PCM_24")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(flac), "-c:a", "aac", "-b:a", "256k",
                    str(m4a)], check=True)
    rep = {"name": name, "src_s": round(src_s, 1), "out_min": round(len(y) / SR / 60, 1),
           "seconds": round(time.time() - t0), "m4a_mb": round(m4a.stat().st_size / 1e6, 1),
           "files": [str(flac), str(m4a)]}
    event("ambient.stretch.finish", **rep)
    return rep


# ------------------------------------------------------------------ cli
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def sel_args(p):
        p.add_argument("work", type=Path, help="backdrop_reel.py work folder (meta.json, speech.json)")
        p.add_argument("--budget", type=float, default=270.0, help="seconds of source to choose (270 x 8 = 36 min)")
        p.add_argument("--max-per-run", type=float, default=90.0,
                       help="most seconds from any one run, to mix scenes (0 = no cap)")
        p.add_argument("--cell", type=float, default=5.0)
        p.add_argument("--min-run", type=float, default=20.0)

    def str_args(p):
        p.add_argument("--stretch", type=float, default=8.0)
        p.add_argument("--window", type=float, default=0.5,
                       help="seconds per slice: 0.5 'held' (clean harmonies); 2 'wash' stacks chords")
        p.add_argument("--fade", type=float, default=8.0, help="dip fade each side, output seconds")
        p.add_argument("--gap", type=float, default=1.0, help="silence at the bottom of each dip")
        p.add_argument("--xfade", type=float, default=10.0, help="loop seam for a single span")

    p = sub.add_parser("select", help="find the music worth stretching")
    sel_args(p)
    p.add_argument("--stream", type=int, default=0, help="audio stream (0 = first)")
    p = sub.add_parser("stretch", help="Paulstretch spans into a loop")
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path, help="output folder")
    p.add_argument("--spans", type=Path, help="candidates.json from select")
    p.add_argument("--start", type=float)
    p.add_argument("--dur", type=float)
    p.add_argument("--name")
    p.add_argument("--stream", type=int, default=0)
    str_args(p)
    p = sub.add_parser("make", help="select, then stretch the chosen spans")
    sel_args(p)
    str_args(p)
    p.add_argument("--name", default="ambient")
    p.add_argument("--stream", type=int, default=0)
    a = ap.parse_args()

    if a.cmd in ("select", "make"):
        rep = cmd_select(a.work, a.budget, a.cell, a.min_run, a.max_per_run, a.stream)
        if a.cmd == "select":
            return
        if not rep["spans"]:
            sys.exit("STALLED: select chose no spans; see music/candidates.json cells_by_verdict")
        cmd_stretch(Path(rep["source"]), a.work / "music", rep["spans"], a.stretch, a.window,
                    a.fade, a.gap, a.xfade, a.stream, a.name)
        return
    if a.spans:
        spans = json.loads(a.spans.read_text())["spans"]
    elif a.start is not None and a.dur is not None:
        spans = [{"start": a.start, "end": a.start + a.dur}]
    else:
        ap.error("stretch needs --spans, or --start and --dur")
    if not spans:
        sys.exit(f"STALLED: {a.spans} has no spans")
    name = a.name or f"{a.source.stem} x{a.stretch:g} w{a.window:g}"
    cmd_stretch(a.source, a.out, spans, a.stretch, a.window, a.fade, a.gap, a.xfade, a.stream, name)


if __name__ == "__main__":
    main()
