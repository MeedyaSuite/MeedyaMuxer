# Two helpers reading one disc image at the same time (stage 6 review, issue #635): the last one out detaches, a mount made by the
# person is never detached, and an image attached without a volume is never taken for ours.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_shared_image

Real scratch images (a tiny folder wrapped by hdiutil) and real hdiutil attaches; the lock folder is a scratch folder. Every image a test
attaches is detached by that test; a test never touches an image it did not make."""
import contextlib
import os
import plistlib
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import disc_bluray
import job_control
from test_disc_borrowed_image import HAVE_HDIUTIL, attached, make_image, person_attach


# How long a test waits for the other thread before giving up.
WAIT = 60


@unittest.skipUnless(HAVE_HDIUTIL, 'hdiutil is needed')
class SharedImageTests(unittest.TestCase):
    """Overlapping users of one image."""

    def setUp(self):
        """A scratch image and a scratch lock folder."""
        self.base = tempfile.mkdtemp(prefix='discshared-')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.iso = make_image(self.base, 'shared')
        self.real = os.path.realpath(self.iso)
        locks = os.path.join(self.base, 'locks')
        patch = mock.patch.object(disc_bluray, '_lock_dir', lambda: locks, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        # Safety net: whatever happens, our own image is not left attached.
        self.addCleanup(self._detach_ours)

    def _detach_ours(self):
        """Detach this test's own image if a failing test left it attached."""
        import plistlib
        import subprocess
        raw = subprocess.run(['/usr/bin/hdiutil', 'info', '-plist'], stdout=subprocess.PIPE).stdout
        for image in plistlib.loads(raw).get('images', []):
            if os.path.realpath(image.get('image-path', '')) == self.real:
                for entity in image.get('system-entities', []):
                    if 'dev-entry' in entity:
                        subprocess.run(['/usr/bin/hdiutil', 'detach', '-force', entity['dev-entry']], capture_output=True)
                        break

    def _two_users(self, first_out_first, first_raises=None):
        """A attaches, B borrows; one leaves first. Returns (still attached after the first left, B could still read, attached at end)."""
        a_in, b_in, a_may_leave, b_may_leave = (threading.Event() for _ in range(4))
        a_done, b_done = threading.Event(), threading.Event()
        seen = {}
        errors = []

        def user_a():
            try:
                with disc_bluray.mounted_image(self.iso) as mount:
                    seen['a_mount'] = mount
                    a_in.set()
                    a_may_leave.wait(WAIT)
                    if first_raises and first_out_first:
                        raise first_raises()
            except BaseException as problem:
                if not (first_raises and isinstance(problem, first_raises)):
                    errors.append(problem)
            finally:
                a_done.set()

        def user_b():
            try:
                a_in.wait(WAIT)
                with disc_bluray.mounted_image(self.iso) as mount:
                    seen['b_mount'] = mount
                    b_in.set()
                    b_may_leave.wait(WAIT)
                    seen['b_read'] = os.path.isfile(os.path.join(mount, 'file.txt'))
            except BaseException as problem:
                errors.append(problem)
            finally:
                b_done.set()
        threads = [threading.Thread(target=user_a), threading.Thread(target=user_b)]
        for each in threads:
            each.start()
        self.assertTrue(b_in.wait(WAIT), errors)
        first, second = (a_may_leave, b_may_leave) if first_out_first else (b_may_leave, a_may_leave)
        first_done = a_done if first_out_first else b_done
        first.set()
        self.assertTrue(first_done.wait(WAIT))
        after_first = self.real in attached()
        second.set()
        for each in threads:
            each.join(WAIT)
        self.assertEqual(errors, [])
        return after_first, seen.get('b_read'), self.real in attached()

    def test_attacher_leaves_first_the_borrower_still_reads_and_the_last_one_detaches(self):
        # Scenario: A attached, B borrowed, A finishes first: the image stays and B reads; B finishes: it is gone.
        after_first, b_read, at_end = self._two_users(first_out_first=True)
        self.assertTrue(after_first, 'the image was detached while the other helper still read it')
        self.assertTrue(b_read)
        self.assertFalse(at_end, 'the image was left attached')

    def test_borrower_leaves_first_and_the_attacher_detaches(self):
        # Scenario: the other order.
        after_first, _b_read, at_end = self._two_users(first_out_first=False)
        self.assertTrue(after_first)
        self.assertFalse(at_end)

    def test_a_stop_of_the_attacher_leaves_the_mount_for_the_borrower(self):
        # Scenario: A is stopped while B reads; B still reads and the last user detaches.
        after_first, b_read, at_end = self._two_users(first_out_first=True, first_raises=job_control.Cancelled)
        self.assertTrue(after_first)
        self.assertTrue(b_read)
        self.assertFalse(at_end)

    def test_a_mount_made_by_the_person_is_never_detached_by_anyone(self):
        # Scenario: the person has it open; two helpers come and go; theirs is still attached.
        person_attach(self, self.iso)
        with disc_bluray.mounted_image(self.iso):
            with disc_bluray.mounted_image(self.iso):
                pass
        self.assertIn(self.real, attached())

    def test_an_image_attached_without_a_volume_is_not_taken_for_ours(self):
        # Scenario: the person attached it with no volume; hdiutil gives back the same device; we must not detach it.
        person_attach(self, self.iso, nomount=True)
        try:
            with disc_bluray.mounted_image(self.iso):
                pass
        except disc_bluray.DiscFormatError:
            pass
        self.assertIn(self.real, attached())

    def test_an_attach_that_returns_the_persons_device_is_never_detached(self):
        # Scenario: hdiutil answers our attach with a device the person already has (what it does for an image attached without a
        # volume, on the systems where it re-mounts the same device). The device is in the "before" picture, so it is borrowed.
        import plistlib
        device = person_attach(self, self.iso)
        mount = next(m for path, _d, m in disc_bluray._attached_images() if path == self.real)
        answer = plistlib.dumps({'system-entities': [{'dev-entry': device, 'mount-point': mount}]})
        genuine = disc_bluray._hdiutil

        def same_device(arguments, timeout=120):
            return (0, answer, '') if arguments[0] == 'attach' else genuine(arguments, timeout)
        with mock.patch.object(disc_bluray, '_borrowed_mount', lambda path: None), \
                mock.patch.object(disc_bluray, '_hdiutil', same_device):
            with disc_bluray.mounted_image(self.iso):
                pass
        self.assertIn(self.real, attached())

    def test_a_leftover_marker_naming_another_device_is_not_obeyed(self):
        # Scenario: a marker from a crashed helper names a device that is not this image's; the person's mount stays.
        person_attach(self, self.iso)
        use = disc_bluray._ImageUse(self.iso)
        use.mark_orphan('/dev/disk99')
        use.close()
        with disc_bluray.mounted_image(self.iso):
            pass
        self.assertIn(self.real, attached())

    def test_the_normal_single_user_still_detaches(self):
        # Scenario: one user alone attaches and detaches (and no marker is left behind).
        with disc_bluray.mounted_image(self.iso):
            self.assertIn(self.real, attached())
        self.assertNotIn(self.real, attached())
        use = disc_bluray._ImageUse(self.iso)
        self.assertIsNone(use.orphan_device())
        use.close()


class LastUserRaceTests(unittest.TestCase):
    """Two users finishing at the same moment: somebody must always be the last."""

    def test_two_simultaneous_finishers_never_both_fail(self):
        # Scenario: both hold the shared lock and call last_user together, 200 times; somebody is the last user each time.
        base = tempfile.mkdtemp(prefix='disclast-')
        self.addCleanup(shutil.rmtree, base, True)
        locks = os.path.join(base, 'locks')
        with mock.patch.object(disc_bluray, '_lock_dir', lambda: locks, create=True):
            for round_number in range(200):
                first, second = disc_bluray._ImageUse('/x/y.iso'), disc_bluray._ImageUse('/x/y.iso')
                gate = threading.Barrier(2)
                answers = {}

                def finish(name, use):
                    gate.wait(WAIT)
                    answers[name] = use.last_user()
                    use.close()
                threads = [threading.Thread(target=finish, args=('a', first)), threading.Thread(target=finish, args=('b', second))]
                for each in threads:
                    each.start()
                for each in threads:
                    each.join(WAIT)
                # At least one is the last user (both may be, when one has fully finished before the other asks: the second then finds nothing to do).
                self.assertIn(True, answers.values(), 'round %d: %r' % (round_number, answers))


@unittest.skipUnless(HAVE_HDIUTIL, 'hdiutil is needed')
class FailedAttachTests(unittest.TestCase):
    """A failed or cut-short attach never detaches a mount another helper is reading."""

    def setUp(self):
        """A scratch image, a scratch lock folder, and a second helper (B) that holds a real mount and reads it."""
        self.base = tempfile.mkdtemp(prefix='discfail-')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.iso = make_image(self.base, 'failing')
        self.real = os.path.realpath(self.iso)
        locks = os.path.join(self.base, 'locks')
        patch = mock.patch.object(disc_bluray, '_lock_dir', lambda: locks, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self._cleanup)
        self.mount = self.stack.enter_context(disc_bluray.mounted_image(self.iso))

    def _cleanup(self):
        """B lets go (the last user detaches) and a failing test's leftover is removed."""
        try:
            self.stack.close()
        finally:
            for path, devices, _mount in disc_bluray._attached_images() or []:
                if path == self.real and devices:
                    subprocess.run(['/usr/bin/hdiutil', 'detach', '-force', devices[0]], capture_output=True)

    def _fail_with(self, attach):
        """A's attempt, which cannot see B's mount in its first look and whose attach goes wrong the way `attach` says."""
        genuine = disc_bluray._hdiutil

        def patched(arguments, timeout=120):
            return attach() if arguments[0] == 'attach' else genuine(arguments, timeout)
        with mock.patch.object(disc_bluray, '_borrowed_mount', lambda path: None), \
                mock.patch.object(disc_bluray, '_all_devices', lambda: set()), \
                mock.patch.object(disc_bluray, '_hdiutil', patched):
            try:
                with disc_bluray.mounted_image(self.iso):
                    self.fail('must not be mounted')
            except (disc_bluray.DiscFormatError, job_control.Cancelled):
                pass
        self.assertIn(self.real, attached(), 'the other helper\'s mount was detached from under it')
        self.assertTrue(os.path.isfile(os.path.join(self.mount, 'file.txt')))

    def test_an_attach_time_out_leaves_the_other_helpers_mount(self):
        self._fail_with(lambda: (None, b'', 'timed out'))

    def test_an_attach_with_no_volume_leaves_the_other_helpers_mount(self):
        device = next(d[0] for p, d, _m in disc_bluray._attached_images() if p == self.real)
        answer = plistlib.dumps({'system-entities': [{'dev-entry': device}]})
        self._fail_with(lambda: (0, answer, ''))

    def test_a_held_back_stop_leaves_the_other_helpers_mount(self):
        def stop():
            raise job_control.Cancelled()
        self._fail_with(stop)

    def test_the_last_user_then_detaches_what_was_left(self):
        # Scenario: after A's failed attempt, B finishing detaches the image.
        self._fail_with(lambda: (None, b'', 'timed out'))
        self.stack.close()
        self.assertNotIn(self.real, attached())


if __name__ == '__main__':
    unittest.main()
