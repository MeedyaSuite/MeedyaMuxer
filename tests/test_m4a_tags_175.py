# Check that tags FFmpeg never writes to M4A are written back once (#175 S1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg on a generated MKV. Nothing is played."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class M4aTags(unittest.TestCase):
    def test_tags_ffmpeg_never_writes_to_m4a_are_written_back_once(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            base = media.make_clip(folder / 'base.mp4', media.H264, 0, seconds=2)
            source = folder / 'tags.mkv'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-map', '0', '-c', 'copy',
                      '-metadata', 'title=Programme', '-metadata', 'DIRECTOR=A Director', '-metadata', 'RATING=PG',
                      '-metadata', 'URL=https://example.org/x', source)
            output = folder / 'tags.m4a'
            worker.export_audio(source, output, lambda _: None)
            tags = {}
            for key, value in worker.probe(output)['format'].get('tags', {}).items():
                tags.setdefault(key.lower(), []).append(value)
            self.assertEqual(tags.get('director'), ['A Director'])
            self.assertEqual(tags.get('rating'), ['PG'])
            self.assertEqual(tags.get('url'), ['https://example.org/x'])
            # The title FFmpeg writes itself is not written a second time.
            self.assertEqual(tags.get('title'), ['Programme'])


if __name__ == '__main__':
    unittest.main()
