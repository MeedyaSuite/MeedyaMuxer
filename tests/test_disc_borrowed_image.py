# An image the person opened themselves is never detached by us (stage 6 follow-up, issue #635).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_borrowed_image

Real scratch images made here (a tiny folder wrapped by hdiutil); no real disc. Every image attached by a test is detached by that
test, and a test never touches an image it did not attach."""
import json
import os
import plistlib
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import disc_bluray
import job_control

HELPER = str(Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'remux_helper.py')
HAVE_HDIUTIL = os.access('/usr/bin/hdiutil', os.X_OK)


def attached():
    """Real paths of every attached image."""
    raw = subprocess.run(['/usr/bin/hdiutil', 'info', '-plist'], stdout=subprocess.PIPE).stdout
    return [os.path.realpath(i.get('image-path', '')) for i in plistlib.loads(raw).get('images', [])]


def make_image(base, name):
    """A tiny image holding one file."""
    folder = os.path.join(base, name + '-src')
    os.makedirs(folder)
    Path(folder, 'file.txt').write_text('hello', encoding='utf-8')
    iso = os.path.join(base, name + '.iso')
    done = subprocess.run(['/usr/bin/hdiutil', 'makehybrid', '-udf', '-o', iso, folder], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode != 0:
        raise unittest.SkipTest('could not make an image here')
    return iso


def person_attach(test, iso, nomount=False):
    """Attach the way the person would (Finder); returns the whole-disk device. The test detaches it afterwards."""
    done = subprocess.run(['/usr/bin/hdiutil', 'attach', '-plist'] + (['-nomount'] if nomount else []) + [iso],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode != 0:
        test.skipTest('could not attach an image here')
    device = [e['dev-entry'] for e in plistlib.loads(done.stdout)['system-entities'] if 'dev-entry' in e][0]
    test.addCleanup(lambda: subprocess.run(['/usr/bin/hdiutil', 'detach', '-force', device], capture_output=True))
    return device


@unittest.skipUnless(HAVE_HDIUTIL, 'hdiutil is needed')
class BorrowedImageTests(unittest.TestCase):
    """What happens when the person already has the image attached."""

    def setUp(self):
        """Two scratch images."""
        self.base = tempfile.mkdtemp(prefix='discborrow-')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.iso = make_image(self.base, 'mine')
        self.other = make_image(self.base, 'other')

    def test_a_persons_own_mount_is_used_and_still_there_afterwards(self):
        # Scenario (a): they attached it in Finder; our listing works through their mount and their mount survives.
        person_attach(self, self.iso)
        real = os.path.realpath(self.iso)
        with disc_bluray.mounted_image(self.iso) as mount:
            self.assertTrue(os.path.isfile(os.path.join(mount, 'file.txt')))
        self.assertIn(real, attached())
        # The whole command, as the app runs it, on a real disc folder inside the image is not needed: the listing refuses a
        # non-disc with a plain line, and that must not eject their mount either.
        done = subprocess.run(['/usr/bin/python3', '-B', HELPER, '--list-disc', json.dumps({'type': 'iso', 'path': self.iso})],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertTrue(any(line.startswith('Disc: ') for line in done.stdout.splitlines()), done.stdout)
        self.assertNotIn('hdiutil', done.stdout)
        self.assertIn(real, attached())

    def test_our_failed_attach_leaves_the_persons_attach_alone(self):
        # Scenario (b): theirs has no volume (cannot be borrowed), our attach fails: nothing of theirs is detached.
        person_attach(self, self.iso, nomount=True)
        real = os.path.realpath(self.iso)
        genuine = disc_bluray._hdiutil

        def refuse_attach(arguments, timeout=120):
            return (1, b'', 'hdiutil: attach failed - Resource busy') if arguments[0] == 'attach' else genuine(arguments, timeout)
        with mock.patch.object(disc_bluray, '_hdiutil', refuse_attach):
            with self.assertRaises(disc_bluray.DiscFormatError) as raised:
                with disc_bluray.mounted_image(self.iso):
                    self.fail('must not be mounted')
        self.assertEqual(str(raised.exception), disc_bluray.OPEN_FAILED_TEXT)
        self.assertIn(real, attached())

    def test_a_real_attach_that_is_refused_as_busy_does_not_eject_theirs(self):
        # Scenario (b), unpatched: hdiutil itself refuses a second attach of an image they hold without a volume.
        person_attach(self, self.iso, nomount=True)
        real = os.path.realpath(self.iso)
        try:
            with disc_bluray.mounted_image(self.iso):
                pass
        except disc_bluray.DiscFormatError as problem:
            self.assertNotIn('hdiutil', str(problem))
        self.assertIn(real, attached())

    def test_the_normal_path_detaches_ours(self):
        # Scenario (c): nobody else has it; ours is attached inside the block and gone after it.
        real = os.path.realpath(self.iso)
        with disc_bluray.mounted_image(self.iso) as mount:
            self.assertIn(real, attached())
            self.assertTrue(os.path.isfile(os.path.join(mount, 'file.txt')))
        self.assertNotIn(real, attached())

    def test_stop_paths_release_ours_only(self):
        # Scenario (d): another image the person holds is untouched while ours is released after a stop in the block and
        # after a stop that lands right after the attach.
        person_attach(self, self.other)
        theirs = os.path.realpath(self.other)
        ours = os.path.realpath(self.iso)
        with self.assertRaises(job_control.Cancelled):
            with disc_bluray.mounted_image(self.iso):
                raise job_control.Cancelled()
        self.assertNotIn(ours, attached())
        genuine = disc_bluray._hdiutil

        def attach_then_stop(arguments, timeout=120):
            answer = genuine(arguments, timeout)
            if arguments[0] == 'attach':
                raise job_control.Cancelled()
            return answer
        with mock.patch.object(disc_bluray, '_hdiutil', attach_then_stop):
            with self.assertRaises(job_control.Cancelled):
                with disc_bluray.mounted_image(self.iso):
                    self.fail('must not be reached')
        self.assertNotIn(ours, attached())
        self.assertIn(theirs, attached())

    def test_a_stopped_listing_while_they_hold_another_copy_leaves_theirs(self):
        # Scenario (d), whole command: they hold the image with a volume; we borrow it, are stopped, and theirs is still there.
        person_attach(self, self.iso)
        real = os.path.realpath(self.iso)
        process = subprocess.Popen(['/usr/bin/python3', '-B', HELPER, '--list-disc', json.dumps({'type': 'iso', 'path': self.iso})],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(0.05)
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
        process.communicate(timeout=60)
        self.assertIn(real, attached())


class BorrowedMountHeldBackStopTests(unittest.TestCase):
    """A held-back stop arriving as the protected attach block ends must not detach a mount this job did not make (mocked, no real image)."""

    def test_same_device_attach_with_held_back_stop_detaches_nothing(self):
        import contextlib
        detached = []
        plist = plistlib.dumps({'system-entities': [{'dev-entry': '/dev/disk9', 'mount-point': '/Volumes/Theirs'}]})

        @contextlib.contextmanager
        def held():
            yield
            raise job_control.Cancelled()  # the stop that was held back arrives as the block ends

        def fake_hdiutil(args, *rest):
            return (0, plist, '') if args[0] == 'attach' else (0, b'', '')

        with tempfile.TemporaryDirectory() as folder:
            iso = os.path.join(folder, 'x.iso')
            Path(iso).write_bytes(b'x')
            with mock.patch.object(disc_bluray, '_held', held), \
                    mock.patch.object(disc_bluray, '_hdiutil', fake_hdiutil), \
                    mock.patch.object(disc_bluray, '_borrowed_mount', lambda _p: None), \
                    mock.patch.object(disc_bluray, '_all_devices', lambda: {'/dev/disk9'}), \
                    mock.patch.object(disc_bluray, '_devices_of', lambda *_a: []), \
                    mock.patch.object(disc_bluray, '_detach', lambda target: detached.append(target) or True):
                with self.assertRaises(job_control.Cancelled):
                    with disc_bluray.mounted_image(iso):
                        self.fail('the block must not run')
        self.assertEqual(detached, [], 'a mount made by somebody else must never be detached')


if __name__ == '__main__':
    unittest.main()
