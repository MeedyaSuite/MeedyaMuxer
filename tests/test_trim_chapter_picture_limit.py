# The last chapter's picture of a trimmed job is never taken from after the cut's end (#558 item 4, build 84).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A trimmed job takes chapter pictures from the ORIGINAL file. The last kept chapter has no later chapter to stop the
search, so the frame must be limited by the cut's own end. Generated clips only; the real FFmpeg and FFprobe."""
# json copies the job's document; sys extends the import path; tempfile makes scratch; unittest runs; patch spies.
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# src/ holds the product modules; tests/ holds the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_pictures
import media_fixtures as media
from test_remux_trim import remux_job, run_job

# FFmpeg is needed.
HAVE = bool(media.FFMPEG)


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class TrimPictureLimit(unittest.TestCase):
    # Scenario: a 40 s clip with chapters at 0, 10, 20 and 30 s (ends not set), cut from 12 s to 25 s. Expects the places
    # the pictures are taken from to end at the cut's end (13 s into the new file), so the last chapter (from 20 s) is never
    # shown a frame after 25 s of the original. A failure means the last chapter could pick a frame after the cut end.
    def test_places_end_at_the_cut(self):
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder)
            listing = root / 'chapters.ffmeta'
            listing.write_text(';FFMETADATA1\n' + ''.join(
                f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start * 1000}\nEND={start * 1000 + 10000}\ntitle=Chapter {n}\n'
                for n, start in enumerate((0, 10, 20, 30), 1)))
            source = root / 'source.mp4'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=64x64:r=5:d=40',
                      '-f', 'ffmetadata', '-i', str(listing), '-map', '0', '-map_chapters', '1', '-c:v', 'libx264',
                      '-g', '5', '-pix_fmt', 'yuv420p', str(source))
            document, _ = chapter_files.read_mp4(str(source), str(root / 'read'))
            for chapter in document['editions'][0]['chapters']:
                chapter['end'] = None
            seen = []
            real = chapter_pictures.fill_missing

            # Remember the places each call is given, then do the real work.
            def spy(chapters_list, places, *rest, **more):
                seen.append(list(places))
                return real(chapters_list, places, *rest, **more)

            with patch.object(chapter_pictures, 'fill_missing', spy):
                printed, failed = run_job(remux_job(source, root / 'out.mp4', trim={'start': '12', 'end': '25'},
                                                    chapters=json.loads(json.dumps(document))))
            self.assertFalse(failed, printed[-2000:])
            self.assertTrue(seen, 'the pictures were not asked for')
            # Each place is (output start, output end, file, shift); the end must be the cut's length, 13 s.
            for places in seen:
                self.assertEqual(len(places), 1)
                self.assertIsNotNone(places[0][1], 'no end limit: a frame could come from after the cut end')
                self.assertAlmostEqual(float(places[0][1]), 13.0, delta=1.0)


if __name__ == '__main__':
    unittest.main()
