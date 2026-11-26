#!/usr/bin/env python3
"""Compatibility shim: Klonk Studio now lives inside the Spoon at
Klonk.spoon/studio/studio.py, so a plain `cp -r Klonk.spoon` install includes it.

    python3 tools/studio.py [--port 8801]
"""
import os, runpy, sys

STUDIO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "Klonk.spoon", "studio", "studio.py")
sys.argv[0] = STUDIO
runpy.run_path(STUDIO, run_name="__main__")
