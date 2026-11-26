#!/usr/bin/env python3
"""Render the DJ booth's sampled drum kits from GeneralUser GS.

Each kit is a General MIDI drum program played on channel 10: eight Klonk drum
names (bd sd cp hh oh rim cb sh) at three velocity layers (ghost, normal,
accent). A pattern picks its kit with a "kit : tr-808" directive; sets without
one keep the worklet's synthesized voices (techno-build's protected sound).

finish() in the render chain normalizes every hit's peak, which erases a kit's
internal balance — LEVELS puts the mix back (hats well under kicks), and VSCALE
bakes the velocity layers' loudness, both auditioned on the kit bench 2026-10-14.

Output: performer/techno-samples.js (AAC, base64, same shape as the orchestra
bank). Rebuild: python3 tools/build_drums.py
"""
import base64
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import instruments as I                                     # noqa: E402
from generate import write_wav                              # noqa: E402

PERFORMER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Klonk.spoon", "performer")

KITS = {"tr-808": 25, "electronic": 24, "power": 16}        # kit name -> GM drum program
NOTES = {"bd": 36, "sd": 38, "cp": 39, "hh": 42, "oh": 46, "rim": 37, "cb": 56, "sh": 70}
# Sampled bass, a "bass : fingered" directive away. Notes every 2 semitones
# across the booth's range; the worklet repitches to the nearest neighbor.
# Sets built on the filter squelch (acid, dub, techno-build) keep synthesis.
BASSES = {"fingered": 33, "synbass": 38}                    # bass style -> GM program
BASS_MIDI = list(range(26, 51, 2))                          # d1 .. d3
# Lead instruments, a "lead : piano" directive away. With a lead chosen, notes
# from c3 (MIDI 48) up play on it; notes below stay on the bass. Every 3
# semitones, repitched at most one either way.
LEADS = {"piano": 0, "epiano": 4, "organ": 17, "saw": 81, "pluck": 24}
LEAD_MIDI = list(range(48, 85, 3))                          # c3 .. c6
LEVELS = {"bd": 0.9, "sd": 0.78, "cp": 0.7, "hh": 0.42, "oh": 0.42, "rim": 0.6, "cb": 0.5, "sh": 0.38}
VELS = {"g": (55, 0.55), "n": (105, 0.85), "a": (127, 1.0)}  # layer -> (MIDI velocity, loudness)
# Per-kit voicing trims, by ear. The 808 kick is a near-pure ~50 Hz sine: at the
# same PEAK as a broadband kick it moves far more cone — four on the floor over
# a 41 Hz bass line overloads small speakers (captain, 2026-10-14).
TRIMS = {("tr-808", "bd"): 0.62}


def aac_b64(samples):
    with tempfile.TemporaryDirectory() as tmp:
        wav, m4a = os.path.join(tmp, "n.wav"), os.path.join(tmp, "n.m4a")
        write_wav(wav, samples)
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "96000", wav, m4a], check=True)
        with open(m4a, "rb") as f:
            return base64.b64encode(f.read()).decode()


def main():
    bank, total = {}, 0
    for kit, program in KITS.items():
        bank[kit] = {}
        for name, midi in NOTES.items():
            bank[kit][name] = {}
            for layer, (vel, scale) in VELS.items():
                tail = 0.9 if name in ("oh", "cb") else 0.45
                samples = I.gm(program, [(0, midi, 0.1, vel)],
                               level=LEVELS[name] * scale * TRIMS.get((kit, name), 1.0),
                               drums=True, tail=tail)
                bank[kit][name][layer] = aac_b64(samples)
                total += len(bank[kit][name][layer])
        print(f"  {kit}: {len(NOTES)} drums x {len(VELS)} layers")
    basses = {}
    for style, program in BASSES.items():
        basses[style] = {}
        for midi in BASS_MIDI:
            samples = I.gm(program, [(0, midi, 0.35, 105)], level=0.62, tail=0.35)
            basses[style][midi] = aac_b64(samples)
            total += len(basses[style][midi])
        print(f"  bass {style}: {len(BASS_MIDI)} notes")
    leads = {}
    for style, program in LEADS.items():
        leads[style] = {}
        for midi in LEAD_MIDI:
            samples = I.gm(program, [(0, midi, 0.3, 105)], level=0.5, tail=0.5)
            leads[style][midi] = aac_b64(samples)
            total += len(leads[style][midi])
        print(f"  lead {style}: {len(LEAD_MIDI)} notes")
    out = os.path.join(PERFORMER, "techno-samples.js")
    with open(out, "w") as f:
        f.write("// DJ booth drum kits and bass notes rendered by tools/build_drums.py with FluidSynth\n"
                f"// from GeneralUser GS v2.0.3 by S. Christian Collins (commit {I.GUGS_COMMIT[:10]}). AAC, base64.\n")
        f.write("window.KLONK_DRUMS = " + json.dumps(bank) + ";\n")
        f.write("window.KLONK_BASS = " + json.dumps(basses) + ";\n")
        f.write("window.KLONK_LEAD = " + json.dumps(leads) + ";\n")
    print(f"wrote {os.path.normpath(out)} ({total / 1e6:.1f} MB of audio)")


if __name__ == "__main__":
    main()
