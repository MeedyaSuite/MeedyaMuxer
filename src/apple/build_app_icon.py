# Build the app’s ICNS resource from the project SVG at each Finder and Dock size.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Render the vector app icon into a multi-resolution macOS ICNS resource."""
# How this file fits: BuildApp.command runs it as `/usr/bin/python3 build_app_icon.py <svg> <icns>` while building the app; the
# ICNS file becomes the app's icon in Finder and the Dock. It needs rsvg-convert (from librsvg, for example installed with
# Homebrew) on the PATH. Nothing is written until every size has rendered, so a failed render leaves no half file.
# An ICNS file is a header 'icns' + total length, followed by records of: 4-letter type, record length (counting its own
# 8 header bytes), then PNG data. See https://docs.python.org/3/library/struct.html and
# https://docs.python.org/3/library/subprocess.html .
# Errors: a wrong number of arguments raises ValueError; a missing rsvg-convert or a bad SVG raises (subprocess errors).
# Path: file paths for the SVG and the ICNS.
from pathlib import Path
# struct packs the big-endian header numbers.
import struct
# subprocess runs rsvg-convert.
import subprocess
# sys gives the command-line arguments.
import sys


# Take the SVG and output ICNS paths supplied by the app build.
# Exactly two arguments: the SVG to read and the ICNS file to write (anything else raises ValueError).
source, destination = map(Path, sys.argv[1:])
# Map ICNS resource types to the dimensions used for standard and Retina icons.
representations = {
    b'icp4': 16, b'icp5': 32, b'ic07': 128, b'ic08': 256, b'ic09': 512,
    b'ic11': 32, b'ic12': 64, b'ic13': 256, b'ic14': 512, b'ic10': 1024,
}
# Render each unique size once because some ICNS entries share pixel dimensions.
pngs = {
    size: subprocess.check_output(('rsvg-convert', '-w', str(size), '-h', str(size), str(source)))
    for size in sorted(set(representations.values()))
}
# Encode each representation length in big-endian order, including its eight-byte header.
chunks = b''.join(struct.pack('>4sI', kind, len(pngs[size]) + 8) + pngs[size]
                  for kind, size in representations.items())
# Wrap the resource records in the outer ICNS header and write the complete file.
destination.write_bytes(struct.pack('>4sI', b'icns', len(chunks) + 8) + chunks)
