# Check tone mapping and output format in the trickplay pipeline.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Checks for SDR trickplay generated from HDR sources."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker


# Verify trickplay command and SDR output behavior.
class TrickplayTests(unittest.TestCase):
    def test_hdr_highlights_survive_sdr_conversion(self):
        ffmpeg = worker.tool('ffmpeg')
        for transfer in ('smpte2084', 'arib-std-b67'):
            with self.subTest(transfer=transfer), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / 'source.mkv'
                ramp = ('nullsrc=s=320x180:r=1:d=2,format=yuv444p10le,'
                        'geq=lum=if(lt(X\\,160)\\,768\\,880):cb=512:cr=512,'
                        f'setparams=range=limited:color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc')
                worker.run(ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', ramp,
                           '-c:v', 'ffv1', str(source))
                metadata = worker.generate_preview(source, root / 'source.trickplay', worker.probe(source))
                self.assertEqual(metadata['color_mode'], 'tone-mapped-sdr')
                self.assertEqual(metadata['sheets'], 1)
                sheet = root / metadata['path'] / '0.jpg'
                pixels = subprocess.check_output((ffmpeg, '-v', 'error', '-i', str(sheet),
                                                  '-vf', 'crop=320:180:0:0', '-pix_fmt', 'rgb24',
                                                  '-f', 'rawvideo', '-'))
                dark = pixels[(90 * 320 + 80) * 3]
                bright = pixels[(90 * 320 + 240) * 3]
                self.assertGreater(bright - dark, 10)
                self.assertLess(bright, 253)
