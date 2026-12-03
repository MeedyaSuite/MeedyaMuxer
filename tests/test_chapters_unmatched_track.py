# A chapter-language track that does not line up with the main one is never deleted silently (review finding 3).
# Copyright © 2026 MWBM Partners. All rights reserved.
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_mp4
import chapter_saving as saving
import media_fixtures as media


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class UnmatchedChapterTrack(unittest.TestCase):
    def make(self, folder):
        source = fx.flat_mp4(folder, 'two.mp4')
        original = chapter_mp4.chapter_track

        def patched(number, tag, texts, starts, total, movie_duration, chunk_offset):
            if tag == 'fr':   # one chapter more than the main track
                texts, starts = texts + ['Extra FR'], starts + [starts[-1] + 9000]
            return original(number, tag, texts, starts, total, movie_duration, chunk_offset)
        chapter_mp4.chapter_track = patched
        try:
            chapter_mp4.write_chapters(source, [(0, None, {'en': 'Intro', 'fr': 'Intro FR'}),
                                                (1_500_000_000, None, {'en': 'Main', 'fr': 'Principal'})], ['en', 'fr'])
        finally:
            chapter_mp4.chapter_track = original
        return source

    def test_the_save_is_refused_and_the_file_is_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = self.make(folder)
            saver = saving.Saver(folder)
            document, info = saver.read(source)
            self.assertTrue(any('does not match' in note for note in info['notes']))
            before = saving.sha(source)
            with self.assertRaisesRegex(ValueError, 'would delete it'):
                saver.save(source, lambda d: d['editions'][0]['chapters'][1]['names'][0].update(name='Main edited'))
            self.assertEqual(saving.sha(source), before)
            self.assertIn(b'Principal', source.read_bytes())
            self.assertEqual(saver.leftovers(source), [])
            self.assertEqual(chapter_files.unmatched_chapter_tracks(source), ['fr'])


if __name__ == '__main__':
    unittest.main()
