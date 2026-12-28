# Tests for the AAC plan and the moving-video flag in the file inspection (issue #388, D-233).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

# How it fits: the app's queue shows, before a job runs, whether an AAC copy of each audio track will
# be made (the "AAC plan": which tracks get a copy without changes, which only if rate, precision or speakers change,
# and notes). The worker builds that plan in src/engine/remux_helper.py (queue_inspection and queue_aac_plan). These tests run it
# on real generated files, because the plan depends on what ffprobe reports, and a failure means the queue would
# promise the wrong AAC copy or hide a moving-video capability.
"""Generated clips with ffmpeg: AAC already present, a track that needs no change, a track that needs a change of rate,
no encoder found, and an audio file with cover art (not a moving video)."""
from pathlib import Path  # Builds file paths.
import shutil  # Finds programs on PATH.
import subprocess  # Runs ffmpeg.
import sys  # Adds the source folder to the import path.
import tempfile  # Makes a scratch folder.
import unittest  # The test framework.
from unittest.mock import patch  # Replaces the encoder lookup in one test.

# The worker's source folder is not a package, so put it on the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import remux_helper as worker  # The worker, for the inspection.

# The program that makes the test clips; None when missing, which skips every test here.
FFMPEG = shutil.which('ffmpeg')


# Whether a usable AAC encoder exists on this machine (the plan with real layouts needs one).
def encoder_found():
    # selected_aac_encoder raises RuntimeError when none works.
    try:
        # Ask for it.
        worker.selected_aac_encoder()
    # None found.
    except RuntimeError:
        # Say so.
        return False
    # Found.
    return True


# Protects: the shape of the aacPlan answer (lists of track numbers plus notes), its "unknown" value (None) when no
# encoder can be found, and the motion-video capability that must not count cover art. Each test makes no sound; clips are one second long.
# The AAC plan on real generated files.
@unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
class AacPlanTests(unittest.TestCase):
    # Builds the clips once.
    @classmethod
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        cls.folder = tempfile.TemporaryDirectory(prefix='aacplan-')
        # Remove it when the class is done.
        cls.addClassCleanup(cls.folder.cleanup)
        # Shorthand for the folder.
        base = Path(cls.folder.name)
        # Shorthand for a one-second tone input.
        tone = ['-f', 'lavfi', '-i', 'sine=d=1:r=48000']
        # Dolby Digital (AC-3) stereo only: an AAC copy is needed and needs no change.
        cls.ac3 = base / 'ac3.mkv'
        # Run ffmpeg to make it.
        subprocess.run([FFMPEG, '-v', 'error', '-y', *tone, '-c:a', 'ac3', '-metadata:s:a:0', 'language=eng',
                        str(cls.ac3)], check=True)
        # AAC and AC-3 stereo in the same language: the AAC copy already exists.
        cls.both = base / 'both.mkv'
        # Two tone inputs, the first kept as AAC and the second as AC-3.
        subprocess.run([FFMPEG, '-v', 'error', '-y', *tone, *tone, '-map', '0', '-map', '1', '-c:a:0', 'aac',
                        '-c:a:1', 'ac3', '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=eng',
                        str(cls.both)], check=True)
        # 24-bit 96 kHz FLAC: an AAC copy needs a change of rate and precision.
        cls.hires = base / 'hires.mkv'
        # Convert the tone to 32-bit samples at 96 kHz before FLAC.
        subprocess.run([FFMPEG, '-v', 'error', '-y', *tone, '-af', 'aformat=sample_fmts=s32:sample_rates=96000',
                        '-c:a', 'flac', '-metadata:s:a:0', 'language=eng', str(cls.hires)], check=True)
        # AAC only: nothing to plan, and no encoder is needed to know that.
        cls.aac_only = base / 'aac.mkv'
        # Make it.
        subprocess.run([FFMPEG, '-v', 'error', '-y', *tone, '-c:a', 'aac', str(cls.aac_only)], check=True)
        # A picture used as cover art.
        picture = base / 'cover.png'
        # One generated frame.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=32x32:d=1',
                        '-frames:v', '1', str(picture)], check=True)
        # An MP3 with cover art: audio plus a still picture, no moving video.
        cls.cover = base / 'cover.mp3'
        # Attach the picture as cover art (the "attached_pic" disposition).
        subprocess.run([FFMPEG, '-v', 'error', '-y', *tone, '-i', str(picture), '-map', '0', '-map', '1',
                        '-c:a', 'libmp3lame', '-c:v', 'png', '-disposition:v', 'attached_pic', str(cls.cover)],
                       check=True)
        # A real moving video with sound.
        cls.video = base / 'video.mkv'
        # Make it.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=d=1:s=64x64:r=25', *tone,
                        '-c:v', 'libx264', '-c:a', 'ac3', str(cls.video)], check=True)

    # Inspects a generated file the way the app does.
    def inspect(self, path):
        # The worker's own call.
        return worker.queue_inspection(worker.probe(path), str(path))

    # Scenario: Dolby Digital stereo only. A failure means a plain copy would be planned wrongly, or counted as a change.
    # A track that needs an AAC copy and no change: both lists name it, nothing is "changing".
    @unittest.skipUnless(encoder_found(), 'an AAC encoder is needed')
    def test_copy_needed_without_change(self):
        # Inspect the AC-3 file.
        plan = self.inspect(self.ac3)['aacPlan']
        # Track 0 gets an AAC copy either way.
        self.assertEqual(plan['withoutChanges'], [0])
        # The AAC copy is also planned when changes are allowed.
        self.assertEqual(plan['withChanges'], [0])
        # No change of rate, precision or speakers.
        self.assertEqual(plan['changing'], [])

    # Scenario: AAC and AC-3 in the same language. A failure means the app would plan a duplicate AAC copy.
    # An AAC track already matches: nothing is planned and the note says why.
    @unittest.skipUnless(encoder_found(), 'an AAC encoder is needed')
    def test_aac_already_present(self):
        # Inspect the AAC + AC-3 file.
        plan = self.inspect(self.both)['aacPlan']
        # No copy is made.
        self.assertEqual((plan['withoutChanges'], plan['withChanges']), ([], []))
        # The run's own skip line is carried over.
        self.assertTrue(any('Existing AAC track' in note for note in plan['notes']), plan['notes'])

    # Scenario: 24-bit 96 kHz FLAC. A failure means a change of rate or precision would be hidden from the user.
    # A source that needs a change: only the "changes allowed" list has it.
    @unittest.skipUnless(encoder_found(), 'an AAC encoder is needed')
    def test_copy_needs_a_change(self):
        # Inspect the high-resolution FLAC file.
        plan = self.inspect(self.hires)['aacPlan']
        # Forbidden changes: nothing. Allowed: track 0, and it is marked as changing.
        self.assertEqual(plan['withoutChanges'], [])
        # When changes are allowed, track 0 is planned.
        self.assertEqual(plan['withChanges'], [0])
        # And it is marked as a track whose copy changes rate, precision or speakers.
        self.assertEqual(plan['changing'], [0])

    # Scenario: AAC only. The patched lookup raises if called, so a failure means the plan needlessly asks for an encoder (slow, and wrong when none exists).
    # Only AAC audio: the plan is empty and no encoder lookup happens.
    def test_aac_only_needs_no_encoder(self):
        # Make the lookup fail loudly if it is called.
        with patch.object(worker, 'selected_aac_encoder', side_effect=AssertionError('no lookup expected')):
            # Inspect.
            plan = self.inspect(self.aac_only)['aacPlan']
        # An honest empty plan, not "unknown".
        self.assertEqual(plan, {'withoutChanges': [], 'withChanges': [], 'changing': [], 'notes': []})

    # Scenario: the encoder lookup fails. A failure means the app would show a false plan instead of "unknown".
    # No usable encoder: the plan is unknown (None), so the app keeps the option available.
    def test_no_encoder_means_unknown(self):
        # Pretend no encoder was found.
        with patch.object(worker, 'selected_aac_encoder', side_effect=RuntimeError('No usable AAC encoder.')):
            # Inspect a file that would need an AAC copy.
            info = self.inspect(self.ac3)
        # Unknown.
        self.assertIsNone(info['aacPlan'])

    # Scenario: calls queue_aac_plan directly. A failure means the inspection and the run no longer share one plan function.
    # The same function the run uses, called directly with the encoder's layouts.
    @unittest.skipUnless(encoder_found(), 'an AAC encoder is needed')
    def test_plan_function_with_given_layouts(self):
        # A movie of the AC-3 file and the languages the run would read.
        movie = worker.probe(self.ac3)
        # The same language map the inspection builds.
        languages = worker.source_title_languages(str(self.ac3), movie)
        # With the encoder's layouts the plan names track 0.
        self.assertEqual(worker.queue_aac_plan(movie, languages, worker.selected_aac_encoder()[2])['withChanges'], [0])
        # With no layouts known the plan is unknown.
        self.assertIsNone(worker.queue_aac_plan(movie, {}, None))

    # Scenario: audio with a cover, a real video and audio only. A failure means cover art would be treated as video (the older "video" flag still does count it, on purpose).
    # A cover picture is not a moving video; a real video is.
    def test_motion_video_capability(self):
        # Audio with cover art: has "video" (the cover) but not "motion-video".
        info = self.inspect(self.cover)
        # The old flag still counts the cover, which is why the new one exists.
        self.assertIn('video', info['capabilities'])
        # The old "video" flag counts the cover, but the new motion-video capability must not.
        self.assertNotIn('motion-video', info['capabilities'])
        # A real video has both.
        info = self.inspect(self.video)
        # A real video has the motion-video capability.
        self.assertIn('motion-video', info['capabilities'])
        # A file with audio only has neither.
        self.assertNotIn('motion-video', self.inspect(self.aac_only)['capabilities'])


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest's command line.
    unittest.main()
