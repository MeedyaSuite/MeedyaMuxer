#!/usr/bin/env python3
"""Lossless copies of the versions inside a Dolby TrueHD track: planning, writing and checking (#812, D-644)."""
import io
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

import remux_helper as helper
import stored_versions as tv
from swift_source import app_source
from test_truehd_versions import FRONT, make

BOTH = {'5.1': {'layout': '5.1(side)', 'channels': 6, 'matrix': None},
        'stereo': {'layout': 'stereo', 'channels': 2, 'matrix': None}}


def track(index, channels=8, layout='7.1', codec='truehd', language='eng', atmos=True, **more):
    return dict({'index': index, 'codec_type': 'audio', 'codec_name': codec, 'channels': channels,
                 'channel_layout': layout, 'sample_rate': '48000', 'bits_per_raw_sample': '24',
                 'profile': 'Dolby TrueHD + Dolby Atmos' if atmos else 'TrueHD', 'tags': {'language': language},
                 'disposition': {}, 'duration': '100'}, **more)


def movie(*tracks):
    return {'streams': list(tracks), 'format': {'filename': '/films/example.mkv', 'duration': '100', 'tags': {}}}


class PlanTests(unittest.TestCase):
    def plan(self, film, versions=None, wanted=('alac',), extension='.mkv', facts=BOTH):
        extra = {} if versions is None else {'versions': versions}
        with mock.patch.object(helper, 'stored_versions_of', return_value=facts):
            return helper.plan_lossless_companions(film, set(wanted), extension, helper.DEFAULT_SPEAKER_FALLBACK, lambda text: None,
                                                   choose=True, **extra)

    def titles(self, plan):
        return [item['title'] for outcome in plan['outcomes'] for item in outcome['adds']]

    def test_the_default_plan_is_the_full_copy_only(self):
        default = self.plan(movie(track(0)))
        self.assertEqual(default, self.plan(movie(track(0)), ('fullest',)))
        # The default speaker setting adds FLAC beside the 7.1 wide ALAC, as before.
        self.assertEqual(set(default['targets']), {(0, 'alac'), (0, 'flac')})
        self.assertEqual(default['versions'], {})

    def test_every_ticked_version_is_planned_in_every_wanted_format(self):
        plan = self.plan(movie(track(0)), ('fullest', '5.1', 'stereo'), wanted=('alac', 'flac'))
        self.assertEqual(plan['versions'], {(0, 'alac'): ['5.1', 'stereo'], (0, 'flac'): ['5.1', 'stereo']})
        self.assertEqual(plan['targets'][(0, 'alac', '5.1')]['layout'], '5.1')
        self.assertEqual(plan['targets'][(0, 'flac', '5.1')]['layout'], '5.1(side)')
        self.assertEqual(plan['targets'][(0, 'alac', 'stereo')]['channels'], 2)
        self.assertEqual(plan['targets'][(0, 'alac', 'stereo')]['version'], 'stereo')
        self.assertIn((0, 'alac'), plan['targets'])
        self.assertEqual([item.get('version') for item in plan['outcomes'][0]['adds']],
                         [None, None, '5.1', 'stereo', '5.1', 'stereo'])

    def test_without_fullest_only_truehd_full_copies_are_left_out(self):
        film = movie(track(0), track(1, codec='flac', language='fre', atmos=False))
        plan = self.plan(film, ('stereo',))
        self.assertEqual(plan['alac'], {1})
        self.assertEqual(plan['versions'], {(0, 'alac'): ['stereo']})

    def test_a_mix_down_of_truehd_says_the_disc_version_may_be_used(self):
        film = movie(track(0, channels=6, layout='5.1(side)'), track(1))
        with mock.patch.object(helper, 'lossless_encoder_layouts', return_value=frozenset({'stereo'})):
            plan = helper.plan_lossless_companions(film, {'alac'}, '.mkv', 'alac-downmix', lambda text: None,
                                                   choose=True)
        # The source is the track with the most channels.
        self.assertEqual(plan['alac'], {1})
        adds = [add for outcome in plan['outcomes'] for add in outcome['adds']]
        self.assertIn(helper.OWN_VERSION_NOTE, adds[0]['changes'])
        self.assertNotIn(helper.OWN_VERSION_NOTE, plan['targets'][(1, 'alac')]['changes'])

    def test_titles(self):
        plan = self.plan(movie(track(0)), ('5.1', 'stereo'))
        self.assertEqual(self.titles(plan), ["English · ALAC 5.1 · TrueHD track's own 5.1, no Atmos",
                                             "English · ALAC Stereo · TrueHD track's own stereo, no Atmos"])
        marked = {'stereo': {'layout': 'stereo', 'channels': 2, 'matrix': 'Dolby Surround'}}
        commentary = track(0, atmos=False, disposition={'comment': 1})
        plan = self.plan(movie(commentary), ('stereo',), facts=marked)
        self.assertEqual(self.titles(plan),
                         ["English · ALAC Stereo · TrueHD track's own stereo · Dolby Surround · Commentary"])

    def test_one_truehd_track_per_language_and_role_the_widest(self):
        film = movie(track(0, channels=6, layout='5.1(side)'), track(1), track(2, language='fre'))
        plan = self.plan(film, ('stereo',))
        self.assertEqual(sorted(plan['versions']), [(1, 'alac'), (2, 'alac')])

    def test_a_version_the_track_lacks_is_said(self):
        plan = self.plan(movie(track(0)), ('5.1',), facts={})
        self.assertEqual(plan['versions'], {})
        self.assertIn('Track 1 has no 5.1 version inside it.',
                      [item['reason'] for item in plan['outcomes'][0]['skipped']])

    def test_a_second_run_adds_nothing(self):
        copy = track(1, channels=2, layout='stereo', codec='alac', atmos=False)
        plan = self.plan(movie(track(0), copy), ('stereo',))
        self.assertEqual(plan['versions'], {})

    def test_mov_gives_alac_only(self):
        plan = self.plan(movie(track(0)), ('stereo',), wanted=('alac', 'flac'), extension='.mov')
        self.assertEqual(plan['versions'], {(0, 'alac'): ['stereo']})

    def test_an_auro_track_gives_no_version(self):
        with mock.patch.object(helper, 'holds_auro', return_value=True):
            plan = self.plan(movie(track(0)), ('stereo',))
        self.assertEqual(plan['versions'], {})
        self.assertTrue(any('Auro-3D' in item['reason'] for item in plan['outcomes'][0]['skipped']))

    def test_the_job_choice_is_checked(self):
        self.assertEqual(helper.truehd_versions_choice(None), ('fullest',))
        self.assertEqual(helper.truehd_versions_choice(['stereo', 'fullest']), ('fullest', 'stereo'))
        for wrong in ([], ['7.1'], 'stereo', ['stereo', 3]):
            with self.assertRaises(ValueError):
                helper.truehd_versions_choice(wrong)


class AskAnswerTests(unittest.TestCase):
    """The answer to "Ask for each file" is applied before the options are judged (#812, review finding S3): judged first,
    ALAC and FLAC were switched off when the fullest copy alone would add nothing, and the ticked versions were never made."""

    def test_the_answer_comes_before_the_options_are_judged(self):
        app = app_source()
        applied = app.index('selected.truehdVersions = TrueHDVersions.stored(answer)')
        self.assertLess(applied, app.index('selected = selected.effective(for: info, trimmed: trimmed)'))
        self.assertIn('truehd_versions: selected.effectiveTrueHDVersions', app)
        self.assertIn('no lossless copy can be made of the versions you ticked', app)


class RemuxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        sound = cls.root / 'sound.mka'
        make(sound)
        (cls.root / 's.srt').write_text('1\n00:00:00,100 --> 00:00:01,000\nHello\n')
        (cls.root / 'c.txt').write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=One\n')
        cls.source = cls.root / 'source.mkv'
        subprocess.run([helper.tool('ffmpeg'), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'color=size=160x120:rate=25:duration=2', '-i', str(sound), '-i', str(cls.root / 's.srt'),
                        '-i', str(cls.root / 'c.txt'), '-map', '0:v', '-map', '1:a', '-map', '2:s',
                        '-map_chapters', '3', '-c:v', 'mpeg4', '-c:a', 'copy', '-c:s', 'srt',
                        '-metadata:s:a:0', 'language=eng', '-disposition:a:0', 'default', str(cls.source)], check=True)

    def run_remux(self, name, codecs=('alac',)):
        movie_facts = helper.probe(self.source)
        plan = helper.plan_lossless_companions(movie_facts, set(codecs), Path(name).suffix, helper.DEFAULT_SPEAKER_FALLBACK,
                                               lambda text: None, versions=('fullest', 'stereo'), choose=True)
        lines = []
        output = self.root / name
        helper.remux(self.source, output, lines.append, alac_tracks=plan['alac'], flac_tracks=plan['flac'],
                     lossless_versions=plan['versions'], speaker_fallback=helper.DEFAULT_SPEAKER_FALLBACK,
                     approved_audio_changes={key: target for key, target in plan['targets'].items()
                                             if target['changes']})
        return output, '\n'.join(lines)

    def decoded(self, path, index, version=None):
        options = tv.input_options(index, version) if version else ()
        return subprocess.run([helper.tool('ffmpeg'), '-v', 'error', *options, '-i', str(path), '-map', f'0:{index}',
                               '-c:a', 'pcm_s32le', '-f', 'hash', '-hash', 'sha256', '-'],
                              capture_output=True, text=True, check=True).stdout.strip()

    def check_copies(self, name, codecs=('alac',)):
        output, log = self.run_remux(name, codecs)
        probed = helper.probe(output)
        sound = [stream for stream in probed['streams'] if stream['codec_type'] == 'audio']
        self.assertEqual([s['codec_name'] for s in sound][0], 'truehd')
        self.assertEqual(sound[0]['disposition']['default'], 1)
        stereo = [s for s in sound if s['channels'] == 2]
        self.assertEqual(len(stereo), len(codecs))
        for stream in stereo:
            self.assertEqual(self.decoded(output, stream['index']), self.decoded(self.source, 1, 'stereo'))
            self.assertEqual(stream['disposition']['default'], 0)
            self.assertIn("TrueHD track's own stereo", stream['tags'].get('title') or stream['tags']['handler_name'])
        self.assertIn('Decoded samples match the track’s own stereo version', log)
        self.assertEqual(len(probed['chapters']), 1)
        self.assertEqual(sum(s['codec_type'] == 'subtitle' and s['codec_name'] != 'bin_data'
                             for s in probed['streams']), 1)
        return log

    def test_mkv_with_alac_and_flac(self):
        self.check_copies('out.mkv', ('alac', 'flac'))

    def test_mp4(self):
        self.check_copies('out.mp4')

    def test_mov_still_refuses_the_truehd_original(self):
        # FFmpeg cannot store TrueHD in MOV, so a remux that keeps the original is refused as before.
        with self.assertRaisesRegex(RuntimeError, 'TrueHD'):
            self.run_remux('out.mov')

    def test_a_decoder_giving_the_full_track_fails_the_job(self):
        facts = helper.probe(self.source)
        plan = helper.plan_lossless_companions(facts, {'alac'}, '.mkv', helper.DEFAULT_SPEAKER_FALLBACK, lambda text: None,
                                               versions=('stereo',), choose=True)
        # The decoder option goes missing: FFmpeg then returns the full track without complaint.
        with mock.patch.object(helper, 'stored_versions_of', return_value={'stereo': BOTH['stereo']}), \
                mock.patch.object(tv, 'input_options', lambda *a: ()):
            with self.assertRaises((ValueError, RuntimeError, subprocess.CalledProcessError)):
                helper.remux(self.source, self.root / 'wrong.mkv', lambda text: None, alac_tracks=set(),
                             lossless_versions=plan['versions'],
                             approved_audio_changes={key: target for key, target in plan['targets'].items()
                                                     if target['changes']})
        self.assertFalse((self.root / 'wrong.mkv').exists())

    def test_a_queued_job_makes_the_ticked_version_only(self):
        output = self.root / 'job.mkv'
        job = {'source': str(self.source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'lossless_codecs': ['alac'], 'truehd_versions': ['stereo']}
        printed = io.StringIO()
        with mock.patch('sys.stdout', printed), mock.patch('sys.stderr', printed), \
                mock.patch.object(helper, 'check_dependencies', return_value=True):
            helper.run_native_job(job, batch=True)
        sound = [s for s in helper.probe(output)['streams'] if s['codec_type'] == 'audio']
        self.assertEqual([(s['codec_name'], s['channels']) for s in sound], [('truehd', 6), ('alac', 2)],
                         printed.getvalue()[-2000:])

    def test_the_screen_plan_lists_the_versions(self):
        plans = helper.companion_plans(helper.probe(self.source), {})
        for container in ('MKV', 'MP4', 'MOV'):
            adds = [item for outcome in plans[container]['versions']['alac'] for item in outcome['adds']
                    if item.get('version')]
            self.assertEqual([item['version'] for item in adds], ['stereo'])

    def test_the_space_check_counts_every_copy(self):
        facts = helper.probe(self.source)
        plan = helper.plan_lossless_companions(facts, {'alac', 'flac'}, '.mkv', helper.DEFAULT_SPEAKER_FALLBACK, lambda text: None,
                                               versions=('fullest', 'stereo'), choose=True)
        sizes = [item['upToBytes'] for outcome in plan['outcomes'] for item in outcome['adds']]
        self.assertEqual(len(sizes), 4)
        self.assertTrue(all(sizes))


class OwnVersionTests(unittest.TestCase):
    """An ordinary mix down takes the TrueHD track's own version when that is not the worse choice (D-645)."""

    REAR = ('0.01*sin(2*PI*300*t)|0.01*sin(2*PI*400*t)|0.01*sin(2*PI*500*t)|0|'
            '0.5*sin(2*PI*600*t)|0.5*sin(2*PI*700*t)')

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        cls.front, cls.rear = cls.root / 'front.mkv', cls.root / 'rear.mkv'
        make(cls.front)
        make(cls.rear, expression=cls.REAR)

    def run_mix(self, source, name, style='plain', own=True, facts=None, codec='alac', measure=None):
        """A job whose encoder holds stereo only, so the 5.1 track has to be mixed down."""
        real_layouts, real_aac = helper.encoder_layouts, helper.selected_aac_encoder()
        lines = []
        output = self.root / name
        patches = [mock.patch.object(helper, 'current_downmix_style', return_value=style),
                   mock.patch.object(helper, 'encoder_layouts',
                                     side_effect=lambda c: {'stereo'} if c == 'alac' else real_layouts(c)),
                   mock.patch.object(helper, 'selected_aac_encoder',
                                     return_value=(real_aac[0], real_aac[1], {'stereo'}))]
        if facts:
            patches.append(mock.patch.object(helper, 'stored_versions_of', return_value=facts))
        if measure:
            patches.append(mock.patch.object(tv, 'loudness', measure))
        for patch in patches:
            patch.start()
        try:
            stream = helper.probe(source)['streams'][0]
            target, reason = helper.companion_parameters(stream, codec, {'stereo'})
            self.assertIsNone(reason)
            extra = {'own_versions': True} if own else {}
            extra.update({'alac_tracks': {0}} if codec == 'alac' else {'aac_actions': {0: 'add'}})
            helper.remux(source, output, lines.append, approved_audio_changes={(0, codec): target}, **extra)
        finally:
            for patch in reversed(patches):
                patch.stop()
        return output, '\n'.join(lines)

    def decoded(self, path, index, version=None):
        return RemuxTests.decoded(self, path, index, version)

    def title(self, path):
        tags = helper.probe(path)['streams'][1]['tags']
        return tags.get('title') or tags['handler_name']

    def assert_own_mix(self, source, output):
        self.assertNotEqual(self.decoded(output, 1), self.decoded(source, 0, 'stereo'))
        self.assertIn('Downmix', self.title(output))

    def test_the_stored_version_is_used_when_it_is_not_quieter(self):
        output, log = self.run_mix(self.front, 'stored.mkv')
        self.assertEqual(self.decoded(output, 1), self.decoded(self.front, 0, 'stereo'))
        self.assertIn("using the disc’s own stereo", log)
        self.assertIn("TrueHD track's own stereo", self.title(output))
        self.assertNotIn('Downmix', self.title(output))

    def test_a_mix_that_is_the_ticked_version_is_made_once(self):
        real = helper.encoder_layouts
        with mock.patch.object(helper, 'current_downmix_style', return_value='plain'), \
                mock.patch.object(helper, 'encoder_layouts', side_effect=lambda c: {'stereo'} if c == 'alac' else real(c)):
            stream = helper.probe(self.front)['streams'][0]
            mixed, _ = helper.companion_parameters(stream, 'alac', {'stereo'})
            part = helper.version_track(stream, 'stereo', BOTH['stereo'])
            ticked = helper.version_target(helper.companion_parameters(part, 'alac', {'stereo'})[0], 'stereo', BOTH['stereo'])
            lines = []
            output = self.root / 'once.mkv'
            approved = {(0, 'alac'): mixed}
            if ticked['changes']:
                approved[(0, 'alac', 'stereo')] = ticked
            helper.remux(self.front, output, lines.append, alac_tracks={0}, lossless_versions={(0, 'alac'): ['stereo']},
                         approved_audio_changes=approved, own_versions=True)
        self.assertEqual([s['codec_name'] for s in helper.probe(output)['streams']], ['truehd', 'alac'])
        self.assertIn('made once', '\n'.join(lines))

    def test_a_quieter_stored_version_gives_our_own_mix(self):
        output, log = self.run_mix(self.rear, 'quieter.mkv')
        self.assert_own_mix(self.rear, output)
        self.assertIn('LU quieter than a mix made here', log)

    def test_the_surround_choice_needs_the_mark_and_measures_nothing(self):
        measure = mock.Mock(side_effect=AssertionError('measured'))
        output, log = self.run_mix(self.front, 'surround.mkv', style='surround', measure=measure)
        self.assert_own_mix(self.front, output)
        self.assertIn('does not say it has Dolby Surround encoding', log)

    def test_a_stated_mark_lets_the_surround_choice_use_the_stored_version(self):
        facts = {'stereo': {'layout': 'stereo', 'channels': 2, 'matrix': 'Dolby Surround'}}
        output, _ = self.run_mix(self.front, 'marked.mkv', style='surround', facts=facts)
        self.assertEqual(self.decoded(output, 1), self.decoded(self.front, 0, 'stereo'))
        self.assertIn('Dolby Surround', self.title(output))

    def test_a_loudness_that_cannot_be_measured_gives_our_own_mix(self):
        output, log = self.run_mix(self.front, 'unmeasured.mkv', measure=lambda *a, **k: None)
        self.assert_own_mix(self.front, output)
        self.assertIn('could not be compared', log)

    def test_an_old_job_is_unchanged(self):
        output, log = self.run_mix(self.front, 'old.mkv', own=False)
        self.assert_own_mix(self.front, output)
        self.assertNotIn("disc’s own", log)

    def test_aac_takes_the_stored_version_too(self):
        output, log = self.run_mix(self.front, 'aac.mkv', codec='aac')
        self.assertIn("using the disc’s own stereo", log)
        self.assertIn("TrueHD track's own stereo", self.title(output))
        self.assertNotIn('Downmix', self.title(output))

    def test_a_queued_job_with_the_new_key_asks_for_the_stored_version(self):
        seen = []
        job = {'source': str(self.front), 'destination': str(self.root / 'queued.mkv'), 'subtitles': True,
               'aac': False, 'audio_changes': False, 'titles': []}
        for extra in ({'truehd_versions': ['fullest']}, {}):
            with mock.patch.object(helper, 'remux', side_effect=lambda *a, **k: seen.append(k.get('own_versions'))
                                   or 'done'), mock.patch.object(helper, 'check_dependencies', return_value=True), \
                    mock.patch('sys.stdout', io.StringIO()):
                helper.run_native_job(dict(job, **extra), batch=True)
        self.assertEqual(seen, [True, False])


class JoinOwnVersionTests(unittest.TestCase):
    """A join that mixes TrueHD down takes the track's own version for every such clip, or for none (D-645)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def clip(self, name, sound, codec, seconds, extra=()):
        path = self.folder / name
        subprocess.run([helper.tool('ffmpeg'), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                        f'testsrc=size=128x72:rate=25:d={seconds}', '-f', 'lavfi', '-i', sound, '-c:v', 'libx264', '-bf', '0',
                        '-pix_fmt', 'yuv420p', '-c:a', codec, *extra, str(path)], check=True)
        return path

    def film(self):
        return self.clip('film.mkv', 'aevalsrc=0.2*sin(2*PI*200*t)|0.2*sin(2*PI*250*t):c=stereo:s=48000:d=4', 'flac', 4,
                         ('-sample_fmt', 's32', '-bits_per_raw_sample', '24'))

    def truehd(self, name, expression=FRONT):
        return self.clip(name, f'aevalsrc={expression}:c=5.1(side):s=48000:d=2', 'truehd', 2,
                         ('-strict', 'experimental', '-sample_fmt', 's32p'))

    def join(self, clips, own=True):
        movies = [helper.join_probe(path) for path in clips]
        durations = [Fraction(movie['format']['duration']) for movie in movies]
        result = helper.check_join_clips(clips, movies, durations, 'mix-plain', '.mkv')
        option = next((o for o in result['options'] if o['reference'] == 0), None)
        self.assertIsNotNone(option, result['differences'])
        output = self.folder / 'joined.mkv'
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': [{} for _ in clips],
               'convertAudioTo': 0, 'speakers': 'mix-plain', 'acceptedLosses': [item['id'] for item in option['losses']]}
        if own:
            job['truehdOwnVersions'] = True
        with mock.patch.object(helper, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                mock.patch.object(helper, 'close_run_log'), \
                mock.patch.object(helper, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                mock.patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                helper.run_join_job(job)
            except SystemExit:
                raise AssertionError(printed.getvalue()[-3000:]) from None
        return output, printed.getvalue()

    def samples(self, path, version=None, start=0):
        options = tv.input_options(1, version) if version else ()
        return subprocess.run([helper.tool('ffmpeg'), '-v', 'error', *options, '-i', str(path), '-map', '0:1', '-af',
                               f'atrim=start_sample={start}', '-c:a', 'pcm_s24le', '-f', 's24le', '-'],
                              capture_output=True, check=True).stdout

    def test_the_stored_version_goes_into_the_join(self):
        clip = self.truehd('front.mkv')
        output, printed = self.join([self.film(), clip])
        self.assertIn('using the disc’s own stereo', printed)
        stored = self.samples(clip, 'stereo')
        self.assertTrue(self.samples(output, start=4 * 48000).startswith(stored[:48000 * 6]))

    def test_one_clip_that_fails_makes_every_clip_use_our_mix(self):
        rear = self.truehd('rear.mkv', OwnVersionTests.REAR)
        front = self.truehd('front.mkv')
        _, printed = self.join([self.film(), front, rear])
        self.assertNotIn('using the disc’s own', printed)
        self.assertEqual(printed.count('made our own stereo mix'), 1, printed[-3000:])

    def test_a_saved_join_without_the_key_is_unchanged(self):
        _, printed = self.join([self.film(), self.truehd('front.mkv')], own=False)
        self.assertNotIn('disc’s own stereo, because', printed)

    def test_a_surround_ex_film_always_takes_our_own_mix(self):
        target = {'index': 1, 'codec_name': 'eac3', 'channels': 6, 'channel_layout': '5.1(side)', 'sample_rate': '48000'}
        source = track(1, atmos=False)
        facts = {'5.1': BOTH['5.1']}
        for mark, expected in ((2, False), (1, True)):
            plans = [[(source, dict(target))]]
            with mock.patch.object(helper, 'stored_versions_of', return_value=facts), \
                    mock.patch.object(helper, 'join_track_settings', return_value={'dsurex_mode': mark}), \
                    mock.patch.object(helper, 'stored_version_decodes', return_value=True), \
                    mock.patch.object(tv, 'loudness', return_value=-20.0), mock.patch('sys.stdout', io.StringIO()):
                helper.join_use_own_versions([Path('a.mkv')], [movie(source)], plans, Path('film.mkv'), 'mix')
            self.assertEqual(plans[0][0][1].get('version') == '5.1', expected)


if __name__ == '__main__':
    unittest.main()
