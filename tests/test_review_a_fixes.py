# Fixes from the review of the worker (D-141 to D-152): a stop during a metadata save, and the small things around it.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files in scratch folders. The real Trash is never used (it is replaced by a folder). HOME and TMPDIR must be
scratch folders when this runs."""
import io
import os
from pathlib import Path
import shutil
import signal
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_control
import job_progress
import remux_helper as worker
from test_exact_sections import READY, make, sections_joined


class StopDuringReplacement(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.base = Path(held.name).resolve()
        self.trash = self.base / 'trash'
        self.trash.mkdir()
        self.source = self.base / 'folder' / 'movie.mkv'
        self.source.parent.mkdir()
        self.source.write_bytes(b'ORIGINAL' * 1000)
        job_control.enable()
        self.addCleanup(job_control.reset)
        self.addCleanup(lambda: signal.signal(signal.SIGTERM, signal.SIG_DFL))

    def fake_trash(self, stop=False):
        def trash(source, revision):
            destination = self.trash / source.name
            shutil.move(str(source), str(destination))
            if stop:
                os.kill(os.getpid(), signal.SIGTERM)   # the Stop or the logout arrives now
            return destination
        return trash

    def replace(self):
        with job_control.staging('.meedya-metadata-', self.source.parent) as folder:
            staged = Path(folder) / 'edited'
            staged.mkdir()
            (staged / self.source.name).write_bytes(b'EDITED' * 1000)
            worker.trash_original_and_publish(staged / self.source.name, self.source, None)

    def test_a_stop_between_the_trash_and_the_new_file_loses_nothing(self):
        with patch.object(worker, 'trash_original', self.fake_trash(stop=True)), patch('sys.stdout', new_callable=io.StringIO):
            self.replace()
        self.assertEqual(self.source.read_bytes(), b'EDITED' * 1000)
        self.assertEqual((self.trash / 'movie.mkv').read_bytes(), b'ORIGINAL' * 1000)
        self.assertEqual([p.name for p in self.source.parent.iterdir()], ['movie.mkv'])

    def test_a_failure_with_the_original_in_the_trash_keeps_the_checked_copy(self):
        def refuse(staged, destination):
            raise OSError(5, 'no room')
        real = worker.library.publish_file
        calls = []

        def publish(staged, destination):
            calls.append(destination)
            raise OSError(5, 'no room')
        with patch.object(worker, 'trash_original', self.fake_trash()), patch.object(worker.library, 'publish_file', publish), \
                patch('sys.stdout', new_callable=io.StringIO):
            with self.assertRaises(RuntimeError):
                self.replace()
        kept = [p for p in self.source.parent.iterdir() if p.name.startswith('.meedya-metadata-')]
        self.assertEqual(len(kept), 1, 'the folder with the checked copy is kept')
        self.assertEqual((kept[0] / 'edited' / 'movie.mkv').read_bytes(), b'EDITED' * 1000)
        self.assertEqual(job_control.read_marker(str(kept[0]))['holds'], job_control.ORIGINAL)

    def test_an_interrupt_puts_the_original_back_when_nothing_was_published(self):
        calls = []
        real = worker.library.publish_file

        def publish(staged, destination):
            calls.append(destination)
            if len(calls) == 1:
                raise KeyboardInterrupt()
            return real(staged, destination)
        with patch.object(worker, 'trash_original', self.fake_trash()), patch.object(worker.library, 'publish_file', publish):
            with self.assertRaises(KeyboardInterrupt):
                self.replace()
        self.assertEqual(self.source.read_bytes(), b'ORIGINAL' * 1000)

    def test_every_replacement_and_publication_is_protected_in_a_mode_that_can_be_stopped(self):
        text = (Path(worker.__file__)).read_text(encoding='utf-8')
        body = text[text.index('def trash_original_and_publish'):text.index('def _trash_original_and_publish')]
        self.assertIn('job_control.unstoppable()', body)
        self.assertIn('job_control.commit()', body)
        # Comment lines may sit between the guard and the publish call (the comment sweep adds them).
        import re
        join = re.search(r'with job_control\.unstoppable\(\):\n(?:\s*#[^\n]*\n)*\s*library\.publish_file\(output, destination\)', text)
        self.assertTrue(join)
        library = (Path(worker.__file__).parent / 'library_metadata.py').read_text(encoding='utf-8')
        self.assertIn('with job_control.unstoppable():\n            output.mkdir()', library)


class Small(unittest.TestCase):
    def test_nothing_is_swept_by_age_alone(self):
        with tempfile.TemporaryDirectory() as parent:
            parent = Path(parent)
            old = parent / '.meedya-chapters-old'
            old.mkdir()
            (old / 'f').write_text('x')
            then = time.time() - 9 * 86400
            os.utime(old, (then, then))
            self.assertEqual(job_control.sweep_staging('.meedya-chapters-', parent), 0)
            self.assertTrue(old.exists())
            # A folder the app marked as holding only copies, that no process uses, is cleared.
            marked = parent / '.chap-marked'
            marked.mkdir()
            job_control._write_marker(str(marked), {'app': 'MeedyaMuxer', 'name': marked.name, 'kind': '.chap-',
                                                    'pid': 0, 'started': '', 'holds': job_control.COPIES})
            os.utime(marked, (then, then))
            self.assertEqual(job_control.sweep_staging('.chap-', parent), 1)
            self.assertFalse(marked.exists())

    def test_the_size_of_a_working_folder_never_follows_a_link_and_counts_only_its_own(self):
        with tempfile.TemporaryDirectory() as held:
            base = Path(held)
            outside = base / 'outside'
            outside.mkdir()
            (outside / 'big').write_bytes(b'x' * 100000)
            (base / 'link').symlink_to(outside)
            self.assertLess(job_progress.size_of(str(base / 'link')), 1000)
            self.assertGreater(job_progress.size_of(str(outside)), 99999)
            with job_control.staging('.meedya-copy-', base) as mine:
                Path(mine, 'part').write_bytes(b'y' * 5000)
                (Path(mine) / 'inner-link').symlink_to(outside)
                other = base / '.meedya-copy-other'
                other.mkdir()
                (other / 'part').write_bytes(b'z' * 70000)
                job_control._write_marker(str(other), {'app': 'MeedyaMuxer', 'name': other.name, 'kind': '.meedya-copy-',
                                                       'pid': os.getpid() + 1, 'started': '', 'holds': job_control.COPIES})
                measured = job_progress.staged(str(base), '.meedya-copy-')()
                self.assertTrue(5000 <= measured < 20000, measured)

    def test_one_fraction_is_printed_for_a_part_that_reports_the_whole(self):
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            job_progress.report(0.7)
            self.assertEqual(printed.getvalue(), 'MEEDYA_PROGRESS=0.700\n')
        lines = []
        tracker = job_progress.Tracker([('a', 'Copying', 'write', 100)], lines.append, lambda: 0.0)
        tracker.step('a')
        with patch.object(job_progress, 'current', tracker):
            job_progress.report(0.6)
            job_progress.report(0.3)
        fractions = [float(line.split('=')[1]) for line in lines if line.startswith('MEEDYA_PROGRESS=')]
        self.assertEqual(fractions, sorted(fractions))
        self.assertEqual(fractions[-1], 0.6)
        source = Path(worker.__file__).read_text(encoding='utf-8')
        self.assertNotIn("lambda value: print(f'MEEDYA_PROGRESS=", source)


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class ApprovedStart(unittest.TestCase):
    def test_a_start_the_person_approved_at_the_keyframe_is_not_tried_the_other_way_first(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            clips = [make(folder / f'{n}.mp4', n) for n in (0, 1)]
            trims = [{'unit': 'frames'}, {'unit': 'frames', 'start': '33', 'method': 'keyframe', 'approvedKeyframe': '1'}]
            text = sections_joined([(clip, None, None) for clip in clips], folder / 'joined.mkv', {'trims': trims})
            self.assertIn('started at the keyframe', text)
            self.assertIn('as you approved', text)
            for word in ('FAILED', 'WARNING', 'Joining again', 're-compress'):
                self.assertNotIn(word, text)
            self.assertNotIn('the re-compressed pictures match', text)


if __name__ == '__main__':
    unittest.main()
