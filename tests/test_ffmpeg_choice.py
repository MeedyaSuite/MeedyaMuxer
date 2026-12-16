# Which FFmpeg is in use, the supported range, the notice for a newer one, and the override folder (D-200).
# Copyright © 2026 MWBM Partners. All rights reserved.
# These tests use tiny fake "ffmpeg" shell scripts that only print a version banner, so no real FFmpeg is needed. They cover
# src/engine/ffmpeg_choice.py (version parsing, the notice, the override folder) and how remux_helper and media_analysis use it.
from pathlib import Path  # Path builds file paths.
# os gives access to the environment.
import os
# stat provides the permission bit constants.
import stat
# sys gives access to the import path.
import sys
# tempfile makes temporary folders.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces a function or environment value for one block.
from unittest.mock import patch

# Make src/ importable without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The module that decides which FFmpeg is used and what notice to give.
import ffmpeg_choice
# The media analysis module, which also looks up FFmpeg.
import media_analysis
# The worker, which reports the FFmpeg choice to the Run Log.
import remux_helper as worker


# Test helper: writes a fake ffmpeg (and an empty ffprobe) into `folder`. The fake is a shell script that prints `banner`
# and exits. Returns the path of the fake ffmpeg as text. Used so version handling can be tested with exact banners.
def fake_ffmpeg(folder, banner):
    # Path of the fake ffmpeg.
    path = Path(folder, 'ffmpeg')
    # A two-line script: the shebang line, then echo of the banner.
    path.write_text(f'#!/bin/sh\necho "{banner}"\n')
    # Add the owner-execute bit so the script can be run.
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    # ffprobe only has to exist and be executable (mode 0o755).
    Path(folder, 'ffprobe').write_text('#!/bin/sh\n')
    # Make the fake ffprobe executable (0o755 is read, write and run for the owner, read and run for others).
    Path(folder, 'ffprobe').chmod(0o755)
    # Return the fake ffmpeg's path as text.
    return str(path)


# Protects version reading and the "newer than tested" notice (D-200): a version above the tested range gives a polite
# notice but never blocks a job. A failure means a person is told the wrong thing about their FFmpeg, or a job is stopped.
class VersionTests(unittest.TestCase):
    # Scenario: four real-looking banners and two unreadable ones. Failure means version parsing breaks for the "n" prefix,
    # distributor suffixes, or development builds (N-nnn), which have no usable number.
    def test_versions_are_read_from_the_first_line(self):
        # "9.1" means (9, 1, 0): missing parts are filled with zero.
        self.assertEqual(ffmpeg_choice.parse_version('ffmpeg version 9.1 Copyright (c) 2000-2026'), (9, 1, 0))
        # A leading "n" (git release tag style) is accepted.
        self.assertEqual(ffmpeg_choice.parse_version('ffmpeg version n9.0.2 Copyright'), (9, 0, 2))
        # A suffix such as "-tessus" (a build vendor) is ignored.
        self.assertEqual(ffmpeg_choice.parse_version('ffmpeg version 9.1.1-tessus https://x'), (9, 1, 1))
        # Development builds have no version number: None.
        self.assertIsNone(ffmpeg_choice.parse_version('ffmpeg version N-123456-gabcdef Copyright'))
        # Empty text: None.
        self.assertIsNone(ffmpeg_choice.parse_version(''))

    # Scenario: seven fake banners, from 8.1 up to 10.0 and a development build. Failure means the notice appears for a
    # tested version (9.0.2 to 9.1.x) or is missing for an untested one.
    def test_the_notice_is_only_for_a_version_newer_than_the_newest_tested(self):
        # Temporary folder for the fakes, deleted afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Pairs of (banner, whether a notice is expected).
            for banner, notice in (('ffmpeg version 9.0.2 Copyright', False), ('ffmpeg version 9.1 Copyright', False),
                                   ('ffmpeg version 9.1.3 Copyright', False), ('ffmpeg version 9.2 Copyright', True),
                                   ('ffmpeg version 10.0 Copyright', True), ('ffmpeg version 8.1 Copyright', True),
                                   ('ffmpeg version N-5-gabc Copyright', True)):
                # Write a fake with this banner.
                path = fake_ffmpeg(folder, banner)
                # Forget cached versions so each fake is read afresh.
                ffmpeg_choice._versions.clear()
                # Ask for the description lines (version notice, if any).
                lines = ffmpeg_choice.describe(path)
                # Name the banner in a failure.
                with self.subTest(banner=banner):
                    # A notice means more than one line, or one line saying the version "could not be recognised".
                    self.assertEqual(len(lines) > 1 or 'could not be recognised' in lines[0], notice, lines)
                    # Only notices are checked for the reassurance sentence.
                    if notice:
                        # The notice reassures that each job is still verified.
                        self.assertIn('every job is still checked', ' '.join(lines).lower())

    # Scenario: a fake FFmpeg 99.0 and the worker's report. Failure means the notice cannot reach the Run Log, or raises.
    def test_the_notice_never_blocks(self):
        # Fake FFmpeg 99.0, and record the worker's progress lines with a mock.
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, 'progress') as said, \
                patch.object(worker, 'tool', lambda name: fake_ffmpeg(folder, 'ffmpeg version 99.0 Copyright')):
            # Forget cached versions so the fake is read.
            ffmpeg_choice._versions.clear()
            # Report the FFmpeg choice to the Run Log.
            worker.report_ffmpeg_choice()
        # The mock recorded every progress line; the text "has not been tested" must be among them.
        self.assertIn('has not been tested', ' '.join(call.args[0] for call in said.call_args_list))

    # Scenario: reading the banner raises UnicodeDecodeError (a banner that is not valid UTF-8). Failure means a strange
    # build of FFmpeg stops every job instead of just being unrecognised.
    def test_an_unreadable_version_banner_never_stops_a_job(self):
        # Build the exception by hand: codec, bytes, start, end, reason.
        broken = UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid start byte')
        # Make running the version command raise the decode error.
        with patch.object(ffmpeg_choice.subprocess, 'run', side_effect=broken):
            # Forget cached versions.
            ffmpeg_choice._versions.clear()
            # The version simply comes back as None.
            self.assertIsNone(ffmpeg_choice.installed_version('/no/ffmpeg'))
        # Make the description raise it too, and give a fake tool path.
        with patch.object(ffmpeg_choice, 'describe', side_effect=broken), patch.object(worker, 'tool', lambda name: '/x'):
            worker.report_ffmpeg_choice()  # must return quietly, not raise
        # Leave no cached values for other tests.
        ffmpeg_choice._versions.clear()


# Protects the FFmpeg override folder (an environment variable naming a folder that holds ffmpeg and ffprobe): the worker
# and the media analysis must use it first, and a missing or empty folder must fall back to the installed copy. A failure
# means a person's chosen FFmpeg is ignored, or a wrong setting leaves the app with no FFmpeg at all.
class OverrideTests(unittest.TestCase):
    # Scenario: a folder with fakes, named by the override variable. Failure means one of the three lookups ignores it.
    def test_the_override_folder_is_used_first_by_the_worker_and_the_analysis(self):
        # Temporary folder for the fakes.
        with tempfile.TemporaryDirectory() as folder:
            # Write a fake ffmpeg and ffprobe there.
            fake_ffmpeg(folder, 'ffmpeg version 9.0.2 Copyright')
            # patch.dict restores the environment at the end of the block.
            with patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: folder}):
                # The worker's lookup finds the override folder's ffmpeg first.
                self.assertEqual(worker.tool('ffmpeg'), str(Path(folder, 'ffmpeg')))
                # The same for ffprobe.
                self.assertEqual(worker.tool('ffprobe'), str(Path(folder, 'ffprobe')))
                # And the media analysis module does too.
                self.assertEqual(media_analysis.find('ffmpeg'), str(Path(folder, 'ffmpeg')))

    # Scenario: a folder that does not exist, and an existing folder with no ffmpeg in it. Failure means a bad setting
    # breaks tool lookup instead of falling back.
    def test_a_missing_or_wrong_override_falls_back_to_the_installed_copy(self):
        # A folder that does not exist...
        with patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: '/no/such/folder'}):
            # ...is ignored: no override directory.
            self.assertIsNone(ffmpeg_choice.override_directory())
        # A folder that exists but holds no ffmpeg...
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: folder}):
            # A folder with no ffmpeg in it: the normal search decides, as before.
            self.assertNotEqual(worker.find_tool('ffmpeg', (folder,)), str(Path(folder, 'ffmpeg')))


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the tests of this file.
    unittest.main()
