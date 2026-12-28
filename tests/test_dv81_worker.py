# Worker side of changing Dolby Vision 7 to 8.1 (#582 item 2, D-429): staging, checks, verification and the FEL/MEL probe.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

Offline cases need no tool: the text dovi_tool prints is read correctly (pinned to the exact dovi_tool 2.3.4 output), a
picture holding no or two Dolby Vision data units stops the job, and the sample-by-sample check passes the right result and
catches a leftover second layer, a wrong data unit and a changed picture.

Tool cases use the real dovi_tool (skipped when it is absent) and a tiny clip made with FFmpeg and x265 (skipped when
absent). The clip is made Dolby Vision 7 by writing a real profile 7 RPU (from dovi_tool's own MIT test files, see
tests/fixtures/dovi_tool/NOTICE.txt) and a stand-in second layer unit into every picture. Nothing is played."""
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr
import media_fixtures as media
import remux_helper as worker
from test_hdr_metadata import build_mp4, nal

REAL_DOVI = '/opt/homebrew/bin/dovi_tool'
FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'dovi_tool'
READY = bool(media.FFMPEG and media.has_encoder('libx265')) and os.path.exists(REAL_DOVI)

# `dovi_tool info --summary` output captured from dovi_tool 2.3.4 (the lines that matter, verbatim).
SUMMARY_FEL = 'Parsing RPU file...\n\nSummary:\n  Frames: 1\n  Profile: 7 (FEL)\n  DM version: 1 (CM v2.9)\n'
SUMMARY_MEL = 'Parsing RPU file...\n\nSummary:\n  Frames: 1\n  Profile: 7 (MEL)\n  DM version: 1 (CM v2.9)\n'
SUMMARY_81 = 'Parsing RPU file...\n\nSummary:\n  Frames: 1\n  Profile: 8\n  DM version: 1 (CM v2.9)\n'


def ops(**keys):
    return hdr.normalize_ops(dict({'convert_dolby_vision_81': True}, **keys))


def unit(name):
    # The RPU of a dovi_tool test file as an HEVC NAL unit (type 62): 7C 01, then the data after the start code.
    return b'\x7c\x01' + (FIXTURES / name).read_bytes()[4:]


class Summary(unittest.TestCase):
    def test_exact_dovi_tool_2_3_4_text(self):
        self.assertEqual(hdr.parse_rpu_summary(SUMMARY_FEL), {'profile': 7, 'el_type': 'FEL'})
        self.assertEqual(hdr.parse_rpu_summary(SUMMARY_MEL), {'profile': 7, 'el_type': 'MEL'})
        self.assertEqual(hdr.parse_rpu_summary(SUMMARY_81), {'profile': 8, 'el_type': None})
        self.assertEqual(hdr.parse_rpu_summary('nothing useful'), {'profile': None, 'el_type': None})
        # A film with both kinds of picture counts as FEL (needs approval); only a MEL-only summary is MEL.
        for text in ('  Profile: 7 (FEL, MEL)', '  Profile: 7 (MEL, FEL)', '  Profile: 7 (FEL, FEL)'):
            self.assertEqual(hdr.parse_rpu_summary(text), {'profile': 7, 'el_type': 'FEL'})
        self.assertEqual(hdr.parse_rpu_summary('  Profile: 7 (MEL, MEL)'), {'profile': 7, 'el_type': 'MEL'})

    def test_rpu_file_is_start_code_then_data_without_the_nal_header(self):
        self.assertEqual(hdr.rpu_file_bytes([unit('fel_orig.bin')]), (FIXTURES / 'fel_orig.bin').read_bytes())


class Offline(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def make(self, name, samples):
        path = self.folder / name
        build_mp4(path, samples)
        return path

    def samples(self, *per_sample):
        return [hdr.join_nals(list(units), 4) for units in per_sample]

    def test_each_picture_must_hold_exactly_one_rpu(self):
        picture = nal(1, b'\x01\x02')
        for units in ((picture,), (picture, nal(62, b'a'), nal(62, b'b'))):
            path = self.make('bad.mp4', self.samples([picture, nal(62, b'a')] * 1, units))
            with self.assertRaises(RuntimeError) as caught:
                worker.collect_rpu_units(path, hdr.read_video_track(path))
            self.assertIn('Picture 2', str(caught.exception))

    def test_units_come_back_in_decode_order(self):
        rpus = [nal(62, bytes([k]) * 3) for k in range(5)]
        path = self.make('ok.mp4', self.samples(*[(nal(1, b'\x05' * (k + 2)), rpus[k], nal(63, b'el')) for k in range(5)]))
        self.assertEqual(worker.collect_rpu_units(path, hdr.read_video_track(path)), rpus)

    def verify(self, old, new, converted):
        split, done = self.make('split.mp4', old), self.make('done.mp4', new)
        return worker.verify_converted_samples(split, done, {'generate': None, 'strip_dolby_vision': False,
                                               'strip_hdr10plus': False, 'to81': True}, converted,
                                               list(range(len(old))), 4)

    def pictures(self, count=5):
        return [nal(1, bytes([k]) * (k + 2)) for k in range(count)]

    def test_verification_passes_the_right_result_and_catches_each_fault(self):
        pictures = self.pictures()
        converted = [nal(62, b'new' + bytes([k])) for k in range(5)]
        old = self.samples(*[(pictures[k], nal(62, b'old'), nal(63, b'el')) for k in range(5)])
        good = self.samples(*[(pictures[k], converted[k]) for k in range(5)])
        self.assertEqual(self.verify(old, good, converted), 5)
        # A second layer unit left behind.
        left = self.samples(*[(pictures[k], converted[k], nal(63, b'el')) for k in range(5)])
        # The unit of another picture.
        swapped = self.samples(*[(pictures[k], converted[(k + 1) % 5]) for k in range(5)])
        # The old unit not replaced.
        unchanged = self.samples(*[(pictures[k], nal(62, b'old')) for k in range(5)])
        # A changed picture.
        altered = self.samples(*[(nal(1, b'x' * (k + 2)), converted[k]) for k in range(5)])
        for bad in (left, swapped, unchanged, altered):
            with self.assertRaises(RuntimeError):
                self.verify(old, bad, converted)

    def test_a_mixed_summary_needs_approval_and_a_missing_frame_rate_stops_plainly(self):
        fake = self.folder / 'dovi_tool_mixed'
        fake.write_text('#!%s\nimport shutil, sys\na = sys.argv[1:]\n'
                        'if a[0] == "editor":\n    shutil.copy(a[a.index("-i") + 1], a[a.index("-o") + 1])\n'
                        'else:\n    print("Summary:\\n  Frames: 1\\n  Profile: 7 (FEL, MEL)")\n' % sys.executable)
        fake.chmod(0o755)
        path = self.make('mixed.mp4', self.samples(*[(nal(1, b'\x01'), unit('mel_orig.bin')) for k in range(5)]))
        folder = self.folder / 'work_mixed'
        folder.mkdir()
        with self.assertRaises(RuntimeError) as caught:
            worker.convert_rpus_to_81(path, hdr.read_video_track(path), 5, ops(), {}, None, str(fake), folder, lambda _: None)
        self.assertIn('full second layer', str(caught.exception))

    def test_the_second_layer_probe_is_remembered_per_file_and_track(self):
        from unittest import mock
        path = self.folder / 'cache.bin'
        path.write_bytes(b'x')
        worker.SECOND_LAYER_CACHE.clear()
        with mock.patch.object(worker, '_probe_second_layer_now', return_value='FEL') as probe:
            self.assertEqual(worker.probe_second_layer(path, {'index': 0}), 'FEL')
            self.assertEqual(worker.probe_second_layer(path, {'index': 0}), 'FEL')
            self.assertEqual(probe.call_count, 1)
            worker.probe_second_layer(path, {'index': 1})
            self.assertEqual(probe.call_count, 2)
        # A failure (None) is not remembered.
        worker.SECOND_LAYER_CACHE.clear()
        with mock.patch.object(worker, '_probe_second_layer_now', return_value=None) as probe:
            worker.probe_second_layer(path, {'index': 0})
            worker.probe_second_layer(path, {'index': 0})
            self.assertEqual(probe.call_count, 2)

    def test_a_pipeline_that_overruns_its_time_limit_is_stopped(self):
        with self.assertRaises(RuntimeError) as caught:
            worker.run_pipeline([sys.executable, '-c', 'import time; time.sleep(30)'],
                                [sys.executable, '-c', 'import sys; sys.stdin.read()'], timeout=1)
        self.assertIn('within 1 seconds', str(caught.exception))

    def test_a_missing_frame_rate_stops_with_a_plain_message(self):
        fake = self.folder / 'dovi_tool_ok'
        fake.write_text('#!%s\nimport shutil, sys\na = sys.argv[1:]\n'
                        'if a[0] == "editor":\n    shutil.copy(a[a.index("-i") + 1], a[a.index("-o") + 1])\n'
                        'else:\n    print("Summary:\\n  Frames: 1\\n  Profile: 8")\n' % sys.executable)
        fake.chmod(0o755)
        path = self.make('nofps.mp4', self.samples(*[(nal(1, b'\x01'), unit('mel_orig.bin')) for k in range(5)]))
        folder = self.folder / 'work_fps'
        folder.mkdir()
        # The stand-in reports profile 7 only through the real summary text, so use a MEL one for the first call.
        with mock_summary():
            with self.assertRaises(RuntimeError) as caught:
                worker.convert_rpus_to_81(path, hdr.read_video_track(path), 5, ops(), {'width': 3840, 'height': 2160, 'frame_rate': None},
                                          None, str(fake), folder, lambda _: None)
        self.assertIn('frame rate', str(caught.exception))

    def test_a_tool_that_gives_back_profile_7_stops_the_job(self):
        # A stand-in dovi_tool that reports profile 7 (MEL) for everything and copies the file for the editor.
        fake = self.folder / 'dovi_tool'
        fake.write_text('#!%s\nimport shutil, sys\na = sys.argv[1:]\n'
                        'if a[0] == "editor":\n    shutil.copy(a[a.index("-i") + 1], a[a.index("-o") + 1])\n'
                        'else:\n    print("Summary:\\n  Frames: 1\\n  Profile: 7 (MEL)")\n' % sys.executable)
        fake.chmod(0o755)
        rpus = [unit('mel_orig.bin')] * 5
        path = self.make('p7.mp4', self.samples(*[(nal(1, b'\x01'), rpus[k]) for k in range(5)]))
        folder = self.folder / 'work'
        folder.mkdir()
        with self.assertRaises(RuntimeError) as caught:
            worker.convert_rpus_to_81(path, hdr.read_video_track(path), 5, ops(), {}, None, str(fake), folder, lambda _: None)
        self.assertIn('expected 8', str(caught.exception))


def mock_summary():
    # Reports profile 7 (MEL) before the change and profile 8 after it, whatever the tool says.
    from unittest import mock
    answers = iter(['Profile: 7 (MEL)', 'Profile: 8'])
    return mock.patch.object(worker, 'run', side_effect=lambda *a: next(answers) if a[1] == 'info' else
                             __import__('shutil').copy(a[a.index('-i') + 1], a[a.index('-o') + 1]) and '')


# A 10-bit HEVC clip (one second unless `seconds` says more), made Dolby Vision 7: every picture gets a real profile 7 RPU and a stand-in second layer unit.
def make_profile_7_clip(folder, rpu_file, seconds=1):
    plain = Path(folder) / 'plain.mp4'
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x180:r=24:d={seconds}',
              '-vf', 'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
              '-c:v', 'libx265', '-x265-params', 'log-level=none:keyint=12:hdr10=1:repeat-headers=1', '-tag:v', 'hvc1', plain)
    layout = hdr.read_video_track(plain)
    size = layout['length_size']
    rpu, layer = unit(rpu_file), nal(63, b'\x01\x02\x03\x04')

    def add(k, sample):
        return hdr.join_nals(hdr.split_nals(sample, size) + [rpu, layer], size)

    out = Path(folder) / ('p7-' + rpu_file.replace('.bin', '') + '.mp4')
    hdr.rewrite_mp4_samples(plain, out, add, hdr.dovi_record(7, 5, 6, rpu=True, el=True, bl=True))
    return out


@unittest.skipUnless(READY, 'FFmpeg with x265 and the real dovi_tool are needed')
class WithTheRealTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.clips = {name: make_profile_7_clip(cls.scratch, name) for name in ('fel_orig.bin', 'mel_orig.bin')}

    def stage(self, clip, **keys):
        movie = worker.probe(clip)
        stream = next(s for s in movie['streams'] if s['codec_type'] == 'video')
        analysis = worker.analyze_movie_hdr(clip, movie)[stream['index']]
        folder = Path(tempfile.mkdtemp(dir=self.scratch)) / 'stage'
        return worker.stage_hdr_video(clip, stream, analysis, ops(**keys), folder, {'dovi_tool': REAL_DOVI},
                                      lambda _: None, lambda _: None), analysis, folder

    def test_the_clip_reads_as_profile_7_and_the_second_layer_is_identified(self):
        for name, kind in (('fel_orig.bin', 'FEL'), ('mel_orig.bin', 'MEL')):
            movie = worker.probe(self.clips[name])
            analysis = next(iter(worker.analyze_movie_hdr(self.clips[name], movie).values()))
            self.assertEqual(analysis['dolby_vision']['profile'], 7)
            self.assertIn('dv-to-81', analysis['eligible'])
            self.assertEqual(analysis['dolby_vision']['el_type'], kind)

    def test_a_full_second_layer_that_was_approved_becomes_8_1(self):
        staged, analysis, folder = self.stage(self.clips['fel_orig.bin'], accept_fel_loss=True)
        converted = staged['path']
        record = worker.dovi_side_data(worker.probe(converted)['streams'][0])
        self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id'], record['el_present_flag'],
                          record['rpu_present_flag'], record['bl_present_flag'], record['dv_level']), (8, 1, 0, 1, 1, 5))
        layout = hdr.read_video_track(converted)
        units = [[n for n in hdr.split_nals(s, layout['length_size']) if hdr.nal_type(n) in (62, 63)]
                 for s in hdr.iter_samples(converted, layout)]
        self.assertEqual({tuple(hdr.nal_type(n) for n in u) for u in units}, {(62,)})
        self.assertEqual(staged['result']['dolby_vision']['profile'], 8)
        # Every converted unit is what dovi_tool's editor gives for the original one.
        edit, out = self.scratch / 'edit.json', self.scratch / 'expected.bin'
        edit.write_text('{"mode": 2}')
        subprocess.run([REAL_DOVI, 'editor', '-i', str(FIXTURES / 'fel_orig.bin'), '-j', str(edit), '-o', str(out)],
                       capture_output=True, check=True)
        expected = hdr.generated_rpu_nals(out.read_bytes(), 1)[0]
        self.assertEqual({u[0] for u in units}, {expected})

    def test_a_full_second_layer_that_was_not_approved_stops_the_job(self):
        with self.assertRaises(RuntimeError) as caught:
            self.stage(self.clips['fel_orig.bin'])
        self.assertIn('full second layer', str(caught.exception))

    def test_a_minimal_second_layer_needs_no_approval(self):
        staged, _, _ = self.stage(self.clips['mel_orig.bin'])
        self.assertEqual(worker.dovi_side_data(worker.probe(staged['path'])['streams'][0])['dv_profile'], 8)

    def test_the_whole_job_saves_nothing_when_it_stops(self):
        output = self.scratch / 'refused.mp4'
        with self.assertRaises(RuntimeError):
            with unittest.mock.patch.dict(os.environ, {'MEEDYA_DOVI_TOOL': REAL_DOVI}):
                worker.remux(self.clips['fel_orig.bin'], output, lambda _: None,
                             hdr_conversions={0: ops()})
        self.assertFalse(output.exists())
        self.assertEqual([p.name for p in self.scratch.iterdir() if p.name.startswith('.meedya-')], [])


if __name__ == '__main__':
    unittest.main()
