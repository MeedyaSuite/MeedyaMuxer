#!/usr/bin/env python3
# Run the vendored dmgbuild (third_party/dmgbuild, D-145) and nothing installed on this Mac in its place.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with `python3 -I -B`: no environment variable, user package or current folder then adds code."""
from pathlib import Path
import sys

# Appended, so that the standard library is always found first.
sys.path.append(str(Path(__file__).resolve().parents[1] / 'third_party' / 'dmgbuild'))
from dmgbuild.__main__ import main  # noqa: E402

main()
