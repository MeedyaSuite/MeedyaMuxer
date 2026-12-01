# Reproduce and check the review findings of #173 (run plan, after P18). One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import sections_joined

READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class Finding173Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)

    def test_1_m4a_from_an_mkv_with_titled_tracks(self):
        source = self.folder / 'titled.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy',
                  '-metadata', 'title=Whole File', '-metadata', 'date_recorded=2024-05-06',
                  '-metadata:s:a:0', 'title=Track Name', '-metadata:s:v:0', 'title=Picture Name', source)
        output = self.folder / 'titled.m4a'
        worker.export_audio(source, output, lambda _: None)
        tags = {k.lower(): v for k, v in worker.probe(output)['format'].get('tags', {}).items()}
        self.assertEqual(tags.get('title'), 'Whole File')
        self.assertEqual(tags.get('date_recorded'), '2024-05-06')
        # No second title, whatever its capitals.
        shown = subprocess.run((media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-show_entries',
                                'format_tags', '-of', 'json', str(output)), capture_output=True, text=True).stdout
        self.assertEqual([k for k in json.loads(shown)['format']['tags'] if k.lower() == 'title'], ['title'])

    def test_2_a_short_subrip_cue_across_a_cut_is_still_refused(self):
        # A cue of two letters ("OK") is a real cue, not an empty gap sample of MP4 text.
        clip = media.add_text(self.base, self.folder / 'ok.mkv', cues=[(1500, 2600, 'OK')])
        other = media.add_text(media.make_clip(self.folder / 'other.mp4', media.H264, 1, seconds=3),
                               self.folder / 'other.mkv', cues=[(100, 600, 'No')])
        output = self.folder / 'ok-joined.mkv'
        with self.assertRaises(AssertionError) as caught:
            sections_joined([(other, None, None), (clip, 2, None)], output, times=True)
        self.assertIn('on screen across the cut', str(caught.exception))
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
