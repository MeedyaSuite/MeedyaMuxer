# Issue #440 A12: bit depth and chroma for pixel formats without 'p<digits>', and with an alpha plane. Copyright © 2026 MWBM Partners. All rights reserved.

"""Table tests over FFprobe pixel-format names for ff_depth and ff_chroma."""
# Path builds file paths.
from pathlib import Path
# sys.path is extended so src/ can be imported.
import sys
# unittest is the test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# properties_model holds ff_depth and ff_chroma, the code under test.
import properties_model as model


# A video stream with only a pixel format.
def video(pix_fmt):
    # The two fields the functions read.
    return {'codec_type': 'video', 'pix_fmt': pix_fmt}


# Table tests.
class PixelFormats(unittest.TestCase):
    # Known 8-bit names still say 8; names whose depth cannot be read say nothing instead of a wrong 8.
    def test_depth_table(self):
        # (pixel format, expected depth)
        table = [('yuv420p', 8), ('yuvj420p', 8), ('nv12', 8), ('nv21', 8), ('rgb24', 8), ('bgr24', 8), ('rgba', 8),
                 ('bgra', 8), ('argb', 8), ('abgr', 8), ('gray', 8), ('pal8', 8), ('yuyv422', 8), ('uyvy422', 8),
                 ('yuv420p10le', 10), ('yuva444p10le', 10), ('yuv444p12be', 12),
                 ('rgb48le', None), ('gray10le', None), ('rgba64le', None), ('p010le', 10)]
        # Check each one.
        for pix_fmt, expected in table:
            # The name is in the failure message.
            with self.subTest(pix_fmt=pix_fmt):
                # Compare the depth.
                self.assertEqual(model.ff_depth(video(pix_fmt)), expected)

    # An alpha plane (as in ProRes 4444) must not hide the chroma.
    def test_chroma_alpha(self):
        # (pixel format, expected chroma)
        for pix_fmt, expected in [('yuva444p10le', '4:4:4'), ('yuva420p', '4:2:0'), ('yuva422p', '4:2:2'),
                                  ('yuv420p10le', '4:2:0'), ('yuvj422p', '4:2:2'), ('rgb24', None)]:
            # The name is in the failure message.
            with self.subTest(pix_fmt=pix_fmt):
                # Compare the chroma.
                self.assertEqual(model.ff_chroma(video(pix_fmt)), expected)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
