# Tests for the two build-78 review fixes: the Queue and Properties agree when the sampler finds a second view, and a slow second-eye
# sampling never costs the other 3D rows (build 78 package E).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves (1) that an MKV whose first seconds read as one view but whose sampled stretches hold second-view pictures is NOT called
header-only; (2) that the second-eye sampling is its own Properties check with its own limit (60 s local, 300 s network or cloud),
so the header-only 3D rows, including the Dolby Vision profile, survive a slow sampler; (3) that its timeout notice is the D-298
wording; (4) that the first-seconds read shares the 300 s budget with the sampler; (5) that a found-but-no-settings file says so.
Data: the generated MV-HEVC clip of test_b78a (skipped without the encoder tools) and small stand-ins."""
# Standard library: sys (import path), tempfile (scratch), time (a slow stand-in), unittest (framework), pathlib, unittest.mock.
import sys
# tempfile makes scratch folders.
import tempfile
# time makes the stand-in slow.
import time
# unittest is the framework.
import unittest
# Path builds paths.
from pathlib import Path
# patch replaces functions for one test.
from unittest.mock import patch

# The tests folder holds the other test modules and the fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_b78a_second_views as b78a  # noqa: E402
import properties_ours as ours  # noqa: E402
import properties_read as read  # noqa: E402
import remux_helper as worker  # noqa: E402
import video_preservation as preservation  # noqa: E402


# The review's disagreement: first seconds say one view, the four stretches find the second view.
@unittest.skipUnless(b78a.FFMPEG and b78a.FFPROBE and b78a.MKVMERGE, 'ffmpeg, ffprobe and mkvmerge are needed')
class DisagreementTests(unittest.TestCase):
    # Build the generated clips once (reuses test_b78a's fixture builder).
    @classmethod
    def setUpClass(cls):
        # Same builder.
        b78a.RealClipTests.setUpClass.__func__(cls)

    # Scenario: first-seconds check forced to one-view, sampler 'found'. Failure means a real two-view file is labelled header-only.
    def test_found_wins_over_a_one_view_first_seconds(self):
        # Clean saved answers.
        preservation._SAMPLE_ANSWERS.clear()
        # The probe.
        movie = worker.probe(self.genuine)
        # Force the first-seconds check to one-view and the sampler to found.
        with patch.object(worker, 'mkv_second_view', return_value='one-view'), patch.object(
                worker, 'second_view_answer', return_value=('found', 'x')):
            # The Queue's state.
            state = worker.stereo_state(movie, str(self.genuine))
        # Two-view, not header-only.
        self.assertEqual(state['kind'], 'two-view')

    # Scenario: the opposite, one view in both. Failure means the one-eye file stops being header-only.
    def test_one_view_in_both_is_still_header_only(self):
        # Forced answers.
        with patch.object(worker, 'mkv_second_view', return_value='one-view'), patch.object(
                worker, 'second_view_answer', return_value=('none', 'x')):
            # The state.
            state = worker.stereo_state(worker.probe(self.one_eye), str(self.one_eye))
        # Header-only.
        self.assertEqual(state['kind'], 'header-only')

    # Scenario: the Properties row for the FFmpeg-made MKV mentions the missing settings. Failure means Properties is silent.
    def test_properties_row_mentions_missing_settings(self):
        # Clean saved answers.
        preservation._SAMPLE_ANSWERS.clear()
        # The probe.
        movie = worker.probe(self.genuine)
        # Small sampling shape, like the other tests.
        real = preservation.sample_second_views
        # Run the second-eye check.
        with patch.object(preservation, 'sample_second_views', lambda path, duration, ffmpeg, index=None: real(path, duration, ffmpeg, index, 2, 0.5)):
            # The rows.
            rows = ours.second_eye_facts(str(self.genuine), movie, worker)['streams']['0']
        # Found, with the settings sentence.
        self.assertIn('second eye\'s settings are missing', rows['video.second_views'])


# Stand-in movie: an HEVC MKV track listing two views, with a Dolby Vision profile row to prove it survives.
def movie():
    # One video stream.
    return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'view_ids_available': '0,1', 'disposition': {}}],
            'format': {'duration': '100'}}


# The structure of the checks and the timing.
class StructureTests(unittest.TestCase):
    # A stand-in worker whose FFmpeg exists.
    class Worker:
        # The tool lookup.
        @staticmethod
        def tool(name):
            # A path that is never run (the sampler is stubbed).
            return '/x/ffmpeg'

    # Scenario: the stereoscopic check no longer samples, and a separate second-eye check exists with the right limit. Failure means
    # the old 75 s single check is back.
    def test_checks_are_split_with_limits(self):
        # Local file.
        with patch.object(preservation, 'remote_reason', return_value=''):
            # The checks.
            checks = ours.make_checks(self.Worker, None, '/tmp/a.mkv', movie())
        # Name to limit.
        limits = {check[0]: check[2] for check in checks}
        # Header-only 3D check 10 s; the sampler 60 s.
        self.assertEqual((limits['stereoscopic'], limits['second eye']), (10, 60))
        # A network file gets 300 s and an own clock.
        with patch.object(preservation, 'remote_reason', return_value='the file is on a cloud drive'):
            # The checks.
            checks = ours.make_checks(self.Worker, None, '/tmp/a.mkv', movie())
        # The second-eye check.
        second = next(check for check in checks if check[0] == 'second eye')
        # Limit and option.
        self.assertEqual((second[2], second[3]['own_clock']), (300, True))

    # Scenario: the sampler runs longer than the overall cap; the 3D rows (and Dolby Vision) survive and the notice is D-298's.
    # Failure means every 3D row disappears again.
    def test_slow_sampler_keeps_the_3d_rows_and_says_why(self):
        # Small injected limits so the test is quick.
        with tempfile.TemporaryDirectory() as folder:
            # A file to read.
            path = Path(folder) / 'a.mkv'
            # Content.
            path.write_bytes(b'x' * 16)
            # The 3D rows that must survive.
            stereo = {'streams': {'0': {'video.spatial': 'Two separate views', 'video.dolby_vision_profile': 'Profile 20'}}}
            # A sampler stand-in that takes longer than the overall cap and its own limit.
            def slow():
                # Longer than the check's 0.4 s limit.
                time.sleep(1.5)
                # Never reached in time.
                return {'streams': {'0': {'video.second_views': 'late'}}}
            # The checks the plan offers.
            checks = [('stereoscopic', lambda: stereo, 10),
                      ('second eye', slow, 0.4, {'own_clock': True, 'notice': ours.SECOND_EYE_NOTICE})]
            # The plan: no outside tools, just our checks.
            plan = {'ffprobe': None, 'mediainfo': None, 'make_checks': lambda ff, mi: checks, 'cache': folder, 'versions': {}}
            # The probe results are needed for checks to run; give FFprobe a stand-in.
            plan['ffprobe'] = [sys.executable, '-c', 'import json;print(json.dumps({"streams":[],"format":{}}))']
            # Published revisions.
            published = []
            # What the checks handed over, captured at the join.
            joined = []
            # Keep the real join, noting its result.
            real = read.merge_ours
            # The spy.
            def spy(parts):
                # The real answer.
                result = real(parts)
                # Note it.
                joined.append(result)
                # Same answer.
                return result
            # Read with an overall cap far below the check's own limit.
            with patch.object(read, 'merge_ours', spy):
                # The read.
                model = read.read_properties(str(path), plan, published.append, limits={'overall': 0.1})
        # The 3D rows are there.
        self.assertEqual(joined[-1]['streams']['0']['video.dolby_vision_profile'], 'Profile 20')
        # Our checks' notice, from the model's sources list.
        message = next(source for source in model['sources'] if source['id'] == 'ours')['message']
        # The notice is the D-298 wording.
        self.assertIn('the file took too long to read from the network or cloud drive', message)
        # And not the old wrong one.
        self.assertNotIn('did not finish within', message)

    # Scenario: a check with its own clock may run past the overall cap and still be kept. Failure means the long read is cut at 60 s.
    def test_own_clock_runs_past_the_overall_cap(self):
        # A scratch file.
        with tempfile.TemporaryDirectory() as folder:
            # The file.
            path = Path(folder) / 'a.mkv'
            # Content.
            path.write_bytes(b'x' * 16)
            # A check taking 0.5 s against an overall cap of 0.1 s but its own limit of 3 s.
            def slowish():
                # Short sleep.
                time.sleep(0.5)
                # Its rows.
                return {'streams': {'0': {'video.second_views': 'Found'}}}
            # The plan.
            plan = {'ffprobe': [sys.executable, '-c', 'import json;print(json.dumps({"streams":[],"format":{}}))'], 'mediainfo': None,
                    'make_checks': lambda ff, mi: [('second eye', slowish, 3, {'own_clock': True})], 'cache': folder, 'versions': {}}
            # What the checks handed over, captured at the join.
            joined = []
            # Keep the real join.
            real = read.merge_ours
            # The spy.
            def spy(parts):
                # The real answer.
                result = real(parts)
                # Note it.
                joined.append(result)
                # Same answer.
                return result
            # Read.
            with patch.object(read, 'merge_ours', spy):
                # The read.
                read.read_properties(str(path), plan, lambda name: None, limits={'overall': 0.1})
        # Kept.
        self.assertEqual(joined[-1]['streams']['0']['video.second_views'], 'Found')


# The shared 300 s budget.
class SharedBudgetTests(unittest.TestCase):
    # Scenario: time the first-seconds read spent on a network file is taken off the sampler's 300 s. Failure means a slow file can
    # take about 600 s in all.
    def test_spent_time_is_taken_off_the_sampler_budget(self):
        # A file.
        with tempfile.TemporaryDirectory() as folder:
            # Path.
            path = Path(folder) / 'a.mkv'
            # Content.
            path.write_bytes(b'x' * 16)
            # Clear saved answers.
            preservation._SAMPLE_ANSWERS.clear()
            # Pretend the first read used the whole budget.
            preservation._REMOTE_SPENT[str(path)] = 301.0
            # Remote file; reading anything would be a fault because the budget is gone.
            with patch.object(preservation, 'remote_reason', return_value='the file is on a cloud drive'), patch.object(
                    preservation.subprocess, 'Popen', side_effect=AssertionError('must not read')):
                # The answer.
                state, words = preservation.sample_second_views(path, 5000, '/x/ffmpeg')
        # Not read, and the plain reason.
        self.assertEqual((state, words), ('unknown', 'the file took too long to read from the network or cloud drive'))
        # The figure was used up.
        self.assertNotIn(str(path), preservation._REMOTE_SPENT)


if __name__ == '__main__':
    unittest.main()
