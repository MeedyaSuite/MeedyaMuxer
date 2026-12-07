# Generated pictures and the ImagePrepare helper, for the picture tests (docs/plans/image-limits-and-conversion.md).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Nothing here touches anyone's media: every picture is made by ImageMagick, cwebp or FFmpeg into a scratch folder. The
helper is compiled once per test run from src/image_prepare.swift into a scratch folder with its own module cache."""
# Shared test helper (not a test itself): the picture tests (test_picture_*.py and friends) import it to get generated
# pictures and the compiled ImagePrepare helper. It never touches anyone's media; everything is made in a scratch folder
# that is deleted when the test run ends. Entry points: scratch(), helper(), magick(), make(), jxl_sample().
# Standard-library imports: atexit runs a clean-up at exit, os/sys/subprocess/shutil/tempfile/pathlib do paths, processes and temp folders.
import atexit
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# The project's src folder, found from this file's own location (two levels up, then src).
SRC = Path(__file__).resolve().parents[1] / 'src'
# Put src first on the import path so tests import the project's modules, not an installed copy. Runs on import of this helper.
sys.path.insert(0, str(SRC))
# Full path of the ImageMagick program, or None if it is not installed (tests then skip).
MAGICK = shutil.which('magick')
# Truthy only on macOS with xcrun available, because the helper is a Swift program that can only be built there.
SWIFTC = shutil.which('xcrun') and sys.platform == 'darwin'
# Where an earlier FFmpeg build left generated JPEG XL sample files (the local staging folder).
JXL_SAMPLES = Path.home() / 'Projects/Coding & Development/Build Infrastructure/Staging/FFmpeg-complete'
# Cached scratch folder and compiled helper, so each is made once per test run.
_scratch = None
_helper = None


# Returns the per-run scratch folder, creating it on first use. Side effect: makes a temp folder and registers its removal at interpreter exit.
def scratch():
    global _scratch
    if _scratch is None:
        _scratch = tempfile.mkdtemp(prefix='picture-tests-')
        # shutil.rmtree(path, True) ignores errors, so clean-up never hides a test result.
        atexit.register(shutil.rmtree, _scratch, True)
    return Path(_scratch)


def helper():
    """The compiled ImagePrepare (also put in MEEDYA_IMAGE_PREPARE), or None when it cannot be built here."""
    global _helper
    if _helper is None:
        # No Swift compiler here: callers get None and skip.
        if not SWIFTC:
            return None
        out = scratch() / 'ImagePrepare'
        # A private module cache so the build does not use or disturb the user's shared one.
        cache = scratch() / 'module-cache'
        # Compile src/image_prepare.swift (-parse-as-library: it has no main.swift, -O: optimised like the app) for the machine's own architecture; 600 s cap because a first build is slow.
        done = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-O', '-target',
                               f'{os.uname().machine}-apple-macos13.0', '-module-cache-path', str(cache),
                               str(SRC / 'image_prepare.swift'), '-o', str(out)], capture_output=True, timeout=600)
        # Raise with the last 2000 characters of the compiler's messages, so the cause is visible.
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors='replace')[-2000:])
        _helper = out
    # Tell the code under test where the compiled helper is (set every call so a changed environment is repaired).
    os.environ['MEEDYA_IMAGE_PREPARE'] = str(_helper)
    return _helper


# Runs ImageMagick with the given arguments; check=True raises on failure, output is captured and a 300 s cap stops a hang.
def magick(*arguments):
    subprocess.run([MAGICK, *map(str, arguments)], check=True, capture_output=True, timeout=300)


# Creates a picture named name (its extension picks the format) of the given size and colour in the scratch (or given) folder and returns its path; extra arguments go to ImageMagick.
def make(name, size='64x48', color='rgb(200,30,30)', *extra, folder=None):
    """A picture file named `name` (the extension picks the format) in the scratch folder."""
    path = (folder or scratch()) / name
    # SVG is handled in Python: ImageMagick cannot write a clean one, so a plain rectangle of the same colour is written as text.
    if name.endswith('.svg'):   # ImageMagick cannot write one: a plain drawing in the same colour
        width, height = size.split('x')
        path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
                        f'<rect width="100%" height="100%" fill="{color.replace("xc:", "")}"/></svg>')
        return path
    # Unless the caller chose a colour type, force RGBA (colour type 6) because ImageMagick would otherwise save a flat colour as a palette picture, which is not what the tests mean to test.
    if name.endswith('.png') and not any('color-type' in str(item) for item in extra):
        extra = ('-define', 'png:color-type=6', *extra)   # a plain RGBA picture; a flat colour would become a palette
    # xc:<colour> is ImageMagick's "solid colour canvas" source.
    magick('-size', size, f'xc:{color}', *extra, path)
    return path


def jxl_sample():
    """A generated JPEG XL test file left in the FFmpeg staging folder by an earlier build, or None."""
    found = sorted(JXL_SAMPLES.glob('*/accept-jxl-rgba.jxl')) if JXL_SAMPLES.exists() else []
    return found[0] if found else None
