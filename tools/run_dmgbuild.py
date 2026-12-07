#!/usr/bin/env python3
# Run the vendored dmgbuild (third_party/dmgbuild, D-145) and nothing installed on this Mac in its place.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with `python3 -I -B`: no environment variable, user package or current folder then adds code."""
# How this file fits: tools/make_dmg.zsh runs `/usr/bin/python3 -I -B tools/run_dmgbuild.py ...` so the DMG is built by the
# pinned copy in third_party/dmgbuild (checked first by tools/check_vendored.py) and never by a dmgbuild or other package that
# happens to be installed on the Mac. pathlib builds the folder path; sys.path is the module search list
# (https://docs.python.org/3/library/sys.html). All command-line arguments pass through to dmgbuild's own main().
# Path: locate the repository root from this file.
from pathlib import Path
# sys.path and sys.argv.
import sys

# Appended, so that the standard library is always found first.
# parents[1] is the repository root (this file is in tools/); the path is made absolute with resolve() and added to the module search path.
sys.path.append(str(Path(__file__).resolve().parents[1] / 'third_party' / 'dmgbuild'))
# Import dmgbuild's command-line entry point from the vendored copy (the E402 note allows an import that is not at the top of the file).
from dmgbuild.__main__ import main  # noqa: E402

# Run dmgbuild; it reads sys.argv itself and exits with its own status.
main()
