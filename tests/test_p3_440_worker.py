# Tests for small behaviour changes made in the #440 clean-up (package P3): lossless, media_analysis, recording_details, trim_attachments.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects (1) lossless.unwritable_setup, which now tells the two pixel shape problems apart by the TYPE of the
# error and not by words in its message, (2) media_analysis, which now prints a usage line for missing arguments, (3)
# recording_details, which swaps only the file name ffprobe to ffmpeg and removes its temporary `.tail` file when the copy
# step fails, and (4) trim_attachments.digest, which now reads in blocks. No media tools are needed.

"""Behaviour changes of the #440 worker clean-up that are not covered by older tests."""
# hashlib gives the reference digest for the block-reading test.
import hashlib
# os makes a larger file with random bytes.
import os
# Path gives object-style file paths.
from pathlib import Path
# subprocess runs media_analysis.py as a program.
import subprocess
# sys extends the import path.
import sys
# tempfile gives throw-away folders.
import tempfile
# unittest is the standard test framework.
import unittest
# SimpleNamespace is a stand-in for a finished process.
from types import SimpleNamespace
# patch temporarily replaces functions.
from unittest.mock import patch

# Put src/ and tests/ first so the repository's modules and the hand-made MP4 builders import without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The modules under test.
import lossless
import recording_details as details
import trim_attachments
# Builders of hand-made QuickTime files, shared with the older recording details tests (imported, not changed).
import test_recording_details as base


# Class: protects the classification in unwritable_setup. A failure means a message change would silently change which
# problem is reported, or an unrelated error would be swallowed.
class PixelShapeProblems(unittest.TestCase):
    # Helper: runs unwritable_setup with the encoder's format list unknown (so only the shape problems can appear) and
    # `source_aspect` replaced by `behaviour`, which returns a statement or raises.
    def setup_problems(self, behaviour):
        # Stand-ins for the two FFmpeg questions.
        with patch.object(lossless, 'source_aspect', behaviour), patch.object(lossless, 'x265_pixel_formats', lambda ffmpeg: frozenset()):
            # Arguments that the stand-ins ignore.
            return lossless.unwritable_setup('ffmpeg', 'src', 0, 0, 0, 1, 'yuv420p')

    # Scenario: several statements, reported by the error TYPE even though its words are different.
    def test_several_statements_by_type(self):
        def several(*args):
            raise lossless.SeveralPixelShapes('worded quite differently')
        self.assertEqual(self.setup_problems(several), {'more than one pixel shape statement'})

    # Scenario: a statement the encoder cannot write (index 17 is not a table entry), found through the real x265_aspect.
    def test_unwritable_statement(self):
        self.assertEqual(self.setup_problems(lambda *args: (17, 0, 0)), {'a pixel shape statement the encoder cannot write'})

    # Scenario: an ordinary ValueError that only happens to contain the old key words is not classified; it is passed on.
    def test_other_error_passes_on(self):
        def other(*args):
            raise ValueError('more than one thing, and cannot be written')
        with self.assertRaises(ValueError):
            self.setup_problems(other)

    # Scenario: both new error types are still ValueErrors for older callers.
    def test_types_are_value_errors(self):
        self.assertTrue(issubclass(lossless.SeveralPixelShapes, ValueError))
        self.assertTrue(issubclass(lossless.UnwritablePixelShape, ValueError))


# Class: protects the argument check of media_analysis when run as a program.
class AnalysisUsage(unittest.TestCase):
    # Scenario: no arguments and one argument both give a usage line and status 2, not a traceback.
    def test_missing_arguments(self):
        # Path of the script under test.
        script = Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'media_analysis.py'
        # Both too-short argument lists.
        for arguments in ([], ['only-one']):
            # The script's own folder is put on the import path by Python, so its sibling modules are found.
            result = subprocess.run([sys.executable, str(script), *arguments], capture_output=True, text=True, timeout=60, cwd=tempfile.gettempdir())
            # Status 2 means wrong arguments (3 is the report-incomplete status).
            self.assertEqual(result.returncode, 2, result.stderr)
            # A usage line, and no Python traceback.
            self.assertIn('Usage:', result.stderr)
            self.assertNotIn('Traceback', result.stderr)


# Class: protects the two recording_details changes.
class RecordingDetailsChanges(unittest.TestCase):
    # Scenario: ffprobe sits in a folder whose own name contains 'ffprobe'. Only the file name must change to ffmpeg.
    def test_trial_uses_ffmpeg_beside_ffprobe(self):
        # Remember the finder so it can be put back.
        saved = details._find_probe[0]
        # Commands that the stand-in run saw.
        seen = []

        # Stand-in for subprocess.run: records the command and reports failure, so no tag comparison follows.
        def fake_run(command, **options):
            seen.append(list(command))
            return SimpleNamespace(returncode=1)

        try:
            # A finder whose folder name contains 'ffprobe'.
            details.find_ffprobe_with(lambda: '/opt/ffprobe-tools/bin/ffprobe')
            with patch.object(details.subprocess, 'run', fake_run), patch.object(details, 'with_program_tags', lambda command, source, extension: command):
                # The trial copy returns no losses when the run fails.
                self.assertEqual(details._trial_losses(Path('/nonexistent/source.mp4'), '.mp4'), [])
        finally:
            # Put the finder back.
            details._find_probe[0] = saved
        # The first word of the command is ffmpeg in the same folder.
        self.assertEqual(seen[0][0], '/opt/ffprobe-tools/bin/ffmpeg')

    # Scenario: copying the data behind the movie index fails (disk full). The hidden .tail file must not be left behind and
    # the output must be untouched.
    def test_failed_copy_leaves_no_tail_file(self):
        # A scratch folder for the two files.
        with tempfile.TemporaryDirectory() as folder:
            # Source has a model; output has none and the index comes first, so media data follows the index.
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            source.write_bytes(base.movie(1000, 0, base.keyed(b'com.apple.quicktime.model', b'Phone')))
            output.write_bytes(base.movie(5000, 0, index_first=True))
            # What the output held before.
            before = output.read_bytes()
            # The real Path.open, kept for the stand-in.
            real_open = Path.open

            # A file wrapper whose writes fail like a full disk.
            class Full:
                def __init__(self, inner):
                    self.inner = inner
                def __enter__(self):
                    return self
                def __exit__(self, *error):
                    self.inner.close()
                def write(self, data):
                    raise OSError('No space left on device')

            # Stand-in for Path.open: the .tail file is opened for real but its writes fail.
            def fake_open(path, mode='r', *args, **options):
                handle = real_open(path, mode, *args, **options)
                return Full(handle) if path.name.endswith('.tail') and 'w' in mode else handle

            with patch.object(Path, 'open', fake_open):
                # The error reaches the caller.
                with self.assertRaises(OSError):
                    details.restore(source, output)
            # No hidden .tail file remains, and the output was not changed.
            self.assertEqual([item.name for item in Path(folder).iterdir() if item.name.endswith('.tail')], [])
            self.assertEqual(output.read_bytes(), before)


# Class: protects trim_attachments.digest.
class DigestInBlocks(unittest.TestCase):
    # Scenario: an empty file, a small one and one larger than the 1 MiB block give the same digest as hashing it whole.
    def test_same_as_whole_file_hash(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Sizes: empty, tiny, exactly one block, and just over two blocks.
            for size in (0, 5, 1 << 20, (2 << 20) + 17):
                # A file of random bytes.
                path = Path(folder, f'f{size}')
                path.write_bytes(os.urandom(size))
                # The reference digest of the whole content.
                self.assertEqual(trim_attachments.digest(path), hashlib.sha256(path.read_bytes()).hexdigest(), size)
                # A text path works too.
                self.assertEqual(trim_attachments.digest(str(path)), hashlib.sha256(path.read_bytes()).hexdigest())


# Run the tests when this file is started directly.
if __name__ == '__main__':
    unittest.main()
