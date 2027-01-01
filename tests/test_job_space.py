"""The room jobs other than joins say they need: one figure, never below what they really use (D-639)."""

import contextlib
import io
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import chapter_save
import free_space
import join_space
import library_metadata
import media_fixtures as media
import remux_helper as worker

READY = bool(shutil.which(media.FFMPEG))


class RemuxRoomTests(unittest.TestCase):

    def figure(self, name, env=()):
        with tempfile.NamedTemporaryFile() as source, patch.dict('os.environ', dict(env)):
            source.truncate(20 * 10 ** 9)
            return worker.remux_room(source.name, name)

    def test_mp4_and_mov_take_twice_and_mkv_once(self):
        self.assertEqual(self.figure('out.mkv'), 20 * 10 ** 9)
        self.assertEqual(self.figure('out.mp4'), 40 * 10 ** 9)
        self.assertEqual(self.figure('out.mov'), 40 * 10 ** 9)
        self.assertEqual(self.figure('out.mp4', {'MEEDYA_WEB_OPTIMISED': '0'}.items()), 20 * 10 ** 9)

    @unittest.skipUnless(READY, 'needs FFmpeg')
    def test_an_mp4_remux_asks_macos_for_what_it_really_uses(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            source, out = folder / 'in.mkv', folder / 'out' / 'out.mp4'
            out.parent.mkdir()
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=10',
                      '-vf', 'noise=alls=40:allf=t,format=yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', source)
            asked, peak, done = [], [0], threading.Event()

            def sample():
                with contextlib.suppress(OSError):
                    peak[0] = max(peak[0], sum(p.stat().st_size for p in out.parent.rglob('*') if p.is_file()))

            def poll():
                while not done.wait(0.002):
                    sample()

            real = worker.run

            def run(*arguments):
                try:
                    return real(*arguments)
                finally:
                    sample()

            thread = threading.Thread(target=poll)
            thread.start()
            printed = io.StringIO()
            try:
                with patch.object(free_space, 'prepare', lambda where, needed, least=None: asked.append(needed)), \
                        patch.object(worker, 'run', run), contextlib.redirect_stdout(printed):
                    worker.remux(source, out, print)
            finally:
                done.set()
                thread.join()
            self.assertEqual(asked, [2 * source.stat().st_size])
            # Twice the finished file is really there at once, and the figure covers it.
            self.assertGreater(peak[0], 1.7 * out.stat().st_size)
            self.assertLessEqual(peak[0], asked[0] * 1.05)


class PrepareTests(unittest.TestCase):

    def prepared(self, needed, free, usable, least=None):
        asked = []
        found = free_space.Room(free, usable - free, usable, 10 * usable)
        with patch.object(free_space, 'room', lambda folder: found), \
                patch.object(free_space.make_room, 'wanted', lambda: True), \
                patch.object(free_space.make_room, 'once', lambda folder, needed, *rest: asked.append(needed)), \
                patch.object(free_space.job_control, 'arm_space_guard', lambda *a: None):
            free_space.prepare(Path('.'), needed, least)
        return asked

    def test_a_figure_bigger_than_the_drive_can_give_still_clears_what_it_can(self):
        self.assertEqual(self.prepared(100, free=10, usable=60, least=50), [60])
        # Nothing is cleared when clearing could not make even the least fit.
        self.assertEqual(self.prepared(100, free=10, usable=40, least=50), [])
        self.assertEqual(self.prepared(100, free=10, usable=60), [])
        self.assertEqual(self.prepared(50, free=10, usable=60), [50])
        self.assertEqual(self.prepared(5, free=10, usable=60), [])


class SaveRoomTests(unittest.TestCase):
    """A package copy on a drive that cannot clone is checked before anything is written."""

    def check(self, free, clones):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            source, target = folder / 'in.mkv', folder / 'copy.mkv'
            source.write_bytes(b'x' * 1000)

            def clone(one, other):
                if clones:
                    shutil.copyfile(one, other)
                return clones

            usage = shutil.disk_usage(folder)._replace(free=free)
            with patch.object(chapter_save, 'clone', clone), \
                    patch.object(shutil, 'disk_usage', lambda *a: usage), \
                    patch.object(free_space, 'check', lambda where, needed, *a, **k:
                                 (free >= needed, free_space.Room(free, 0, free, free))):
                try:
                    library_metadata.room_for_the_copy(source, target, source.stat().st_size)
                finally:
                    self.assertFalse(target.exists())

    def test_no_room_for_a_real_copy_is_refused_first(self):
        with self.assertRaisesRegex(ValueError, 'not enough room to save'):
            self.check(free=1000, clones=False)

    def test_a_drive_that_clones_needs_no_room(self):
        self.check(free=1000, clones=True)

    def test_room_for_a_real_copy_goes_ahead(self):
        self.check(free=10 ** 10, clones=False)


class RoundedBeforeStartTests(unittest.TestCase):

    def test_only_a_check_made_before_a_job_starts_is_rounded(self):
        asked = []
        with patch.object(free_space, 'check', lambda where, needed: asked.append(needed) or (True, None)):
            worker.require_room(Path('.'), 12 * 10 ** 9, 'copying the disc pieces', before_start=True)
            worker.require_room(Path('.'), 12 * 10 ** 9, 'appending the sections')
        self.assertEqual(asked, [join_space.rounded_need(int(12 * 10 ** 9 * 1.01) + 16 * 10 ** 6),
                                 int(12 * 10 ** 9 * 1.01) + 16 * 10 ** 6])
        self.assertEqual(asked[0], 15 * 10 ** 9)


if __name__ == '__main__':
    unittest.main()
