# Tests for build 79 package A: the second-eye review notes (#484 items 1, 3, 4, 6), the replace-in-place identity check (#476 c), the
# one list of sound-only formats (#476 d) and the wording notes already fixed in #475 (e, f).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small stand-in tests: no FFmpeg is run. The sampler, the first-seconds check and the file system are replaced where needed."""
# Standard library: os (links), re (read the Swift source), sys (import path), tempfile (scratch), unittest, pathlib, unittest.mock.
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# The source and tests folders.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import properties_ours as ours  # noqa: E402
import remux_helper as worker  # noqa: E402
import video_preservation as preservation  # noqa: E402


# A probe of an MKV whose header lists two views.
def two_view_movie(path):
    # One HEVC video track listing two views.
    return {'format': {'format_name': 'matroska,webm', 'filename': str(path), 'duration': '60'},
            'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'view_ids_available': '0,1', 'disposition': {}}]}


# The shared 300 s record (#484 item 4).
class RemoteSpentTests(unittest.TestCase):
    # Scenario: a figure noted for an older version of the file is ignored. Failure means stale time shortens a later check.
    def test_a_changed_file_does_not_inherit_old_time(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.mkv'
            path.write_bytes(b'x' * 8)
            preservation._REMOTE_SPENT.clear()
            preservation.note_remote_spent(path, 100.0)
            # The file changes (new size).
            path.write_bytes(b'x' * 99)
            self.assertEqual(preservation.take_remote_spent(path), 0.0)
            # Taking removes the record.
            self.assertNotIn(str(path), preservation._REMOTE_SPENT)

    # Scenario: same file, figures add up, and a negative figure never lowers the total below zero.
    def test_same_file_adds_and_is_never_negative(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.mkv'
            path.write_bytes(b'x' * 8)
            preservation._REMOTE_SPENT.clear()
            preservation.note_remote_spent(path, 10.0)
            preservation.note_remote_spent(path, 5.0)
            preservation.note_remote_spent(path, -50.0)
            self.assertEqual(preservation.take_remote_spent(path), 15.0)
            preservation.note_remote_spent(path, -1.0)
            self.assertEqual(preservation.take_remote_spent(path), 0.0)

    # Scenario: the sampler answers from its saved answers, so the noted time is dropped. Failure means it lingers.
    def test_saved_answer_clears_the_record(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.mkv'
            path.write_bytes(b'x' * 8)
            preservation._SAMPLE_ANSWERS.clear()
            preservation._REMOTE_SPENT.clear()
            info = path.stat()
            preservation._SAMPLE_ANSWERS[(str(path), info.st_mtime_ns, info.st_size, None, preservation.SAMPLE_STRETCHES,
                                          preservation.SAMPLE_SECONDS)] = ('none', 'saved')
            preservation.note_remote_spent(path, 40.0)
            self.assertEqual(preservation.sample_second_views(path, 5000, '/x/ffmpeg'), ('none', 'saved'))
            self.assertNotIn(str(path), preservation._REMOTE_SPENT)
            preservation._SAMPLE_ANSWERS.clear()


# The refusal wording for an MKV the sampler found two-view (#484 item 3).
class RefusalWordingTests(unittest.TestCase):
    # Scenario: first seconds say one eye, the sampler found the second eye. The wording must not say 'one eye's pictures only'.
    def test_found_by_sampler_but_one_view_first_seconds(self):
        movie = two_view_movie('/x/a.mkv')
        with patch.object(worker, 'mkv_second_view', return_value='one-view'), patch.object(
                worker, 'second_view_answer', return_value=('found', 'x')):
            reason = worker.mkv_second_view_reason(movie, '/x/a.mkv', '.mp4')
        # Still refused, wording about the second eye's pictures being there.
        self.assertIn("holds the second eye's pictures", reason)
        self.assertNotIn('one eye\'s pictures only', reason)
        self.assertTrue(reason.endswith('Nothing was saved.'))

    # Scenario: one view in both keeps the old wording.
    def test_one_view_in_both_keeps_old_wording(self):
        movie = two_view_movie('/x/a.mkv')
        with patch.object(worker, 'mkv_second_view', return_value='one-view'), patch.object(
                worker, 'second_view_answer', return_value=('none', 'x')):
            reason = worker.mkv_second_view_reason(movie, '/x/a.mkv', '.mp4')
        self.assertIn("one eye's pictures only", reason)


# Properties and the Queue agree when the sampler cannot say (#484 item 6) and the first seconds are read first (item 1).
class PropertiesAgreementTests(unittest.TestCase):
    # A worker stand-in: the first-seconds answer is fixed, and calls are recorded in order.
    class Worker:
        # Keep the answer and the order of calls.
        def __init__(self, first, order):
            self.first, self.order = first, order

        # The first-seconds check.
        def mkv_second_view(self, path, index):
            self.order.append('first')
            return self.first

    # Scenario: sampler unknown, first seconds one eye. Properties says the same as the Queue's header-only.
    def test_unknown_sampler_with_one_view_first_seconds(self):
        order = []
        movie = two_view_movie('/x/a.mkv')
        with patch.object(ours, 'sampled_second_views', side_effect=lambda *a: order.append('sampler') or ('unknown', 'FFmpeg was not found')):
            rows = ours.second_eye_facts('/x/a.mkv', movie, self.Worker('one-view', order))['streams']['0']
        self.assertIn('one eye only', rows['video.spatial'])
        self.assertIn('first seconds', rows['video.second_views'])
        # The first-seconds read happens before the sampler, so the sampler shares the budget.
        self.assertEqual(order, ['first', 'sampler'])

    # Scenario: sampler unknown and first seconds unknown: nothing is claimed.
    def test_unknown_in_both_claims_nothing_more(self):
        movie = two_view_movie('/x/a.mkv')
        with patch.object(ours, 'sampled_second_views', return_value=('unknown', 'FFmpeg was not found')):
            rows = ours.second_eye_facts('/x/a.mkv', movie, self.Worker('unknown', []))['streams']['0']
        self.assertEqual(rows['video.second_views'], 'Not checked: FFmpeg was not found')

    # Scenario: the remote limit stays the decided 300 s (D-298), equal to the sampler's budget.
    def test_remote_limit_is_the_decided_300(self):
        self.assertEqual((ours.SECOND_EYE_LIMIT_REMOTE, preservation.REMOTE_SAMPLE_BUDGET), (300, 300))


# Replace-in-place compares the directory entries themselves (#476 c).
class SameEntryTests(unittest.TestCase):
    # Scenario: a symbolic link and its target are different entries; a hard link is the same one.
    def test_links(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            target = base / 'target'
            target.write_bytes(b'x')
            soft = base / 'soft'
            os.symlink(target, soft)
            hard = base / 'hard'
            os.link(target, hard)
            self.assertFalse(worker.same_link_target(soft, target))
            self.assertTrue(worker.same_link_target(hard, target))
            with self.assertRaises(OSError):
                worker.same_link_target(base / 'missing', target)


# One list of sound-only formats (#476 d) and the wording notes (#475 e, f).
class SourceTextTests(unittest.TestCase):
    # Scenario: the app's audioOutputs points at StereoChoice's list and no second literal list is left.
    def test_one_list(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        choice = (ROOT / 'src' / 'apple' / 'StereoChoice.swift').read_text()
        self.assertIn('static let audioOutputs = StereoChoice.soundOnlyList', app)
        self.assertIn('static let soundOnlyFormats: Set<String> = Set(soundOnlyList)', choice)
        self.assertEqual(len(re.findall(r'"M4A", "MP3", "OGG", "FLAC"', app + choice)), 1)

    # Scenario: the extension wording uses a plural, so no 'A .avi' and no 'A this kind of file'.
    def test_extension_wording(self):
        movie = {'format': {'format_name': 'avi'}, 'streams': []}
        avi = worker.stereo_choice_reason(movie, '/x/a.avi', '.mkv', 'left_right')
        bare = worker.stereo_choice_reason(movie, '/x/a', '.mkv', 'left_right')
        self.assertTrue(avi.startswith('.avi files are copied'))
        self.assertTrue(bare.startswith('Files of this kind are copied'))


if __name__ == '__main__':
    unittest.main()
