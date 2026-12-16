# Check that tags FFmpeg never writes to M4A are written back once (#175 S1).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg on a generated MKV. Nothing is played."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# sys: edits the import search path.
import sys
# tempfile: scratch folder removed after the test.
import tempfile
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker loads without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared media helper.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and makes small generated clips.
import media_fixtures as media
# The main worker module under test.
import remux_helper as worker


# Protects audio export to M4A: FFmpeg's MP4 writer drops some tags (director, rating, URL), and the worker writes
# them back exactly once. Skipped without FFmpeg and the x264 encoder. A failure means tags are lost on export, or
# duplicated.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class M4aTags(unittest.TestCase):
    # Scenario: build an MKV carrying four tags, export it to M4A, read the tags back. A failure means one of the
    # dropped tags did not return, or the title (which FFmpeg does write) was written twice.
    def test_tags_ffmpeg_never_writes_to_m4a_are_written_back_once(self):
        # Scratch folder that is deleted when the block ends.
        with tempfile.TemporaryDirectory() as folder:
            # Convert the text name to a Path.
            folder = Path(folder)
            # Make a 2-second H.264 clip to use as the picture and sound source.
            base = media.make_clip(folder / 'base.mp4', media.H264, 0, seconds=2)
            # The MKV that will carry the tags.
            source = folder / 'tags.mkv'
            # Copy every stream into an MKV and attach four tags: title, director, rating and URL.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-map', '0', '-c', 'copy',
                      '-metadata', 'title=Programme', '-metadata', 'DIRECTOR=A Director', '-metadata', 'RATING=PG',
                      '-metadata', 'URL=https://example.org/x', source)
            # Where the exported audio file will go.
            output = folder / 'tags.m4a'
            # Export; the lambda ignores progress updates.
            worker.export_audio(source, output, lambda _: None)
            # Collect tags by lower-case name; each key maps to a list so repeats are visible.
            tags = {}
            # Read the container-level tags with ffprobe.
            for key, value in worker.probe(output)['format'].get('tags', {}).items():
                # setdefault creates the list on first use, then append records every occurrence.
                tags.setdefault(key.lower(), []).append(value)
            # Director must appear exactly once.
            self.assertEqual(tags.get('director'), ['A Director'])
            # Rating must appear exactly once.
            self.assertEqual(tags.get('rating'), ['PG'])
            # URL must appear exactly once.
            self.assertEqual(tags.get('url'), ['https://example.org/x'])
            # The title FFmpeg writes itself is not written a second time.
            self.assertEqual(tags.get('title'), ['Programme'])


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
