# Tests that long uncompressed sound is re-ordered chunk by chunk, not frame by frame (D-604, refines D-602).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the time-ordered web-optimised rewrite (D-594) used to read one list entry for every sample, and uncompressed
# 16-bit sound has one sample for every audio frame, so a MOV or MP4 with more than about 4 minutes of 48 kHz PCM went over
# the 12 million sample limit and got no streaming-layout fix (D-602 only added the log line). Now an uncompressed sound
# track is read as units of whole chunks (one piece for each second of media time), so a long file costs a few thousand
# units and a few tens of megabytes. Every other track is still read sample by sample.
"""Uncompressed sound of any length is moved in blocks; the limit counts units; nothing in the file changes but its order."""
# itertools gives an easy way to compare long runs.
import itertools
# shutil removes the working folder.
import shutil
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
import test_mp4_layout_sparse_and_pcm as sparse  # noqa: E402
import web_optimised  # noqa: E402

# Everything with files needs FFmpeg and the x264 encoder.
READY = bool(media.FFMPEG) and media.has_encoder('libx264')


# The compact list of equal sizes behaves like the list it replaces.
class SameSizesTests(unittest.TestCase):
    # Scenario: length, indexing, slicing, iteration and equality agree with a real list.
    def test_it_behaves_like_a_list_of_equal_numbers(self):
        # Ten samples of 4 bytes.
        same = mp4_edits._SameSizes(4, 10)
        self.assertEqual(len(same), 10)
        self.assertEqual(same[3], 4)
        self.assertEqual(same[-1], 4)
        self.assertEqual(len(same[2:7]), 5)
        self.assertEqual(sum(same[2:7]), 20)
        self.assertEqual(list(same), [4] * 10)
        self.assertEqual(same, [4] * 10)
        self.assertEqual(same, mp4_edits._SameSizes(4, 10))
        # A different size or count is different.
        self.assertNotEqual(same, mp4_edits._SameSizes(2, 10))
        self.assertNotEqual(same, mp4_edits._SameSizes(4, 9))
        self.assertNotEqual(same, [4] * 9)
        with self.assertRaises(IndexError):
            same[10]

    # Scenario: the running totals of equal sizes are a product.
    def test_the_chunk_stretches_need_no_list_of_totals(self):
        # Three chunks of 5 frames of 4 bytes, two touching and one apart.
        spans, used = mp4_edits._chunk_spans(mp4_edits._SameSizes(4, 15), [(1, 5, 1)], [100, 120, 500])
        self.assertEqual(spans, [(100, 40), (500, 20)])
        self.assertEqual(used, 15)
        # The same answer as the list of sizes gives.
        self.assertEqual((spans, used), mp4_edits._chunk_spans([4] * 15, [(1, 5, 1)], [100, 120, 500]))


# Finding the first sample of the next block of media time in the time-to-sample rows.
class FirstSampleTests(unittest.TestCase):
    # Scenario: rows of different lengths, a boundary inside a row, in a later row, and past the end.
    def test_the_first_sample_at_or_after_a_time(self):
        # 100 samples of 10 ticks (0..990), then 50 of 20 ticks (1000..1980).
        rows = [(0, 0, 100, 10), (100, 1000, 50, 20)]
        # Inside the first row, and exactly on a sample.
        self.assertEqual(mp4_edits._first_sample_from(rows, 0, 0, 25)[0], 3)
        self.assertEqual(mp4_edits._first_sample_from(rows, 0, 0, 30)[0], 3)
        # Never before the sample to start from.
        self.assertEqual(mp4_edits._first_sample_from(rows, 0, 50, 25)[0], 50)
        # Inside the second row.
        self.assertEqual(mp4_edits._first_sample_from(rows, 0, 0, 1010)[0], 101)
        # Past the end: the sample count.
        self.assertEqual(mp4_edits._first_sample_from(rows, 0, 0, 5000)[0], 150)
        # A row of samples that all start at one time.
        self.assertEqual(mp4_edits._first_sample_from([(0, 0, 10, 0), (10, 5, 4, 5)], 0, 0, 3)[0], 10)


# A small PCM and picture file with a text track at the end, and the shared checks.
@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class PcmUnitsTests(unittest.TestCase):
    # Make a MOV with 16-bit PCM sound and a tiny picture track, plus a text track in a block at the very end.
    def make(self, seconds, rate=8000):
        # A folder of its own.
        root = Path(tempfile.mkdtemp(prefix='pcmunits-'))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        # The clip.
        clip = root / 'clip.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=128x72:r=10:d={seconds}',
                  '-f', 'lavfi', '-i', f'sine=f=440:r={rate}:d={seconds}', '-ac', '2', '-c:v', 'libx264', '-b:v', '100k',
                  '-c:a', 'pcm_s16le', '-f', 'mov', clip)
        # A donor text track.
        srt = root / 'donor.srt'
        srt.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n\n', encoding='utf-8')
        donor = root / 'donor.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', srt, '-c:s', 'mov_text', donor)
        # The clip with the text track at the very end.
        return interleave.add_tail_track(clip, donor, root / 'tail.mov', seconds)

    # The checks every re-ordered file must pass: time-ordered, web-optimised, the same bytes, the same sound, 'already' again.
    def assert_reordered(self, source, target):
        # In playing order now, with nothing the code cannot judge.
        self.assertIsNone(mp4_edits.layout_problem(target))
        self.assertIsNone(mp4_edits.layout_refusal(target))
        # The index is in front.
        self.assertTrue(library.movie_layout(target)['fast_start'])
        # Every track holds the same sizes and the same bytes (the whole sound track as one hash).
        self.assertEqual(mp4_edits._digest_tracks(source), mp4_edits._digest_tracks(target))
        # What a listener hears is the same.
        self.assertEqual(sparse.decoded_sound(source), sparse.decoded_sound(target))
        # A second pass has nothing to do and says nothing about the limit.
        said = []
        self.assertEqual(web_optimised.optimise(target, say=said.append, setting=True), 'already')
        self.assertFalse([line for line in said if 'too many samples' in line], said)

    # Scenario: reading the sound as units gives the same pieces as reading it frame by frame.
    def test_units_are_the_same_pieces_as_the_sample_by_sample_reading(self):
        # The file and its index payload.
        path = self.make(6)
        found = mp4_edits._layout_input(path)
        boxes, body = found
        ranges = [(start + header, start + size) for kind, start, size, header in boxes if kind == b'mdat']
        # By units (normal).
        units = mp4_edits._layout_tracks(body, ranges)
        # Frame by frame: the helper hands back a plain list, so the unit reading is not used.
        real = mp4_edits._sample_sizes

        # A copy that returns real lists.
        def as_lists(table, handler):
            # The true answer, as a list.
            sizes, doubt = real(table, handler)
            return list(sizes), doubt
        with patch.object(mp4_edits, '_sample_sizes', as_lists):
            samples = mp4_edits._layout_tracks(body, ranges)
        # The sound track really was read by units in the first and by samples in the second.
        sound = [place for place, track in enumerate(units) if track['handler'] == b'soun'][0]
        self.assertIn('pieces', units[sound])
        self.assertNotIn('pieces', samples[sound])
        # Every track gives the same pieces, spans and descriptions.
        for one, other in zip(units, samples):
            self.assertEqual(mp4_edits._pieces(one), mp4_edits._pieces(other))
            for first, count, size, _ in mp4_edits._pieces(one):
                self.assertEqual(mp4_edits._piece_runs(one, first, count), mp4_edits._piece_runs(other, first, count))
                self.assertEqual(mp4_edits._piece_span(one, first, count), mp4_edits._piece_span(other, first, count))
                self.assertEqual(mp4_edits._piece_description(one, first), mp4_edits._piece_description(other, first))
            self.assertEqual(one['count'], other['count'])
            self.assertEqual(one['used'], other['used'])

    # Scenario: a low limit that is under the frame count but over the unit count still re-orders the file.
    def test_the_limit_counts_units_so_a_low_limit_does_not_stop_the_sound(self):
        # 6 s at 8 kHz stereo: 48,000 frames, about 60 picture samples and a few chunks.
        path = self.make(6)
        original = Path(path).read_bytes()
        copy = Path(path).with_name('copy.mov')
        copy.write_bytes(original)
        # A limit far below the frame count, above the unit count.
        said = []
        with patch.object(mp4_edits, 'SAMPLE_LIMIT', 5000):
            self.assertEqual(web_optimised.optimise(str(copy), say=said.append, setting=True), 'done')
            self.assertFalse([line for line in said if 'too many samples' in line], said)
            self.assert_reordered(path, str(copy))

    # Scenario: the limit still stops a file that has too many units, and says so.
    def test_a_file_over_the_unit_limit_is_still_refused_and_says_so(self):
        path = self.make(6)
        said = []
        with patch.object(mp4_edits, 'SAMPLE_LIMIT', 1):
            self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'done')
            self.assertTrue(any('old order' in line and 'too many samples' in line for line in said), said)
            self.assertEqual(mp4_edits.layout_refusal(path), 'it has too many samples to re-order')

    # Scenario: a 5-minute 48 kHz stereo PCM file has 14.4 million frames, more than the old limit of 12 million.
    def test_five_minutes_of_pcm_over_the_old_limit_is_re_ordered(self):
        # The frames are over the old limit, the file is small.
        path = self.make(300, rate=48000)
        self.assertGreater(300 * 48000, 12_000_000)
        copy = Path(path).with_name('five.mov')
        copy.write_bytes(Path(path).read_bytes())
        # It is not in playing order to begin with, and it can be judged.
        self.assertIsNotNone(mp4_edits.layout_problem(str(copy)))
        said = []
        self.assertEqual(web_optimised.optimise(str(copy), say=said.append, setting=True), 'done')
        self.assertFalse([line for line in said if 'too many samples' in line], said)
        self.assert_reordered(path, str(copy))
        # The sound track kept every frame.
        sound = mp4_edits._digest_tracks(str(copy))[1][0]
        self.assertEqual(len(sound), 300 * 48000)
        self.assertEqual(sum(itertools.islice(iter(sound), 1)), 4)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    unittest.main()
