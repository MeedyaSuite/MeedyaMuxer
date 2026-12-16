# Check tone mapping and output format in the trickplay pipeline.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks for SDR trickplay generated from HDR sources."""
# Path builds file names.
from pathlib import Path
# Runs ffmpeg to read the generated sheet's pixels.
import subprocess
# Used only to extend sys.path.
import sys
# Makes a throwaway folder per test case.
import tempfile
# The test framework.
import unittest

# Make the project's src folder importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The remux worker, which holds the trickplay (preview sheet) generator under test.
import remux_helper as worker


# Protects: when a trickplay preview (a sheet of small pictures for scrubbing) is made from
# HDR video, the highlights are tone-mapped to SDR so they do not clip to white. A failure
# means previews of HDR video look blown out or the output mode is mislabelled.
# Verify trickplay command and SDR output behavior.
class TrickplayTests(unittest.TestCase):
    # Scenario: build a two-tone synthetic HDR clip for both HDR transfer functions
    # (smpte2084 is PQ, arib-std-b67 is HLG), make a trickplay sheet and compare the dark and
    # bright halves. Needs a real ffmpeg; there is no skip guard, so it fails if ffmpeg is missing.
    def test_hdr_highlights_survive_sdr_conversion(self):
        # Path of the bundled or installed ffmpeg.
        ffmpeg = worker.tool('ffmpeg')
        # Run once for PQ and once for HLG.
        for transfer in ('smpte2084', 'arib-std-b67'):
            # Report each transfer function separately, with its own temporary folder.
            with self.subTest(transfer=transfer), tempfile.TemporaryDirectory() as directory:
                # Wrap the folder name as a Path.
                root = Path(directory)
                # Path of the generated HDR source.
                source = root / 'source.mkv'
                # FFmpeg filter graph building the test picture: a blank 320x180, 1 fps, 2 s source in 10-bit 4:4:4;
                # the geq line sets brightness (lum) to 768 on the left half and 880 on the right (10-bit values) with neutral
                # colour (512); backslash-escaped commas stay inside the expression; setparams tags the result as limited-range
                # BT.2020 with the chosen transfer function so FFmpeg treats it as HDR.
                ramp = ('nullsrc=s=320x180:r=1:d=2,format=yuv444p10le,'
                        'geq=lum=if(lt(X\\,160)\\,768\\,880):cb=512:cr=512,'
                        f'setparams=range=limited:color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc')
                # Encode the generated picture to a file, with lavfi reading the filter graph as input...
                worker.run(ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', ramp,
                           # ...using FFV1, a lossless codec, so the 10-bit values are stored exactly.
                           '-c:v', 'ffv1', str(source))
                # Run the real trickplay generator; it returns a dictionary describing what it made.
                metadata = worker.generate_preview(source, root / 'source.trickplay', worker.probe(source))
                # It must report that the HDR was tone-mapped to SDR.
                self.assertEqual(metadata['color_mode'], 'tone-mapped-sdr')
                # A 2-second clip fits on one sheet.
                self.assertEqual(metadata['sheets'], 1)
                # Path of the first (only) sheet image.
                sheet = root / metadata['path'] / '0.jpg'
                # Decode the first tile (crop 320x180 from the top left) to raw RGB bytes, 3 per pixel...
                pixels = subprocess.check_output((ffmpeg, '-v', 'error', '-i', str(sheet),
                                                  # ...crop filter keeps one 320x180 tile, rgb24 is red, green, blue 8 bits each...
                                                  '-vf', 'crop=320:180:0:0', '-pix_fmt', 'rgb24',
                                                  # ...written as raw bytes to standard output and captured.
                                                  '-f', 'rawvideo', '-'))
                # Red value of the pixel at row 90, column 80: the darker left half (offset is row*width+column, times 3 bytes).
                dark = pixels[(90 * 320 + 80) * 3]
                # Red value at row 90, column 240: the brighter right half.
                bright = pixels[(90 * 320 + 240) * 3]
                # The two halves must still differ clearly, meaning tone mapping did not flatten the contrast.
                self.assertGreater(bright - dark, 10)
                # The bright half must not be clipped to white (255).
                self.assertLess(bright, 253)
