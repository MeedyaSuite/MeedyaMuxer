# The fixes for the independent review of the #183 and triage fixes (#185). One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
# Path builds file paths portably.
from pathlib import Path
# shutil.which finds mkvmerge on PATH.
import shutil
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives a scratch folder deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Worker module under test.
import remux_helper as worker
# Shared helper that joins clip sections and returns the worker's final message or raises AssertionError.
from test_exact_sections import sections_joined

# True only when FFmpeg, x264 and mkvmerge are present; otherwise the classes are skipped.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))
# Move every sound packet from 1 s on 0.1 s later: a hole of 100 ms inside the clip.
# FFmpeg setts bitstream-filter expression: from 1 second on (1/TB is 1 s in timebase units) add 0.1 s to every
# presentation (PTS) and decoding (DTS) timestamp, creating the gap.
HOLE = "setts=pts='if(gte(PTS,1/TB),PTS+0.1/TB,PTS)':dts='if(gte(DTS,1/TB),DTS+0.1/TB,DTS)'"


# Protects review #185 finding: uncompressed (PCM) sound with a gap inside a clip, or ending too early, cannot be
# joined into MOV or MP4 without moving the sound out of step, so it must be refused and say 'Choose MKV output'.
# Skipped when the media tools are missing.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class SoundHoleTests(unittest.TestCase):
    # Runs once for the class.
    @classmethod
    # Creates the shared scratch folder.
    def setUpClass(cls):
        # Scratch folder for this class.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # Remember the folder path.
        cls.folder = Path(folder.name)

    # Test helper. Makes a 3-second MKV with the given sound codec, then rewrites its sound timestamps to open a 100 ms
    # hole. Takes a name and codec; returns the holed MKV path.
    def clip_with_hole(self, name, codec):
        # Unbroken source clip.
        whole = media.make_clip(self.folder / f'{name}-whole.mkv', media.H264, 0, seconds=3, codec=codec)
        # Path of the clip with the gap.
        holed = self.folder / f'{name}.mkv'
        # Stream-copy everything but apply the HOLE filter to audio (-bsf:a) only.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', whole, '-map', '0', '-c', 'copy',
                  '-bsf:a', HOLE, holed)
        # Return the damaged clip.
        return holed

    # Test helper. Tries to join the clips to the given extension, expects the helper to raise AssertionError, checks no
    # output exists, and returns the error text.
    def refused(self, clips, extension):
        # Unique output name; the number of files already in the folder keeps names from clashing.
        output = self.folder / f'out-{len(list(self.folder.iterdir()))}.{extension}'
        # The join must be refused.
        with self.assertRaises(AssertionError) as caught:
            # Join each clip whole (no start or end trims).
            sections_joined([(clip, None, None) for clip in clips], output)
        # A refused join leaves no file.
        self.assertFalse(output.exists())
        # Hand back the message for the caller's checks.
        return str(caught.exception)

    # Scenario: two PCM clips each with a 100 ms hole are joined to MOV and MP4. Expectation: refused with 'Choose MKV output'.
    # A failure means the join would silently shift the sound against the picture.
    def test_185_a_hole_inside_a_pcm_clip_is_refused_not_joined_with_the_sound_moved(self):
        # Two holed PCM clips.
        clips = [self.clip_with_hole(f'pcm{n}', 'pcm') for n in range(2)]
        # Both formats.
        for extension in ('mov', 'mp4'):
            # Report each separately.
            with self.subTest(extension=extension):
                # The refusal must offer MKV as the way out.
                self.assertIn('Choose MKV output', self.refused(clips, extension))

    # Scenario: PCM sound that ends 100 ms short is refused for MOV, while sound ending only 4 ms or 10 ms short joins fine.
    # A failure means the tolerance is wrong: too tight rejects normal files, too loose lets drift through.
    def test_185_pcm_that_stops_100_ms_early_is_refused_but_4_and_10_ms_still_join(self):
        # Two clips whose sound stops at 2.9 s of a 3 s picture.
        early = [media.make_clip(self.folder / f'early{n}.mov', media.H264, n, seconds=3, codec='pcm',
                                 sound_seconds=2.9) for n in range(2)]
        # The 100 ms shortfall is refused.
        self.assertIn('Choose MKV output', self.refused(early, 'mov'))
        # Try 4 ms (2.996 s) and 10 ms (2.99 s) shortfalls.
        for short in (2.996, 2.99):
            # Two clips with that small shortfall.
            clips = [media.make_clip(self.folder / f'short{short}-{n}.mov', media.H264, n, seconds=3, codec='pcm',
                                     sound_seconds=short) for n in range(2)]
            # Where the join goes.
            output = self.folder / f'short{short}.mov'
            # Small shortfalls join and pass the worker's own verification.
            self.assertIn('Joined and verified 2 clip(s)', sections_joined([(c, None, None) for c in clips], output))


# Protects review finding #127: chapters stored out of order in an MKV must be refused for MP4 and MOV, not
# quietly dropped, while chapters in order still copy. Skipped when the media tools are missing.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class UnsortedChapterTests(unittest.TestCase):
    # Runs once for the class.
    @classmethod
    # Creates the scratch folder and a 6-second base clip.
    def setUpClass(cls):
        # Scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # Remember the folder path.
        cls.folder = Path(folder.name)
        # Base clip long enough for three 1.5 s chapters.
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=6)

    # Scenario: an MKV with chapters Two, One, Three (start times 3.0, 1.5, 4.5 s) is remuxed to MP4 and MOV.
    # Expectation: ValueError 'stored out of order' and no output. A failure means chapters would be lost or reordered silently.
    def test_127_chapters_stored_out_of_order_are_refused_for_mp4_and_mov_not_dropped(self):
        # Build the MKV with the chapters in the wrong order; times are in milliseconds.
        source = media.add_text(self.base, self.folder / 'unsorted.mkv',
                                chapters=[(3000, 4500, 'Two'), (1500, 3000, 'One'), (4500, 6000, 'Three')])
        # Both formats.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Where the output would go.
                output = self.folder / f'unsorted.{extension}'
                # The remux must raise ValueError whose text matches the pattern.
                with self.assertRaisesRegex(ValueError, 'stored out of order'):
                    # Run the real remux.
                    worker.remux(source, output, lambda _: None)
                # No partial file is left.
                self.assertFalse(output.exists())

    # Scenario: the same chapters stored in order are remuxed to MP4. Expectation: titles One, Two, Three come out.
    # A failure means the new refusal also blocks good files.
    def test_127_chapters_in_order_still_copy(self):
        # MKV with ordered chapters.
        source = media.add_text(self.base, self.folder / 'sorted.mkv',
                                chapters=[(1500, 3000, 'One'), (3000, 4500, 'Two'), (4500, 6000, 'Three')])
        # Output MP4.
        output = self.folder / 'sorted.mp4'
        # Run the real remux.
        worker.remux(source, output, lambda _: None)
        # Read the chapter titles back from the output via probe and compare in order.
        self.assertEqual([worker.user_tags(c).get('title') for c in worker.probe(output)['chapters']],
                         ['One', 'Two', 'Three'])


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
