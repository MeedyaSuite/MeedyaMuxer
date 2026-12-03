# Generated pictures and the ImagePrepare helper, for the picture tests (docs/plans/image-limits-and-conversion.md).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Nothing here touches anyone's media: every picture is made by ImageMagick, cwebp or FFmpeg into a scratch folder. The
helper is compiled once per test run from src/image_prepare.swift into a scratch folder with its own module cache."""
import atexit
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SRC = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SRC))
MAGICK = shutil.which('magick')
SWIFTC = shutil.which('xcrun') and sys.platform == 'darwin'
JXL_SAMPLES = Path.home() / 'Projects/Coding & Development/Build Infrastructure/Staging/FFmpeg-complete'
_scratch = None
_helper = None


def scratch():
    global _scratch
    if _scratch is None:
        _scratch = tempfile.mkdtemp(prefix='picture-tests-')
        atexit.register(shutil.rmtree, _scratch, True)
    return Path(_scratch)


def helper():
    """The compiled ImagePrepare (also put in MEEDYA_IMAGE_PREPARE), or None when it cannot be built here."""
    global _helper
    if _helper is None:
        if not SWIFTC:
            return None
        out = scratch() / 'ImagePrepare'
        cache = scratch() / 'module-cache'
        done = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-O', '-target',
                               f'{os.uname().machine}-apple-macos13.0', '-module-cache-path', str(cache),
                               str(SRC / 'image_prepare.swift'), '-o', str(out)], capture_output=True, timeout=600)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors='replace')[-2000:])
        _helper = out
    os.environ['MEEDYA_IMAGE_PREPARE'] = str(_helper)
    return _helper


def magick(*arguments):
    subprocess.run([MAGICK, *map(str, arguments)], check=True, capture_output=True, timeout=300)


def make(name, size='64x48', color='rgb(200,30,30)', *extra, folder=None):
    """A picture file named `name` (the extension picks the format) in the scratch folder."""
    path = (folder or scratch()) / name
    if name.endswith('.svg'):   # ImageMagick cannot write one: a plain drawing in the same colour
        width, height = size.split('x')
        path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
                        f'<rect width="100%" height="100%" fill="{color.replace("xc:", "")}"/></svg>')
        return path
    if name.endswith('.png') and not any('color-type' in str(item) for item in extra):
        extra = ('-define', 'png:color-type=6', *extra)   # a plain RGBA picture; a flat colour would become a palette
    magick('-size', size, f'xc:{color}', *extra, path)
    return path


def jxl_sample():
    """A generated JPEG XL test file left in the FFmpeg staging folder by an earlier build, or None."""
    found = sorted(JXL_SAMPLES.glob('*/accept-jxl-rgba.jxl')) if JXL_SAMPLES.exists() else []
    return found[0] if found else None
