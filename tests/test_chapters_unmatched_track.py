# A chapter-language track that does not line up with the main one is never deleted silently (review finding 3).
# Copyright © 2026 MWBM Partners. All rights reserved.
# This file guards the chapter editor: when an extra-language chapter track (for example French) has a different
# number of chapters from the main track, saving must be refused rather than silently dropping that track.
# It builds a real MP4 with a deliberately mismatched track, then tries to save an edit through chapter_saving.
# Run it with: PYTHONPATH=src:tests /usr/bin/python3 -m unittest discover -s tests -p 'test_chapters_unmatched_track.py'
# Path handles file locations in a portable way.
from pathlib import Path
# sys lets us put the project folders on the import path.
import sys
# tempfile gives a throwaway folder that is deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest

# Make the application source folder importable (parents[1] is the project root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the tests folder importable so the shared fixture modules can be found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Reads chapter files and reports tracks that do not line up.
import chapter_files
# Shared helpers that build small chapter test files.
import chapter_fixtures as fx
# The MP4 chapter writer, whose track builder is swapped out in make().
import chapter_mp4
# The saver under test: reads a file, applies an edit and writes it back safely.
import chapter_saving as saving
# Helpers that know whether FFmpeg is installed.
import media_fixtures as media


# Protects the safety rule that an unmatched language track is never deleted by a save (review finding 3):
# losing a translator's chapter names without warning would be silent data loss.
# Skipped when FFmpeg or MKVToolNix is missing because the fixtures need them.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class UnmatchedChapterTrack(unittest.TestCase):
    # Builds a two-chapter MP4 whose French track has three chapters, one more than the English main track.
    # Takes the folder to write into and returns the path of the finished file.
    def make(self, folder):
        # Start from a plain MP4 with no chapters.
        source = fx.flat_mp4(folder, 'two.mp4')
        # Remember the real track builder so it can be put back afterwards.
        original = chapter_mp4.chapter_track

        # Wrapper that adds an extra chapter to the French track only; same signature as the real function.
        def patched(number, tag, texts, starts, total, movie_duration, chunk_offset):
            # Only the French (fr) track is made uneven.
            if tag == 'fr':   # one chapter more than the main track
                # Append a fake chapter 9000 time units after the last one.
                texts, starts = texts + ['Extra FR'], starts + [starts[-1] + 9000]
            # Hand the (possibly lengthened) data to the real builder.
            return original(number, tag, texts, starts, total, movie_duration, chunk_offset)
        # Swap in the wrapper for the duration of the write.
        chapter_mp4.chapter_track = patched
        # try/finally guarantees the real function is restored even if the write fails.
        try:
            # Write two chapters (0 and 1.5 s in 100 ns units) in English and French.
            chapter_mp4.write_chapters(source, [(0, None, {'en': 'Intro', 'fr': 'Intro FR'}),
                                                (1_500_000_000, None, {'en': 'Main', 'fr': 'Principal'})], ['en', 'fr'])
        finally:
            # Undo the swap so other tests see the real builder.
            chapter_mp4.chapter_track = original
        # The caller gets the file with the mismatched track.
        return source

    # Scenario: a file with an unmatched French track is opened and an English chapter name is edited.
    # Failure would mean the save went ahead (deleting the French track), or left the file changed or left temp files.
    def test_the_save_is_refused_and_the_file_is_unchanged(self):
        # A temporary folder removed automatically at the end of the block.
        with tempfile.TemporaryDirectory() as folder:
            # Convert the name to a Path.
            folder = Path(folder)
            # Build the mismatched file.
            source = self.make(folder)
            # The saver works inside this folder.
            saver = saving.Saver(folder)
            # Reading must succeed but warn about the mismatch.
            document, info = saver.read(source)
            # A note mentioning the mismatch must be shown to the user.
            self.assertTrue(any('does not match' in note for note in info['notes']))
            # Fingerprint the file so we can prove it is untouched later.
            before = saving.sha(source)
            # The save must raise ValueError saying the unmatched track would be deleted.
            with self.assertRaisesRegex(ValueError, 'would delete it'):
                # The edit function renames the second English chapter.
                saver.save(source, lambda d: d['editions'][0]['chapters'][1]['names'][0].update(name='Main edited'))
            # The file bytes are identical, so the refused save changed nothing.
            self.assertEqual(saving.sha(source), before)
            # The French chapter name 'Principal' is still physically in the file.
            self.assertIn(b'Principal', source.read_bytes())
            # No temporary or backup files were left beside the source.
            self.assertEqual(saver.leftovers(source), [])
            # The detector still lists exactly the French track as unmatched.
            self.assertEqual(chapter_files.unmatched_chapter_tracks(source), ['fr'])


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
