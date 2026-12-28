# Tests of two checks added to the time-ordered layout (D-602, refines D-601 and D-597).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: after the web-optimised re-order the 'stsc' table legitimately changes (samples are regrouped into other chunks),
# so it is not compared; what it MEANS is: the sample-description number every sample uses. And a file with more than 12 million
# samples is not re-ordered: the Run Log must say so also when its index is already in front ('already').
"""Description numbers are compared by meaning after a re-order; the sample limit is named in the log for 'already' files."""
# shutil removes the working folder.
import shutil
# struct reads and writes the table fields.
import struct
# sys sets the import path.
import sys
# tempfile makes the private working folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch changes a function or constant for one test.
from unittest.mock import patch

# Put src/engine and tests on the import path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
# The code under test and the fixtures (late imports are intended).
import library_metadata as library  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import test_mp4_layout_interleave as interleave  # noqa: E402
import web_optimised  # noqa: E402

# Everything with files needs FFmpeg and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# The description digest on its own: the meaning, not the grouping.
class DescriptionDigestTests(unittest.TestCase):
    # The same numbers in other chunks give the same digest; one changed number gives another.
    def test_regrouping_keeps_the_digest_and_one_changed_description_changes_it(self):
        # Ten samples: five use description 1, then five use description 2 (two chunks of 5).
        before = mp4_edits._description_digest([(1, 5, 1), (2, 5, 2)], 2, 10)
        # Regrouped into one chunk of 5, then five chunks of 1: the same number for every sample.
        same = mp4_edits._description_digest([(1, 5, 1), (2, 1, 2)], 6, 10)
        # The same meaning, so the same digest.
        self.assertEqual(before, same)
        # One sample (the sixth) now using description 1 instead of 2 changes the meaning.
        other = mp4_edits._description_digest([(1, 5, 1), (2, 1, 1), (3, 1, 2)], 6, 10)
        self.assertNotEqual(before, other)
        # Six samples with description 1 and four with 2 is another meaning too.
        self.assertNotEqual(before, mp4_edits._description_digest([(1, 3, 1), (3, 2, 2)], 4, 10))


# After a real re-order, a changed description number is refused and nothing is changed.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class DescriptionRefusedTests(unittest.TestCase):
    # A clip with a tail track (so the re-order runs), a working folder, and a way to damage the copy before the check.
    def make(self):
        # A folder of its own.
        root = Path(tempfile.mkdtemp(prefix='descr-'))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        # 24 s of 640x360 picture at 6 Mbit/s with 16-bit PCM (big enough that the track at the end lies far away).
        clip = root / 'clip.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=24',
                  '-f', 'lavfi', '-i', 'anoisesrc=d=24:r=48000:seed=3', '-ac', '2', '-c:v', 'libx264', '-b:v', '6M',
                  '-maxrate', '6M', '-bufsize', '12M', '-c:a', 'pcm_s16le', '-strict', '-2', clip)
        # A donor text track.
        srt = root / 'donor.srt'
        srt.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n\n', encoding='utf-8')
        donor = root / 'donor.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', srt, '-c:s', 'mov_text', donor)
        # The clip with a small track at the very end.
        return interleave.add_tail_track(clip, donor, root / 'tail.mp4', 24)

    # Change the description number in the first row of the second 'stsc' (the sound) of a file, in place.
    @staticmethod
    def damage(path):
        # Read all bytes.
        data = bytearray(Path(path).read_bytes())
        # The second 'stsc' box (the sound track) from the movie index on.
        at = data.find(b'moov')
        for _ in range(2):
            at = data.find(b'stsc', at + 4)
        # Row 1: first chunk, samples per chunk, description (box payload starts 4 bytes after the name; 8 of header fields).
        spot = at + 4 + 8 + 8
        # The other number.
        now = struct.unpack_from('>I', data, spot)[0]
        struct.pack_into('>I', data, spot, 2 if now == 1 else 1)
        # Write back.
        Path(path).write_bytes(bytes(data))

    # Scenario: the copy is damaged just before the check; the check must refuse and the original stays.
    def test_a_changed_description_number_after_the_reorder_is_refused(self):
        # The file and its bytes.
        path = self.make()
        before = Path(path).read_bytes()
        # Damage the copy just before the real check.
        real = mp4_edits._check_fast_start

        # Wrapper: damage the target, then do the real check.
        def damaged(source, target, *args, **kwargs):
            # Change a description number.
            self.damage(target)
            # The real check.
            return real(source, target, *args, **kwargs)
        # The log.
        said = []
        # Run with the damaging check.
        with patch.object(mp4_edits, '_check_fast_start', damaged):
            result = web_optimised.optimise(path, say=said.append, setting=True)
        # Refused, and nothing was changed.
        self.assertEqual(result, 'kept', said)
        self.assertEqual(Path(path).read_bytes(), before)

    # Scenario: the same re-order without damage works (the regrouped 'stsc' table itself is not compared).
    def test_the_same_reorder_without_damage_passes(self):
        # The file.
        path = self.make()
        # Done, with the index first.
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        self.assertTrue(library.movie_layout(path)['fast_start'])


# The 12 million sample note when the index is already in front.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class SampleLimitNoteTests(unittest.TestCase):
    # Scenario: with the limit lowered, the first run moves the index and says so; the second is 'already' and says so too.
    def test_an_already_web_optimised_file_over_the_limit_says_it_was_not_re_ordered(self):
        # The file with a track at the end.
        path = DescriptionRefusedTests.make(self)
        # Lower the limit so this small file is "too big".
        with patch.object(mp4_edits, 'SAMPLE_LIMIT', 1):
            # First run: rewritten with the old box-by-box move.
            first = []
            self.assertEqual(web_optimised.optimise(path, say=first.append, setting=True), 'done')
            self.assertTrue(any('old order' in line and 'too many samples' in line for line in first), first)
            # Second run: the index is in front, so 'already', and the log still says the tracks were not re-ordered.
            second = []
            self.assertEqual(web_optimised.optimise(path, say=second.append, setting=True), 'already')
            self.assertTrue(any('old order' in line and 'too many samples' in line for line in second), second)

    # Scenario: a file that is in order says nothing extra.
    def test_a_file_in_playing_order_says_nothing_extra(self):
        # The file, re-ordered normally.
        path = DescriptionRefusedTests.make(self)
        self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # Again: 'already' and silent.
        said = []
        self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'already')
        self.assertEqual(said, [])


# Run the tests when the file is run directly.
if __name__ == '__main__':
    unittest.main()
