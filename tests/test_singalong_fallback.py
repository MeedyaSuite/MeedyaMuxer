# Job-level checks that a failure in the sing-along or ordinary picture-subtitle steps never crashes the job (D-452, #598).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

A movie with one sing-along picture track and one ordinary picture track is made here from synthetic tracks (no real disc data) and
run through the real worker job into an MP4. The ordinary reading step (the compiler lookup it needs) is made to fail AFTER the
sing-along step has finished. Before the fix the job stopped with a KeyError; now it carries on, says the ordinary reading could not
finish, keeps the picture originals and still makes the sing-along text. A second test makes the sing-along step itself fail with an
odd error and checks the job still completes with the track treated as ordinary. Needs a Mac with clang, swiftc and ffmpeg."""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import singalong_fixtures as fx

FFMPEG = shutil.which('ffmpeg')
READY = sys.platform == 'darwin' and Path('/usr/bin/xcrun').exists() and FFMPEG and shutil.which('clang')


# Make a small MKV with a video, a sound track, one sing-along picture track and one ordinary picture track. Output: its path.
def make_source(folder):
    """Build the test movie in folder."""
    sing, _ = fx.sing_along_track([{'start': 1.0, 'widths': [120, 200, 90, 160], 'step': 0.4}, {'start': 5.0, 'widths': [150, 110, 180, 100], 'step': 0.5},
                                     {'start': 9.0, 'widths': [100, 140, 80, 120], 'step': 0.4}], offset=0.0)
    (folder / 'sing.sup').write_bytes(sing)
    (folder / 'ord.sup').write_bytes(fx.ordinary_three_colour_track(4, offset=0.0))
    out = folder / 'src.mkv'
    subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=320x180:d=12:r=10', '-f', 'lavfi', '-t', '12', '-i', 'anullsrc=r=8000:cl=mono',
                    '-i', str(folder / 'sing.sup'), '-i', str(folder / 'ord.sup'), '-map', '0:v', '-map', '1:a', '-map', '2', '-map', '3', '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-c:s', 'copy', str(out)], check=True, capture_output=True, timeout=120)
    return out


# Run one job through the worker with the sing-along step on. Output: (exit status, the printed text, the destination path).
def run_job(worker, source, destination, patches, **changes):
    """Run run_native_job with the given patches and return (status, text)."""
    job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': False, 'titles': '', 'package': False,
           'overwrite': False, 'lookup': False, 'trickplay': False, 'catalog_artwork': False, 'cea_formats': [], 'hdr_streams': []}
    job.update(changes)
    printed, status = io.StringIO(), 0
    with patch.dict(os.environ, {'MEEDYA_SINGALONG_TEXT': '1'}), patch('sys.stdout', printed), patch('sys.stderr', printed), \
            patch.object(worker, 'check_dependencies', return_value=True):
        stack = [patch.object(*p) if len(p) == 2 else patch.object(p[0], p[1], **p[2]) for p in patches]
        for item in stack:
            item.start()
        try:
            worker.run_native_job(job, batch=True)
        except SystemExit as error:
            status = error.code or 0
        finally:
            for item in reversed(stack):
                item.stop()
    return status, printed.getvalue()


@unittest.skipUnless(READY, 'needs a Mac with clang, swiftc and ffmpeg')
class FallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import remux_helper
        cls.worker = remux_helper
        cls.folder = tempfile.TemporaryDirectory()
        cls.source = make_source(Path(cls.folder.name))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    # The ordinary reading fails after the sing-along step has run: the job still completes and both picture originals are kept.
    def test_ordinary_reading_failing_does_not_crash_the_job(self):
        real_tool = self.worker.tool

        def failing_tool(name, *args, **kwargs):
            if name == 'pkg-config':
                raise RuntimeError('pkg-config was not found.')
            return real_tool(name, *args, **kwargs)
        out = Path(self.folder.name) / 'a.mp4'
        status, text = run_job(self.worker, self.source, out, [(self.worker, 'tool', {'side_effect': failing_tool})])
        self.assertEqual(status, 0, text[-1500:])
        self.assertTrue(out.exists())
        self.assertIn('Bitmap OCR could not finish', text)
        self.assertNotIn('KeyError', text)
        # The picture originals sit beside the video as '<name>.<language>.sup' (D-554); the working files (the sing-along result record,
        # drafts, review files) and the subtitle folder are not published.
        self.assertTrue(list(out.parent.glob('a.*.sup')), 'the picture originals must be kept')
        self.assertFalse(Path(str(out) + '.subtitles').exists())
        # The sing-along text made before the failure is saved (#768); only its own JSON file, never a working file.
        self.assertEqual([p.name for p in out.parent.glob('a.*.json')], ['a.und.singalong.json'], 'working files are not published')
        self.assertTrue(list(out.parent.glob('a.*.singalong.ass')))
        self.assertTrue(list(out.parent.glob('a.*.singalong-notes.md')))

    # The sing-along step itself failing with an odd error is treated as "ordinary track": the job still completes.
    def test_sing_along_step_failing_with_any_error_is_handled(self):
        import singalong_step
        out = Path(self.folder.name) / 'b.mp4'
        status, text = run_job(self.worker, self.source, out, [(singalong_step, 'analyse', {'side_effect': ZeroDivisionError('division by zero')})])
        self.assertEqual(status, 0, text[-1500:])
        self.assertTrue(out.exists())
        self.assertIn('could not run', text)
        # A failed reading leaves no sing-along files beside the film.
        self.assertFalse(list(out.parent.glob('b.*singalong*')))


if __name__ == '__main__':
    unittest.main()
