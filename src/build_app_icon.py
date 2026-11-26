# Build the app’s ICNS resource from the project SVG at each Finder and Dock size.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Render the vector app icon into a multi-resolution macOS ICNS resource."""
from pathlib import Path
import struct
import subprocess
import sys


# Take the SVG and output ICNS paths supplied by the app build.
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
