# Dolby Vision Level 5 written into video that already has Dolby Vision: rules, mapping, edit, read-back (#618 stage 7, D-466).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""`dv_level5` on made-up numbers (always run), and the whole edit on clips made at test time (a profile 8.1 clip made with x265, dovi_tool and
mkvmerge as in `make_display_fixtures`, and the profile 7 clips of `test_dv81_worker`). Skipped when FFmpeg with x265, mkvmerge or dovi_tool is
missing. Generated files only: no real film, no television and no player was used."""
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import display_section as ds
import dv_level5 as dv
import hdr_metadata as hdr
import make_display_fixtures as fixtures
import remux_helper as worker

DOVI = '/opt/homebrew/bin/dovi_tool'
FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')
TOOLS = {'ffmpeg': FFMPEG, 'ffprobe': FFPROBE, 'dovi_tool': DOVI}
NS = 1_000_000_000
BOX = {'left': 0, 'top': 40, 'right': 0, 'bottom': 40}
READY = bool(FFMPEG and 'libx265' in fixtures.encoders() and os.path.exists(DOVI) and fixtures.have(fixtures.MKVMERGE))
NEED = unittest.skipUnless(READY, 'FFmpeg with x265, mkvmerge and the real dovi_tool are needed')


# One confirmed run (or another kind) from `start` to `end` nanoseconds.
def run(start, end, confirmed=True, source='detected', crop=None):
    """A section run."""
    return {'start': start, 'end': end, 'crop': dict(crop or BOX), 'source': source, 'confirmed': confirmed, 'confidence': 100}


# A section record for a 640 by 360 picture.
def record(*runs):
    """A version-1 section."""
    return ds.make(1, (640, 360), list(runs))


# A probe-shaped movie with one video stream.
def movie_of(profile=8, codec='hevc'):
    """What ffprobe would say about a 640 by 360 video with (or without) a Dolby Vision record."""
    stream = {'index': 0, 'codec_type': 'video', 'codec_name': codec, 'width': 640, 'height': 360}
    if profile is not None:
        stream['side_data_list'] = [{'side_data_type': 'DOVI configuration record', 'dv_profile': profile}]
    return {'streams': [stream], 'format': {}}


class Rules(unittest.TestCase):
    # Scenario: the Setting is off unless the environment says "1".
    def test_off_by_default(self):
        with mock.patch.dict('os.environ', {}, clear=True):
            self.assertFalse(dv.enabled())
        with mock.patch.dict('os.environ', {dv.ENVIRONMENT_KEY: '0'}):
            self.assertFalse(dv.enabled())
        with mock.patch.dict('os.environ', {dv.ENVIRONMENT_KEY: '1'}):
            self.assertTrue(dv.enabled())

    # Scenario: only confirmed, non-overlapping stretches count; a Level 5 the video states is kept.
    def test_confirmed_runs(self):
        self.assertEqual(dv.confirmed_runs(None, (640, 360)), (None, dv.REASON_NONE))
        self.assertEqual(dv.confirmed_runs(record(run(0, NS, confirmed=False)), (640, 360)), (None, dv.REASON_NONE))
        self.assertEqual(dv.confirmed_runs(record(run(0, 2 * NS), run(NS, 3 * NS, source='person')), (640, 360)), (None, dv.REASON_OVERLAP))
        own = record(run(0, NS), run(0, NS, False, 'dolby-vision-level5'))
        self.assertEqual(dv.confirmed_runs(own, (640, 360)), (None, dv.REASON_HAS_L5))
        runs, why = dv.confirmed_runs(record(run(2 * NS, 3 * NS), run(0, NS)), (640, 360))
        self.assertIsNone(why)
        self.assertEqual([item['start'] for item in runs], [0, 2 * NS])

    # Scenario: each rule of the plan gives its own plain reason and changes nothing; the right case adds one request.
    def test_add_to_job_reasons(self):
        good = record(run(0, NS))
        lines = []
        cases = (('no Dolby Vision', movie_of(None), {}, good, dv.REASON_NO_DV),
                 ('not HEVC', movie_of(8, 'h264'), {}, good, dv.REASON_NOT_HEVC),
                 ('profile 7 alone', movie_of(7), {}, good, dv.REASON_PROFILE7),
                 ('generate', movie_of(8), {0: {'generate': 'hdr10', 'strip_dolby_vision': False}}, good, dv.REASON_COMBINED),
                 ('strip', movie_of(8), {0: {'generate': None, 'strip_dolby_vision': True}}, good, dv.REASON_COMBINED),
                 ('no stretch', movie_of(8), {}, record(run(0, NS, confirmed=False)), dv.REASON_NONE),
                 ('no tool', movie_of(8), {}, good, dv.REASON_TOOL))
        for name, movie, ops, section, reason in cases:
            with self.subTest(name):
                lines.clear()
                jobs = dict(ops)
                dv.add_to_job(jobs, movie, section, name != 'no tool', lines.append)
                self.assertEqual(jobs, ops)
                self.assertEqual(lines, [f'Dolby Vision Level 5 was not added: {reason}'])
        jobs = {}
        dv.add_to_job(jobs, movie_of(8), good, True, lines.append)
        self.assertEqual(len(jobs[0]['level5']), 1)
        self.assertFalse(jobs[0]['to81'])
        # Profile 7 is accepted when the 8.1 change is asked for in the same job, and the other choices are kept.
        jobs = {0: {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': True, 'to81': True, 'accept_fel': False}}
        dv.add_to_job(jobs, movie_of(7), good, True, lines.append)
        self.assertTrue(jobs[0]['to81'] and jobs[0]['strip_hdr10plus'] and jobs[0]['level5'])
        self.assertTrue(hdr.ops_active(jobs[0]))
        self.assertIn('dovi_tool', hdr.required_tools(jobs[0]))

    # Scenario: the queue row reason is the same text.
    def test_reason_for_source(self):
        good = record(run(0, NS))
        self.assertIsNone(dv.reason_for_source(movie_of(8), good))
        self.assertEqual(dv.reason_for_source(movie_of(7), good), dv.REASON_PROFILE7)
        self.assertEqual(dv.reason_for_source(movie_of(None), good), dv.REASON_NO_DV)
        self.assertEqual(dv.reason_for_source(movie_of(8), None), dv.REASON_NONE)
        self.assertEqual(dv.reason_for_source(movie_of(8), good, have_tool=False), dv.REASON_TOOL)

    # Scenario: a run edge that falls between reordered (B-frame) pictures lands on the right pictures.
    def test_stored_order_with_b_frames(self):
        # Shown order is 0, 40, 80, 120, 160, 200 ms; stored order is I P B ... as 0, 120, 40, 80, 200, 160.
        stored = [0, 120_000_000, 40_000_000, 80_000_000, 200_000_000, 160_000_000]
        runs = [run(0, 100_000_000)]
        got = dv.positions(runs, stored)
        # Pictures shown at 0, 40 and 80 ms are inside; the one stored second (shown at 120) is not.
        self.assertEqual(got, [0, None, 0, 0, None, None])
        edit, expected = dv.build_edit(runs, got)
        self.assertEqual(expected, [(0, 40, 0, 40), (0, 0, 0, 0), (0, 40, 0, 40), (0, 40, 0, 40), (0, 0, 0, 0), (0, 0, 0, 0)])
        # Stored positions 0 and 2-3 are two separate ranges.
        self.assertEqual(edit['edits'], {'all': 0, '0-0': 1, '2-3': 1})
        self.assertEqual(edit['presets'][1], {'id': 1, 'left': 0, 'right': 0, 'top': 40, 'bottom': 40})
        self.assertFalse(edit['crop'])
        # The same values in shown order are one run of three pictures.
        shown = dv.to_display_order(expected, [t // 1000 for t in stored])
        self.assertEqual([bool(any(box)) for box in shown], [True, True, True, False, False, False])

    # Scenario: two runs with the same box share a preset; a picture with no time or no picture in a run is refused.
    def test_presets_and_refusals(self):
        runs = [run(0, NS), run(2 * NS, 3 * NS), run(4 * NS, 5 * NS, crop={'left': 0, 'top': 20, 'right': 0, 'bottom': 20})]
        assigned = dv.positions(runs, [0, NS, 2 * NS, 4 * NS])
        edit, _ = dv.build_edit(runs, assigned)
        self.assertEqual(len(edit['presets']), 3)
        self.assertEqual(edit['edits'], {'all': 0, '0-0': 1, '2-2': 1, '3-3': 2})
        with self.assertRaises(ValueError):
            dv.positions(runs, [0, None])
        with self.assertRaises(ValueError):
            dv.build_edit(runs, [None, None])

    # Scenario: a time that rounds to the microsecond is inside the run that was found from the same rounded time.
    def test_microsecond_rounding(self):
        edge = 41_667_000
        self.assertEqual(dv.positions([run(edge, 90_000_000)], [41_666_667]), [0])

    # Scenario: a report with a bad shape, an area it does not define or too many pictures is refused.
    def test_report_is_checked(self):
        with self.assertRaises(RuntimeError):
            dv.offsets_from_report({}, 3)
        with self.assertRaises(RuntimeError):
            dv.offsets_from_report({'active_area': {'presets': [{'id': 0, 'left': 0, 'right': 0, 'top': 4, 'bottom': 4}], 'edits': {'0-9': 0}}}, 3)
        good = {'active_area': {'presets': [{'id': 0, 'left': 0, 'right': 0, 'top': 4, 'bottom': 4}], 'edits': {'1-2': 0}}}
        self.assertEqual(dv.offsets_from_report(good, 3), [(0, 0, 0, 0), (0, 4, 0, 4), (0, 4, 0, 4)])
        # A bare "all" covers every picture (#620).
        every = {'active_area': {'presets': [{'id': 0, 'left': 0, 'right': 0, 'top': 4, 'bottom': 4}], 'edits': {'all': 0}}}
        self.assertEqual(dv.offsets_from_report(every, 3), [(0, 4, 0, 4)] * 3)

    # Scenario: the job and the queue row are wired, gated by the Setting, and the new module is copied into the app.
    def test_job_is_wired_and_gated(self):
        source = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn('if dv_level5.enabled() and not overwrite:', source)
        self.assertIn('REPLACES_ORIGINAL_NOTE', source)
        self.assertEqual(worker.REPLACES_ORIGINAL_NOTE, 'Not added: this job replaces the original file, and these changes are only made on a new copy.')
        self.assertIn("'dvLevel5': dv_level5_inspection(path, movie)", source)
        self.assertIn('dv_level5.check_output(partial', source)
        self.assertIn('dv_level5.py', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


# A profile 8.1 clip with a stated Dolby Vision record (so ffprobe shows the profile), B-frames, 100 pictures at 25 fps.
def clip_with_record(folder, top=0, bottom=0, split=None, suffix='.mp4'):
    base = fixtures.dolby_vision_clip(folder, top, bottom, split, suffix='.mp4')
    if base is None:
        return None
    out = Path(folder) / f'rec-{top}-{bottom}-{split}{suffix}'
    stated = Path(folder) / f'rec-{top}-{bottom}-{split}.mp4'
    hdr.rewrite_mp4_samples(base, stated, lambda k, sample: sample, hdr.dovi_record(8, 5, 1, rpu=True, el=False, bl=True))
    if suffix != '.mp4':
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(stated), '-c', 'copy', str(out)], check=True)
        return out
    return stated


# The units of every picture of a video in stored order, as `dovi_tool export -d all` sees them, with Level 5 taken out.
def other_fields(folder, clip, name):
    import hdr_metadata
    layout = hdr_metadata.read_video_track(clip)
    units = []
    for sample in hdr_metadata.iter_samples(clip, layout):
        units += [nal for nal in hdr_metadata.split_nals(sample, layout['length_size']) if hdr_metadata.nal_type(nal) == hdr_metadata.RPU_NAL]
    (Path(folder) / f'{name}.rpu').write_bytes(hdr_metadata.rpu_file_bytes(units))
    subprocess.run([DOVI, 'export', '-i', str(Path(folder) / f'{name}.rpu'), '-d', f'all={Path(folder) / name}.json'], check=True, capture_output=True)
    data = json.loads((Path(folder) / f'{name}.json').read_text(encoding='utf-8'))
    # Level 5 is the thing allowed to change (and the checksum that covers it): drop them wherever they are listed, then compare the rest.
    def strip(item):
        if isinstance(item, dict):
            return {key: strip(value) for key, value in item.items() if 'crc32' not in key and 'active_area' not in key and 'Level5' not in key and 'level5' not in key}
        if isinstance(item, list):
            return [strip(value) for value in item]
        return item
    return strip(data)


@NEED
class WholeEdit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.clip = clip_with_record(cls.scratch)
        # The first 47 pictures SHOWN (0 to 1.84 s) are the stretch; picture 47 is shown at 1.88 s.
        cls.runs = [run(0, 1_880_000_000)]

    def ops(self, **keys):
        base = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, 'to81': False, 'accept_fel': False,
                'level5': self.runs, 'level5_video': 1}
        return dict(base, **keys)

    def stage(self, clip, ops):
        movie = worker.probe(clip)
        stream = next(s for s in movie['streams'] if s['codec_type'] == 'video')
        analysis = worker.analyze_movie_hdr(clip, movie)[stream['index']]
        folder = Path(tempfile.mkdtemp(dir=self.scratch)) / 'stage'
        lines = []
        done = worker.stage_hdr_video(clip, stream, analysis, ops, folder, {'dovi_tool': DOVI}, lines.append, lambda _: None)
        return done, lines, folder

    # Scenario: the staged copy carries the area on exactly the pictures SHOWN inside the stretch, nothing else about the data changes, the
    # picture count and times are the same, and the source is untouched.
    def test_level5_on_the_shown_pictures_only(self):
        held = self.clip.read_bytes()
        before = other_fields(self.scratch, self.clip, 'before')
        done, lines, folder = self.stage(self.clip, self.ops())
        expected = done['level5']['expected']
        self.assertEqual(len(expected), 100)
        self.assertEqual([bool(any(box)) for box in expected], [True] * 47 + [False] * 53)
        self.assertEqual(expected[0], (0, 40, 0, 40))
        self.assertEqual(other_fields(self.scratch, done['path'], 'after'), before)
        self.assertEqual(len(worker.hdr_metadata.read_video_track(done['path'])['sizes']), 100)
        self.assertTrue(worker.same_presentation_times(done['source_times'], worker.packet_times(done['path'], 0)))
        self.assertTrue(any('Level 5' in line for line in lines))
        self.assertEqual(self.clip.read_bytes(), held)

    # Scenario: the unchanged and the changed staged file have the same pictures in the same order (packets in stored order).
    def test_picture_data_is_unchanged(self):
        done, _, _ = self.stage(self.clip, self.ops())
        sizes_old = worker.hdr_metadata.read_video_track(self.clip)['sizes']
        times_old = worker.packet_times(self.clip, 0)
        self.assertTrue(worker.same_presentation_times(times_old, worker.packet_times(done['path'], 0)))
        self.assertEqual(len(sizes_old), len(worker.hdr_metadata.read_video_track(done['path'])['sizes']))

    # Scenario: the whole job writes an MKV and an MP4 whose areas read back as planned; the source is byte-identical.
    def test_mkv_and_mp4_outputs(self):
        for suffix in ('.mkv', '.mp4'):
            with self.subTest(suffix=suffix):
                source = clip_with_record(self.scratch, suffix='.mp4')
                held = source.read_bytes()
                movie = worker.probe(source)
                index = next(s['index'] for s in movie['streams'] if s['codec_type'] == 'video')
                out = self.scratch / f'job{suffix}'
                lines = []
                worker.remux(source, out, lines.append, hdr_conversions={index: self.ops()})
                self.assertTrue(out.exists())
                self.assertTrue(any('read back from the new file' in line for line in lines), lines)
                found = dv.read_back(out, 1, TOOLS, 100)
                self.assertEqual([bool(any(box)) for box in found], [True] * 47 + [False] * 53)
                self.assertEqual(found[0], (0, 40, 0, 40))
                self.assertEqual(source.read_bytes(), held)
                out.unlink()

    # Scenario (#620): Level 5 alone changes no HDR format, so the video track keeps the title it had (it is not renamed after the HDR formats).
    def test_level5_keeps_the_source_title(self):
        source = self.scratch / 'titled.mkv'
        subprocess.run([worker.FFMPEG if hasattr(worker, 'FFMPEG') else 'ffmpeg', '-v', 'error', '-y', '-i', str(self.clip), '-map', '0', '-c', 'copy',
                        '-metadata:s:v:0', 'title=My Film', str(source)], check=True)
        movie = worker.probe(source)
        index = next(s['index'] for s in movie['streams'] if s['codec_type'] == 'video')
        out = self.scratch / 'titled-out.mkv'
        worker.remux(source, out, lambda _: None, hdr_conversions={index: self.ops()})
        tags = next(s for s in worker.probe(out)['streams'] if s['codec_type'] == 'video').get('tags', {})
        self.assertEqual(tags.get('title'), 'My Film')

    # Scenario: without the request nothing is added (the switch off means no request is made).
    def test_no_request_writes_nothing(self):
        out = self.scratch / 'plain.mkv'
        worker.remux(self.clip, out, lambda _: None)
        self.assertEqual(set(dv.read_back(out, 1, TOOLS, 100)), {(0, 0, 0, 0)})

    # Scenario: a read-back that differs saves nothing (both the staged check and the finished-file check).
    def test_a_wrong_read_back_saves_nothing(self):
        movie = worker.probe(self.clip)
        index = next(s['index'] for s in movie['streams'] if s['codec_type'] == 'video')
        out = self.scratch / 'bad.mkv'
        with mock.patch.object(dv, 'check_output', side_effect=RuntimeError('differs. Nothing was saved.')):
            with self.assertRaises(RuntimeError):
                worker.remux(self.clip, out, lambda _: None, hdr_conversions={index: self.ops()})
        self.assertFalse(out.exists())
        # The edit's own check: dovi_tool's report is replaced by one that says something else.
        wrong = {'active_area': {'presets': [{'id': 0, 'left': 0, 'right': 0, 'top': 1, 'bottom': 1}], 'edits': {'0-5': 0}}}
        real = dv.export_level5
        calls = []
        def fake(tool, rpu, report):
            calls.append(rpu)
            return real(tool, rpu, report) if len(calls) == 1 else wrong
        with mock.patch.object(dv, 'export_level5', side_effect=fake):
            with self.assertRaises(RuntimeError) as caught:
                self.stage(self.clip, self.ops())
        self.assertIn('Nothing was saved', str(caught.exception))
        with self.assertRaises(RuntimeError):
            dv.check_output(self.clip, 1, TOOLS, [(0, 9, 0, 9)] * 100)

    # Scenario: a video that already states a picture area keeps it: nothing is added and the reason is in the Run Log.
    def test_existing_level5_is_kept(self):
        clip = clip_with_record(self.scratch, top=60, bottom=60, split=30)
        done, lines, _ = self.stage(clip, self.ops())
        self.assertIsNone(done['level5'])
        self.assertTrue(any(dv.REASON_HAS_L5 in line for line in lines), lines)
        found = dv.read_back(clip, 1, TOOLS, 100)
        self.assertEqual([bool(any(box)) for box in found], [True] * 30 + [False] * 70)

    # Scenario: a stretch that holds no picture adds nothing and says so.
    def test_a_stretch_without_pictures_adds_nothing(self):
        done, lines, _ = self.stage(self.clip, self.ops(level5=[run(50 * NS, 60 * NS)]))
        self.assertIsNone(done['level5'])
        self.assertTrue(any(dv.REASON_NO_PICTURE in line for line in lines), lines)


@NEED
class ProfileSeven(unittest.TestCase):
    # Scenario: profile 7 with the 8.1 change and Level 5 go through ONE editor run; the result is profile 8 with the area on the right
    # pictures. (A minimal second layer needs no approval.)
    def test_one_run_for_the_change_and_level5(self):
        import test_dv81_worker as seven
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        clip = seven.make_profile_7_clip(scratch.name, 'mel_orig.bin', seconds=1)
        movie = worker.probe(clip)
        stream = next(s for s in movie['streams'] if s['codec_type'] == 'video')
        analysis = worker.analyze_movie_hdr(clip, movie)[stream['index']]
        self.assertEqual(dv.stream_profile(stream), 7)
        times = worker.packet_times(clip, 0)
        base = times[0]
        half = int(float(times[1][12][0] * base) * 1e9)
        runs = [run(0, half)]
        ops = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, 'to81': True, 'accept_fel': False,
               'level5': runs, 'level5_video': 1}
        folder = Path(scratch.name) / 'stage'
        calls = []
        real = worker.run_dovi_tool_for_81
        def counting(tool, *arguments):
            calls.append(arguments[0])
            return real(tool, *arguments)
        with mock.patch.object(worker, 'run_dovi_tool_for_81', side_effect=counting):
            done = worker.stage_hdr_video(clip, stream, analysis, ops, folder, {'dovi_tool': DOVI}, lambda _: None, lambda _: None)
        self.assertEqual(calls.count('editor'), 1)
        self.assertEqual(done['result']['dolby_vision']['profile'], 8)
        expected = done['level5']['expected']
        self.assertEqual(len(expected), 24)
        self.assertTrue(any(any(box) for box in expected))
        self.assertTrue(not all(any(box) for box in expected))
        # Without the 8.1 change profile 7 is refused before any work.
        jobs = {}
        lines = []
        dv.add_to_job(jobs, movie, record(run(0, NS)), True, lines.append)
        self.assertEqual(jobs, {})


class LevelFiveNeverStopsAJob(unittest.TestCase):
    # A Level-5-only request, for the helper to look at.
    def request(self):
        return {3: {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, 'to81': False, 'accept_fel': False,
                    'level5': [(0, 1)], 'level5_video': 1}}

    # Scenario: too little free space for the staging copies drops Level 5 with a plain line, and the job carries on.
    def test_no_room_drops_level5(self):
        folder = Path(tempfile.mkdtemp(prefix='l5-room-'))
        self.addCleanup(shutil.rmtree, folder, True)
        source = folder / 'film.mkv'
        source.write_bytes(bytes(1000))
        ops, lines = self.request(), []
        free = shutil.disk_usage(folder)._replace(free=1500)
        with mock.patch('shutil.disk_usage', return_value=free):
            worker.drop_level5_that_cannot_run(source, folder / 'out.mkv', {}, [], ops, {}, lines.append)
        self.assertEqual(ops, {})
        self.assertEqual(len(lines), 1)
        self.assertIn('Dolby Vision Level 5 was not added', lines[0])
        self.assertIn('free space', lines[0])

    # Scenario: a request the rewrite would refuse is dropped with the refusal's words; one it accepts stays; room being plentiful.
    def test_refused_request_is_dropped_and_allowed_one_stays(self):
        folder = Path(tempfile.mkdtemp(prefix='l5-ok-'))
        self.addCleanup(shutil.rmtree, folder, True)
        source = folder / 'film.mkv'
        source.write_bytes(bytes(1000))
        planned = [({'index': 3}, None, None)]
        analysis = {3: {'blocker': None, 'summary': 'x'}}
        for refuse, expected in ((ValueError('Not allowed here.'), {}), (None, self.request())):
            ops, lines = self.request(), []
            with mock.patch.object(worker, 'analyze_movie_hdr', return_value=analysis), \
                    mock.patch.object(worker, 'is_motion_video', return_value=True), \
                    mock.patch.object(worker.hdr_metadata, 'validate_ops', side_effect=refuse):
                worker.drop_level5_that_cannot_run(source, folder / 'out.mkv', {}, planned, ops, {}, lines.append)
            self.assertEqual(ops, expected)
            self.assertEqual(bool(lines), refuse is not None)
            if refuse:
                self.assertIn('Not allowed here.', lines[0])


if __name__ == '__main__':
    unittest.main()
