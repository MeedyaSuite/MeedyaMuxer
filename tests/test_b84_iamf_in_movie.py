# Tests for build 84, package P9 (H1): the Eclipsa Audio (IAMF) sound as an extra track INSIDE the MP4 movie (#345, parts of #502).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and generated sources, run through run_native_job (the entry point the app uses). The H0 measurement is in
docs/plans/build84-h0-measurement.md. What is NOT tested here: playback on a real IAMF device, and QuickTime Player itself
(the Apple decode check reads the picture; `afinfo` reads the sound tracks through Apple's audio file code)."""
# contextlib captures what the worker prints.
import contextlib
# io holds the captured text.
import io
# json reads ffprobe.
import json
# os checks environment and files.
import os
# Path for folders.
from pathlib import Path
# shutil finds Apple's own tools.
import shutil
# subprocess makes sources and reads results.
import subprocess
# sys edits the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the runner; mock replaces functions to prove which path ran.
import unittest
from unittest import mock

# The project folder, then src/ and tests/ on the import path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker
import iamf_create
from test_iamf_create import READY, FFMPEG

# The bundled Apple decode helper of the installed app, run only (never changed); a developer can name another.
APPLE_CHECK = os.environ.get('MEEDYA_APPLE_DECODE') or '/Applications/MeedyaSuite/MeedyaMuxer.app/Contents/MacOS/AppleDecodeCheck'


# A small plan like the one classify_track makes for a 5.1 track, used by the tests that need no media.
def small_plan(coding='pcm'):
    return {'track': 1, 'layout': '5.1', 'scene': False, 'label': 'Test', 'sourceRate': 48000,
            'coding': {'codec': coding, 'encoder': 'pcm_s24le' if coding == 'pcm' else 'libopus', 'rate': 48000,
                       'lossless': coding == 'pcm'},
            'substreams': [{'channels': ['FL', 'FR'], 'pan': 'pan=stereo|c0=FL|c1=FR'},
                           {'channels': ['SL', 'SR'], 'pan': 'pan=stereo|c0=SL|c1=SR'},
                           {'channels': ['FC'], 'pan': 'pan=mono|c0=FC'}, {'channels': ['LFE'], 'pan': 'pan=mono|c0=LFE'}]}


# Loudness numbers as measure_loudness gives them.
LOUD = {'stereo': {'integrated': -20.0, 'sample_peak': -6.0, 'true_peak': -6.0},
        'native': {'integrated': -20.0, 'sample_peak': -6.0, 'true_peak': -6.0}}


# The rules that need no media file.
class RuleTests(unittest.TestCase):
    # Scenario: the "with movie" command maps the movie's own tracks first, copies them, moves the IAMF numbers past them, sets
    # the codecs per stream and never makes an IAMF stream the default. A wrong number here would put sound in the wrong group.
    def test_with_movie_command_moves_the_numbers_past_the_movie(self):
        command = iamf_create.build_command('ffmpeg', 'in.mkv', small_plan(), 'out.mp4', LOUD, movie_tracks=[0, 1, 2])
        text = ' '.join(command)
        self.assertIn('-map 0:0 -map 0:1 -map 0:2 -map [s0] -map [s1] -map [s2] -map [s3]', text)
        self.assertIn('st=3:st=4:st=5:st=6', text)
        self.assertIn('-streamid 3:0 -streamid 4:1 -streamid 5:2 -streamid 6:3', text)
        self.assertIn('-c copy', text)
        self.assertIn('-c:3 pcm_s24le', text)
        self.assertIn('-disposition:6 0', text)
        self.assertNotIn('-c:a ', text)
        # The movie's tracks are copied before the IAMF codecs are set.
        self.assertLess(command.index('copy'), command.index('-c:3'))

    # Scenario: Opus gets its bit rate per output position in the with-movie form.
    def test_with_movie_opus_rates_by_position(self):
        command = iamf_create.build_command('ffmpeg', 'in.mkv', small_plan('opus'), 'out.mp4', LOUD, movie_tracks=[0, 1])
        text = ' '.join(command)
        self.assertIn('-b:2 104k', text)
        self.assertIn('-b:4 52k', text)
        # True variable bit rate on each IAMF output stream (D-385).
        self.assertIn('-vbr:2 on', text)

    # Scenario: with no movie tracks the command is the plain IAMF-only form it always was (audio-relative codec options).
    def test_plain_form_is_unchanged(self):
        text = ' '.join(iamf_create.build_command('ffmpeg', 'in.mkv', small_plan('opus'), 'out.mp4', LOUD))
        self.assertIn('-map [s0] -map [s1] -map [s2] -map [s3] -c:a libopus -vbr on -b:a:0 104k', text)
        self.assertIn('st=0:st=1:st=2:st=3', text)
        self.assertNotIn('-c copy', text)
        self.assertNotIn('-disposition', text)

    # Scenario: the temporary copy for the reference decoder maps only the IAMF streams, copies them and writes the groups again
    # from number 0.
    def test_extract_command_copies_only_the_iamf_streams(self):
        text = ' '.join(iamf_create.extract_command('ffmpeg', 'movie.mp4', small_plan(), None, 3, 'tmp.mp4'))
        self.assertIn('-map 0:3 -map 0:4 -map 0:5 -map 0:6 -c copy', text)
        self.assertIn('st=0:st=1:st=2:st=3', text)
        self.assertIn('-streamid 0:0 -streamid 1:1', text)
        self.assertNotIn('-map 0:0', text)

    # A probe of a movie as FFmpeg lists it: video, two normal sound tracks, then four IAMF sound streams in the groups.
    @staticmethod
    def probe(default_on=None, extra_audio=False, first=3, count=4):
        streams = [{'index': 0, 'codec_type': 'video'}, {'index': 1, 'codec_type': 'audio', 'disposition': {'default': 1}},
                   {'index': 2, 'codec_type': 'audio', 'disposition': {'default': 0}}]
        grouped = []
        for number in range(first, first + count):
            channels = 2 if number - first < 2 else 1
            entry = {'index': number, 'codec_type': 'audio', 'channels': channels,
                     'disposition': {'default': 1 if number == default_on else 0}}
            streams.append(entry)
            grouped.append(entry)
        if extra_audio:
            streams.append({'index': first + count, 'codec_type': 'audio', 'disposition': {'default': 0}})
        layer = iamf_create.layer_text('5.1')
        return {'streams': streams, 'stream_groups': [
            {'type': 'IAMF Audio Element', 'streams': grouped, 'components': [{'layer': layer}]},
            {'type': 'IAMF Mix Presentation', 'streams': grouped}]}

    # Scenario: the structure check takes the first IAMF number and refuses a wrong one, a default flag on an IAMF stream, and an
    # ordinary sound track after the IAMF sound.
    def test_structure_check_knows_where_the_iamf_sound_sits(self):
        plan = small_plan()
        self.assertEqual(iamf_create.structure_problems(self.probe(), plan, 3), [])
        self.assertTrue(iamf_create.structure_problems(self.probe(), plan, 0))
        self.assertTrue(iamf_create.structure_problems(self.probe(), plan, 1))
        self.assertIn('default', ' '.join(iamf_create.structure_problems(self.probe(default_on=4), plan, 3)))
        self.assertIn('after the IAMF', ' '.join(iamf_create.structure_problems(self.probe(extra_audio=True), plan, 3)))

    # Scenario: verify_file hashes the right streams: the finished file's stream is first + number, for both the exact and the
    # compared form, and the decoder is run on a temporary copy that is deleted afterwards.
    def test_verify_file_uses_the_offset_and_a_temporary_copy(self):
        plan = small_plan()
        hashed = []

        def fake_hash(ffmpeg, inputs, mapping, audio_filter=None):
            hashed.append((inputs[-1], mapping))
            return 'same'
        seen = {}

        def fake_check(decoder, finished, plan_, ffmpeg, source, seconds):
            seen['finished'] = Path(finished)
            seen['existed'] = Path(finished).is_file()
            return []

        def fake_extract(ffmpeg, finished, plan_, loudness, first, destination):
            return ['/usr/bin/touch', str(destination)]
        with tempfile.TemporaryDirectory() as folder:
            movie = Path(folder, 'movie.mp4')
            movie.write_bytes(b'x')
            with mock.patch.object(iamf_create, 'read_file', return_value=self.probe()), \
                    mock.patch.object(iamf_create, 'decoded_hash', fake_hash), \
                    mock.patch.object(iamf_create, 'extract_command', fake_extract):
                verdict = iamf_create.verify_file('ffmpeg', 'ffprobe', 'src.mkv', movie, plan, '/decoder', fake_check, first=3)
            self.assertTrue(verdict['ok'], verdict)
            finished_maps = [mapping for path, mapping in hashed if path == str(movie)]
            self.assertEqual(finished_maps, ['0:3', '0:4', '0:5', '0:6'])
            self.assertTrue(seen['existed'])
            self.assertNotEqual(seen['finished'], movie)
            self.assertFalse(seen['finished'].exists(), 'the temporary copy must be deleted')
            self.assertEqual([p.name for p in Path(folder).iterdir()], ['movie.mp4'])

    # Scenario (#502): MEEDYA_IAMFDEC is honoured by source-folder runs and tests only. Inside the app it is ignored, so a stray
    # environment variable can never replace the bundled checker.
    def test_decoder_override_is_for_tests_only(self):
        environment = {iamf_create.REFERENCE_ENVIRONMENT: '/bin/ls'}
        self.assertEqual(iamf_create.reference_decoder(environment, ()), '/bin/ls')
        with mock.patch.object(iamf_create, 'inside_app', return_value=True):
            self.assertIsNone(iamf_create.reference_decoder(environment, ()))
        self.assertFalse(iamf_create.inside_app(), 'the tests run from the source folder, not from inside an app')

    # Scenario: the worker never reads the override anywhere else.
    def test_worker_does_not_read_the_override_itself(self):
        self.assertNotIn('MEEDYA_IAMFDEC', (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8'))


# The real job through the worker.
@unittest.skipUnless(READY, 'FFmpeg with the IAMF writer and libopus is needed')
class MovieJobTests(unittest.TestCase):
    # A 2-second MKV with H.264 video, a 5.1 AC-3 track and a stereo AAC track.
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        inputs, labels = [], ''
        for number in range(6):
            inputs += ['-f', 'lavfi', '-i', f'sine=f={200 + number * 100}:d=2:r=48000']
            labels += f'[{number + 1}]'
        cls.source = cls.folder / 'movie.mkv'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=2', *inputs,
                        '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000',
                        '-filter_complex', f'{labels}join=inputs=6:channel_layout=5.1[a]', '-map', '0:v', '-map', '[a]',
                        '-map', '7:a', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a:0', 'ac3', '-c:a:1', 'aac',
                        '-ac:a:1', '2', str(cls.source)], check=True)
        cls.original = cls.source.read_bytes()

    # The main job as the app sends it, with the in-movie option added.
    def job(self, name, **changes):
        base = {'source': str(self.source), 'destination': str(self.folder / name), 'subtitles': True, 'aac': False,
                'titles': '', 'package': False, 'overwrite': False, 'audio_changes': False, 'lookup': False,
                'trickplay': False, 'catalog_artwork': False, 'cea_formats': [], 'hdr_streams': []}
        return dict(base, **changes)

    # Runs a job through run_native_job; without a real reference decoder a stand-in is used as the checker and its decoder step
    # passes, so the other checks are still tried. Returns (exit code or None, printed text).
    def run_job(self, job, checker=True):
        out = io.StringIO()
        code = None
        real_checked, real_problems = iamf_create.checked_decoder, iamf_create.reference_problems
        stand_in = '/stand-in/iamfdec'
        patches = []
        if checker and not real_checked():
            patches = [mock.patch.object(iamf_create, 'checked_decoder', lambda *a, **k: real_checked(*a, **k) or stand_in),
                       mock.patch.object(iamf_create, 'reference_problems',
                                         lambda decoder, *a, **k: [] if decoder == stand_in else real_problems(decoder, *a, **k))]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(out))
            try:
                worker.run_native_job(job, batch=True)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()

    # ffprobe of a finished file: the streams and the stream groups.
    @staticmethod
    def read(path):
        done = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_stream_groups', '-of', 'json', str(path)],
                              capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    # Scenario: the in-movie job writes ONE new MP4: the picture and both normal sound tracks first (the 5.1 one still the
    # default), the four IAMF streams last and never the default, both IAMF groups present, checked by the real read-back, the
    # reference decoder where one is present, and the original byte for byte unchanged.
    def test_job_writes_the_movie_with_iamf_last_and_not_default(self):
        target = self.folder / 'with_iamf.mp4'
        code, text = self.run_job(self.job('with_iamf.mp4', iamfInMovie={'agreed': True}))
        self.assertIsNone(code, text[-1500:])
        movie = self.read(target)
        kinds = [(s['index'], s['codec_type'], s['codec_name']) for s in movie['streams']]
        self.assertEqual(kinds[:3], [(0, 'video', 'h264'), (1, 'audio', 'ac3'), (2, 'audio', 'aac')])
        self.assertEqual([k[2] for k in kinds[3:]], ['opus'] * 4)
        defaults = {s['index']: s['disposition']['default'] for s in movie['streams']}
        self.assertEqual(defaults[1], 1)
        self.assertEqual([defaults[number] for number in (3, 4, 5, 6)], [0, 0, 0, 0])
        types = sorted(group['type'] for group in movie['stream_groups'])
        self.assertEqual(types, ['IAMF Audio Element', 'IAMF Mix Presentation'])
        element = [g for g in movie['stream_groups'] if 'Element' in g['type']][0]
        self.assertEqual([s['index'] for s in element['streams']], [3, 4, 5, 6])
        self.assertIn('IAMF: checked', text)
        self.assertIn('never the default', text)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: with the real reference decoder (MEEDYA_IAMFDEC) the same job is checked by it on a temporary IAMF-only copy, and
    # nothing of that copy is left behind.
    @unittest.skipUnless(iamf_create.checked_decoder(), 'MEEDYA_IAMFDEC does not name a usable reference IAMF decoder')
    def test_job_is_checked_with_the_real_decoder(self):
        code, text = self.run_job(self.job('real_decoder.mp4', iamfInMovie={'agreed': True}))
        self.assertIsNone(code, text[-1500:])
        self.assertIn('reference IAMF decoder', text)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: the rest of the movie is as it would be without the IAMF sound: the same normal tracks, and Apple's own decoder
    # reads the same pictures from both files. afinfo (Apple's audio file reader) opens the movie and lists the normal sound
    # first. The IAMF track does not stop macOS from reading the movie.
    @unittest.skipUnless(os.path.isfile(APPLE_CHECK) and shutil.which('afinfo'), 'the Apple decode check is not installed')
    def test_apple_still_reads_the_picture_and_the_normal_sound(self):
        code, text = self.run_job(self.job('plain.mp4'))
        self.assertIsNone(code, text[-1500:])
        code, text = self.run_job(self.job('inside.mp4', iamfInMovie={'agreed': True}))
        self.assertIsNone(code, text[-1500:])
        pictures = {}
        for name in ('plain.mp4', 'inside.mp4'):
            done = subprocess.run([APPLE_CHECK, str(self.folder / name), '0', '3'], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            pictures[name] = done.stdout.split()
            self.assertEqual(len(pictures[name]), 6)
        self.assertEqual(pictures['plain.mp4'], pictures['inside.mp4'])
        info = subprocess.run(['afinfo', str(self.folder / 'inside.mp4')], capture_output=True, text=True).stdout
        self.assertIn('ac-3', info)
        plain = self.read(self.folder / 'plain.mp4')
        inside = self.read(self.folder / 'inside.mp4')
        self.assertEqual([(s['codec_name'], s['disposition']['default']) for s in plain['streams']],
                         [(s['codec_name'], s['disposition']['default']) for s in inside['streams'][:3]])

    # Scenario: a loss that was not agreed to is refused, and nothing is saved.
    def test_loss_not_agreed_saves_nothing(self):
        target = self.folder / 'not_agreed.mp4'
        code, text = self.run_job(self.job('not_agreed.mp4', iamfInMovie={}))
        self.assertEqual(code, 1)
        self.assertIn('not agreed', text)
        self.assertFalse(target.exists())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: MKV and MOV outputs are refused plainly before anything is written (they lose the IAMF structure).
    def test_mkv_and_mov_are_refused(self):
        for extension in ('.mkv', '.mov'):
            with self.subTest(extension=extension):
                target = self.folder / f'refused{extension}'
                code, text = self.run_job(self.job(f'refused{extension}', iamfInMovie={'agreed': True}))
                self.assertEqual(code, 1)
                self.assertIn('can only go inside an MP4', text)
                self.assertFalse(target.exists())

    # Scenario: a failed IAMF check must not throw the movie away (b85 fix): the normal MP4 is still published, WITHOUT any IAMF
    # stream or group, the Run Log says so plainly, and no working file is left.
    def test_failed_check_still_publishes_the_movie_without_iamf(self):
        target = self.folder / 'failed.mp4'
        with mock.patch.object(iamf_create, 'verify_file', return_value={'ok': False, 'problems': ['FL and FR read back differently'],
                                                                         'method': 'x', 'lines': []}):
            code, text = self.run_job(self.job('failed.mp4', iamfInMovie={'agreed': True}))
        self.assertIsNone(code, text[-1500:])
        self.assertIn('IAMF sound not added: FL and FR read back differently. Making the normal MP4 without the IAMF sound', text)
        self.assertTrue(target.exists())
        movie = self.read(target)
        self.assertEqual([s['codec_name'] for s in movie['streams']], ['h264', 'ac3', 'aac'])
        self.assertEqual(movie.get('stream_groups', []), [])
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: a movie WITH CHAPTERS now gets the IAMF sound inside it too (D-397, which replaces the build 84 refusal of D-396
    # point 2): FFmpeg writes the IAMF without chapters and our own chapter writer adds them. More cases are in test_b85_iamf_with_chapters.
    def test_a_movie_with_chapters_keeps_them_beside_the_iamf_sound(self):
        meta = self.folder / 'chapters.txt'
        meta.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=One\n'
                        '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=Two\n')
        chaptered = self.folder / 'chaptered.mkv'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(self.source), '-i', str(meta), '-map', '0', '-map_chapters', '1',
                        '-c', 'copy', str(chaptered)], check=True)
        target = self.folder / 'chaptered_out.mp4'
        job = self.job('chaptered_out.mp4', iamfInMovie={'agreed': True})
        job['source'] = str(chaptered)
        code, text = self.run_job(job)
        self.assertIsNone(code, text[-1500:])
        self.assertNotIn('IAMF sound not added', text)
        self.assertIn('IAMF: checked', text)
        movie = self.read(target)
        self.assertEqual([c['tags']['title'] for c in worker.probe(target)['chapters']], ['One', 'Two'])
        self.assertEqual(sorted(g['type'] for g in movie['stream_groups']), ['IAMF Audio Element', 'IAMF Mix Presentation'])
        self.assertEqual([s['codec_name'] for s in movie['streams'] if s['codec_type'] == 'audio'], ['ac3', 'aac'] + ['opus'] * 4)

    # Scenario: a job without the key is exactly the ordinary remux: no IAMF stream, no group.
    def test_without_the_key_nothing_changes(self):
        code, text = self.run_job(self.job('ordinary.mp4'))
        self.assertIsNone(code, text[-1500:])
        movie = self.read(self.folder / 'ordinary.mp4')
        self.assertEqual(len(movie['streams']), 3)
        self.assertEqual(movie.get('stream_groups', []), [])
        self.assertNotIn('IAMF', text)


# The app's rules, read from the source (the window itself was not opened).
class AppRuleTests(unittest.TestCase):
    APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
    RULES = (ROOT / 'src' / 'apple' / 'OptionApplicability.swift').read_text(encoding='utf-8')

    # The text of one function or block of the app, from its first line to the next line indented the same or less.
    @staticmethod
    def block(text, start):
        lines = text.splitlines()
        begin = next(number for number, line in enumerate(lines) if start in line)
        indent = len(lines[begin]) - len(lines[begin].lstrip())
        end = begin + 1
        while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > indent):
            end += 1
        return '\n'.join(lines[begin:end + 1])

    # Scenario: the tick box exists once, in the video options, off by default, with the plain wording, beside the separate copy
    # option, which is still there too.
    def test_tick_box_is_off_by_default_and_beside_the_separate_copy(self):
        self.assertIn('    var iamfInMovie = false\n', self.APP)
        self.assertIn('var iamfInMovie = false // default off', self.RULES)
        label = 'option("Put the Eclipsa Audio (IAMF) sound inside the movie as an extra track", \\.iamfInMovie, .iamfInMovie,'
        self.assertEqual(self.APP.count(label), 1)
        self.assertIn('option("Also make an Eclipsa Audio (IAMF) copy", \\.iamf, .iamf,', self.APP)
        self.assertLess(self.APP.index('option("Also make an Eclipsa Audio (IAMF) copy", \\.iamf, .iamf,', self.APP.index(label) - 4000),
                        self.APP.index(label))

    # Scenario: the rule greys the tick box for MKV and MOV with a plain reason, and only the rule decides what is sent.
    def test_rules_grey_it_for_everything_but_mp4(self):
        rule = self.block(self.RULES, 'case .iamfInMovie:')
        self.assertIn('choice.format != "MP4"', rule)
        self.assertIn('iamfInMovieMP4Only', rule)
        self.assertIn('applicability(of: .iamf,', rule)
        self.assertIn('gate(.iamfInMovie, \\.iamfInMovie)', self.RULES)
        self.assertIn('if !sent.iamfInMovie { copy.iamfInMovie = false }', self.APP)
        self.assertIn('iamfInMovie: iamfInMovie,', self.APP)

    # Scenario: a movie with the IAMF sound inside is always a new file: the original is never replaced or moved to the Trash.
    def test_the_original_is_never_replaced_or_trashed(self):
        found = self.block(self.APP, '// A movie with the IAMF sound inside is a new file too')
        prepare = self.APP[self.APP.index('A movie with the IAMF sound inside is a new file too'):][:400]
        self.assertIn('selected.overwrite = false', prepare)
        self.assertIn('selected.trashSourceAfterExport = false', prepare)
        self.assertTrue(found)
        # The planned name, the row's warning and the job all use the one shared rule (the real check of it is in
        # tests/option_rules_check.swift: MP4 in, sound inside the movie ticked, Replace on => a new file, not a replacement).
        self.assertIn('OptionRules.replacesInPlace(', self.APP)
        self.assertEqual(self.APP.count('OptionRules.inMovieApplies('), 3)

    # Scenario: the main job carries the key only for a ticked option with a plan that is going ahead, agreed only for a loss,
    # and the separate copy is still queued only when ITS box is ticked.
    def test_job_carries_the_key_and_the_separate_copy_stays_separate(self):
        self.assertIn('let iamfInMovie: IAMFJobOptions?', self.APP)
        # The job's IAMF argument is the shared helper's answer for this file. The argument is no longer the last one
        # (the chapter pictures choice follows it since build 84), so the text after it may be a comma or the closing bracket.
        self.assertRegex(self.APP, r'iamfInMovie: iamfMovieOptions\(selected: selected, plan: iamfCopies\[source\]\)[,)]')
        options = self.block(self.APP, 'private func iamfMovieOptions(')
        self.assertIn('guard selected.iamfInMovie', options)
        self.assertIn('agreed: plan.needsAgreement ? true : nil', options)
        self.assertIn('if selected.iamf { separateIAMF.insert(source) }', self.APP)
        self.assertIn('guard separateIAMF.contains(main.source), let plan = iamfCopies[main.source]', self.APP)
        wanted = self.block(self.APP, 'private func iamfPlanWanted(')
        self.assertIn('.iamfInMovie', wanted)
        self.assertIn('.iamf,', wanted)

    # Scenario (#502): a change of the Eclipsa Audio settings after a file was checked makes the app check the file again and
    # queue nothing, so a plan that is no longer true is never agreed to or refused at run time.
    def test_a_settings_change_means_a_new_plan_before_queueing(self):
        self.assertIn('result.iamfSettings = iamfEnvironment', self.APP)
        prepare = self.block(self.APP, 'private func prepareJobs(')
        self.assertIn('iamfSettingsAreStale(for: $0)', prepare)
        self.assertIn('inspect(staleIAMF)', prepare)
        self.assertLess(prepare.index('iamfSettingsAreStale'), prepare.index('approveDetailLoss(ready)'))
        stale = self.block(self.APP, 'private func iamfSettingsAreStale(')
        self.assertIn('stamp != AudioSettings.iamfEnvironment', stale)

    # Scenario: the app never sends the test override to the worker (it is for tests only, and is ignored inside the app anyway).
    def test_the_app_never_sets_the_decoder_override(self):
        self.assertNotIn('MEEDYA_IAMFDEC', self.APP)


if __name__ == '__main__':
    unittest.main()
