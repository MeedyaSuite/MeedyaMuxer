#!/usr/bin/env python3
"""Which Dolby and DTS tracks hold a second version, and how each is decoded (#812, D-644, D-645).

DTS-HD Master Audio cannot be made with FFmpeg, so those cases are mocked. Set MEEDYA_DTSHD_SAMPLE to a real DTS-HD MA 7.1
file to run the one test that needs it.
"""
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import eac3_fixture
import remux_helper as helper
import stored_versions as sv


def ffmpeg(*arguments):
    return subprocess.run([helper.tool('ffmpeg'), '-v', 'error', '-y', *map(str, arguments)], check=True,
                          capture_output=True).stdout


def track(codec, channels, profile=''):
    return {'index': 0, 'codec_name': codec, 'channels': channels, 'profile': profile}


class TableTests(unittest.TestCase):
    def test_what_each_kind_of_track_can_hold(self):
        self.assertEqual(sv.names_for(track('truehd', 8)), ('5.1', 'stereo'))
        self.assertEqual(sv.names_for(track('truehd', 6)), ('stereo',))
        for profile in ('DTS-HD MA', 'DTS-HD MA + DTS:X'):
            self.assertEqual(sv.names_for(track('dts', 8, profile)), ('5.1',))
            self.assertEqual(sv.names_for(track('dts', 7, profile)), ('5.1',))
            self.assertEqual(sv.names_for(track('dts', 6, profile)), ())
        for profile in ('DTS', 'DTS-ES', 'DTS-HD HRA', 'DTS 96/24', 'DTS Express'):
            self.assertEqual(sv.names_for(track('dts', 8, profile)), ())
        self.assertEqual(sv.names_for(track('eac3', 8)), ('5.1',))
        self.assertEqual(sv.names_for(track('eac3', 6)), ())
        self.assertEqual(sv.names_for(track('ac3', 6)), ())
        self.assertEqual(sv.names_for(track('flac', 8)), ())

    def test_eac3_is_cut_to_its_core_and_the_others_ask_the_decoder(self):
        self.assertEqual(sv.input_options(2, '5.1(side)', 'eac3'), ('-bsf:2', 'eac3_core'))
        self.assertEqual(sv.input_options(2, '5.1(side)', 'dts'), ('-downmix:2', '5.1(side)'))
        self.assertEqual(sv.input_options(2, 'stereo'), ('-downmix:2', 'stereo'))

    def test_dts_says_none_for_no_encoding(self):
        report = 'chlayout:5.1(side) rate:48000\n  side data - matrix encoding: none\n'
        self.assertEqual(sv.parse_report(report), ('5.1(side)', None))


class ReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        cls.seven = cls.root / 'seven.mka'
        cls.core = eac3_fixture.make(cls.seven)

    def test_an_eac3_seven_one_track_holds_its_five_one(self):
        stream = helper.probe(self.seven)['streams'][0]
        self.assertEqual((stream['codec_name'], stream['channels']), ('eac3', 8))
        found = sv.read_versions(helper.tool('ffmpeg'), self.seven, 0, 8, 'eac3')
        self.assertEqual(found, {'5.1': {'layout': '5.1(side)', 'channels': 6, 'matrix': None}})

    def test_the_eac3_core_is_the_stored_five_one_byte_for_byte(self):
        copied = ffmpeg('-i', self.seven, '-map', '0:0', '-c', 'copy', '-bsf:a', 'eac3_core', '-f', 'eac3', '-')
        self.assertEqual(copied, self.core.read_bytes())

    def test_ac3_plain_dts_and_eac3_five_one_list_nothing(self):
        source = 'aevalsrc=0.1|0.1|0.1|0.1|0.1|0.1:c=5.1(side):s=48000:d=1'
        for name, codec, extra in (('a.ac3', 'ac3', ()), ('e.eac3', 'eac3', ()), ('d.dts', 'dca', ('-strict', '-2', '-b:a', '1509k'))):
            path = self.root / name
            ffmpeg('-f', 'lavfi', '-i', source, '-c:a', codec, *extra, path)
            stream = helper.probe(path)['streams'][0]
            self.assertEqual(sv.read_versions(helper.tool('ffmpeg'), path, 0, stream['channels'], stream['codec_name'],
                                              stream.get('profile') or ''), {}, name)

    def test_sound_over_full_scale_survives_the_lossy_guard(self):
        loud = self.root / 'loud.wav'
        ffmpeg('-f', 'lavfi', '-i', 'aevalsrc=3*sin(2*PI*300*t):c=mono:s=48000:d=1', '-c:a', 'pcm_f32le', loud)
        out = ffmpeg('-noauto_conversion_filters', '-i', loud, '-af', sv.guard_filter('mono', floating=True),
                     '-c:a', 'pcm_f32le', '-f', 'wav', '-')
        peak = self.root / 'out.wav'
        peak.write_bytes(out)
        report = subprocess.run([helper.tool('ffmpeg'), '-i', str(peak), '-af', 'astats', '-f', 'null', '-'],
                                capture_output=True, text=True).stderr
        self.assertRegex(report, r'Peak level dB: 9\.')


class BackSpeakerTests(unittest.TestCase):
    """A DTS 5.1 stored without the back speakers folded in must not be used."""

    def check(self, sides, quiet):
        with mock.patch.object(sv, '_side_hash', side_effect=sides), mock.patch.object(sv, '_backs_silent', return_value=quiet):
            return sv.complete('ffmpeg', 'film.mkv', 0)

    def test_folded_back_speakers_differ_from_the_side_pair_of_the_seven_one(self):
        self.assertTrue(self.check(['aa', 'bb'], False))

    def test_identical_side_pair_with_sound_in_the_back_is_refused(self):
        self.assertFalse(self.check(['aa', 'aa'], False))

    def test_identical_side_pair_with_silent_backs_loses_nothing(self):
        self.assertTrue(self.check(['aa', 'aa'], True))

    def test_a_track_that_cannot_be_read_is_refused(self):
        self.assertFalse(self.check([None, 'aa'], False))

    def test_the_real_passes_read_a_seven_one_file(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, backs, expected in (('loud.wav', '0.2*sin(2*PI*800*t)|0.2*sin(2*PI*900*t)', False),
                                      ('quiet.wav', '0|0', True)):
            path = Path(folder.name) / name
            ffmpeg('-f', 'lavfi', '-i', f'aevalsrc=0.1|0.1|0.1|0|{backs}|0.3*sin(2*PI*600*t)|0.3*sin(2*PI*700*t):c=7.1:s=48000:d=1',
                   '-c:a', 'pcm_s24le', path)
            # The "5.1" decode is the file itself here, so the side pairs match and only the back speakers decide.
            with mock.patch.object(sv, 'input_options', lambda *a, **k: ()):
                self.assertEqual(sv.complete(helper.tool('ffmpeg'), path, 0), expected, name)


FIVE = {'5.1': {'layout': '5.1(side)', 'channels': 6, 'matrix': None}}


def audio(index, codec, channels, layout, profile='', **more):
    return dict({'index': index, 'codec_type': 'audio', 'codec_name': codec, 'channels': channels,
                 'channel_layout': layout, 'profile': profile, 'sample_rate': '48000', 'bits_per_raw_sample': '24',
                 'tags': {'language': 'eng'}, 'disposition': {}, 'duration': '100'}, **more)


class PlanTests(unittest.TestCase):
    def plan(self, tracks, versions, wanted=('alac',), facts=FIVE):
        movie = {'streams': list(tracks), 'format': {'filename': '/films/example.mkv', 'duration': '100', 'tags': {}}}
        with mock.patch.object(helper, 'stored_versions_of', return_value=facts):
            return helper.plan_lossless_companions(movie, set(wanted), '.mkv', helper.DEFAULT_SPEAKER_FALLBACK,
                                                   lambda text: None, choose=True, versions=versions)

    def titles(self, plan):
        return [item['title'] for outcome in plan['outcomes'] for item in outcome['adds']]

    def test_a_dts_hd_master_audio_five_one_is_copied_and_named(self):
        plan = self.plan([audio(0, 'dts', 8, '7.1', 'DTS-HD MA')], ('5.1',))
        self.assertEqual(plan['versions'], {(0, 'alac'): ['5.1']})
        self.assertEqual(self.titles(plan), ["English · ALAC 5.1 · DTS-HD MA track's own 5.1"])
        objects = self.plan([audio(0, 'dts', 8, '7.1', 'DTS-HD MA + DTS:X')], ('5.1',))
        self.assertEqual(self.titles(objects), ["English · ALAC 5.1 · DTS-HD MA track's own 5.1, no DTS:X"])

    def test_truehd_and_dts_in_one_role_give_one_source(self):
        plan = self.plan([audio(0, 'dts', 8, '7.1', 'DTS-HD MA'), audio(1, 'truehd', 8, '7.1')], ('5.1',))
        self.assertEqual(plan['versions'], {(1, 'alac'): ['5.1']})

    def test_dolby_digital_plus_is_never_copied_to_a_lossless_format(self):
        plan = self.plan([audio(0, 'eac3', 8, '7.1')], ('fullest', '5.1'), wanted=('alac', 'flac'))
        self.assertEqual((plan['targets'], plan['versions'], plan['outcomes']), ({}, {}, []))

    def test_a_track_as_wide_as_the_tick_keeps_its_full_copy(self):
        for codec, profile in (('dts', 'DTS-HD MA'), ('truehd', '')):
            plan = self.plan([audio(0, codec, 6, '5.1(side)', profile)], ('5.1',), facts={})
            self.assertEqual(list(plan['targets']), [(0, 'alac')], codec)
            # A DTS-HD MA 5.1 holds no second version, so it is an ordinary lossless track; a TrueHD 5.1 is kept as "the 5.1".
            self.assertEqual(plan['outcomes'][0].get('fullAs'), '5.1' if codec == 'truehd' else None)
        narrower = self.plan([audio(0, 'dts', 8, '7.1', 'DTS-HD MA')], ('stereo',), facts=FIVE)
        self.assertEqual(narrower['targets'], {})


class MixDownTests(unittest.TestCase):
    """A Dolby Digital Plus 7.1 mixed down takes its stored 5.1 (D-645)."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        sound = cls.root / 'seven.mka'
        eac3_fixture.make(sound)
        cls.source = cls.root / 'source.mkv'
        ffmpeg('-f', 'lavfi', '-i', 'color=size=160x120:rate=25:duration=2', '-i', sound, '-map', '0:v', '-map', '1:a',
               '-c:v', 'mpeg4', '-c:a', 'copy', cls.source)

    def run_mix(self, name, own):
        real = helper.selected_aac_encoder()
        lines = []
        with mock.patch.object(helper, 'selected_aac_encoder', return_value=(real[0], real[1], {'5.1'})), \
                mock.patch.object(sv, 'loudness', return_value=-20.0):
            stream = helper.probe(self.source)['streams'][1]
            target, reason = helper.companion_parameters(stream, 'aac', {'5.1'})
            self.assertIsNone(reason)
            helper.remux(self.source, self.root / name, lines.append, approved_audio_changes={(1, 'aac'): target},
                         aac_actions={1: 'add'}, own_versions=own)
        streams = helper.probe(self.root / name)['streams']
        tags = streams[2]['tags']
        return streams, tags.get('title') or tags['handler_name'], '\n'.join(lines)

    def test_the_stored_five_one_is_used(self):
        streams, title, log = self.run_mix('own.mkv', True)
        self.assertIn('using the disc’s own 5.1', log)
        self.assertIn("Dolby Digital Plus track's own 5.1", title)
        self.assertEqual((streams[2]['codec_name'], streams[2]['channels']), ('aac', 6))

    def test_an_old_job_mixes_it_here(self):
        _, title, log = self.run_mix('old.mkv', False)
        self.assertNotIn('disc’s own', log)
        self.assertNotIn('own 5.1', title)


class NothingSilentlyLostTests(unittest.TestCase):
    """Unticking "fullest" never drops a full copy without a replacement or a reason (#812, review finding S4)."""

    def plan(self, tracks, versions, facts=None):
        return PlanTests.plan(self, tracks, versions, facts={} if facts is None else facts)

    def test_a_dts_hd_track_with_no_second_version_keeps_its_full_copy(self):
        for channels, layout, versions in ((2, 'stereo', ('5.1',)), (6, '5.1(side)', ('stereo',)),
                                           (5, '5.0', ('5.1', 'stereo')), (1, 'mono', ('5.1', 'stereo'))):
            plan = self.plan([audio(0, 'dts', channels, layout, 'DTS-HD MA')], versions)
            self.assertEqual(list(plan['targets']), [(0, 'alac')], channels)
            self.assertNotIn('truehd', plan['outcomes'][0], channels)

    def test_a_track_whose_full_copy_is_dropped_always_says_why(self):
        for tracks in ([audio(0, 'truehd', 8, '7.1'), audio(1, 'truehd', 8, '7.1')],
                       [audio(0, 'truehd', 8, '7.1'), audio(1, 'dts', 8, '7.1', 'DTS-HD MA')]):
            plan = self.plan(tracks, ('stereo',))
            self.assertEqual(len(plan['outcomes']), 2)
            for outcome in plan['outcomes']:
                self.assertTrue(outcome['adds'] or outcome['skipped'], outcome)


class LeftOutCopyTests(unittest.TestCase):
    """A stored 5.1 that cannot be copied is left out with the reason; the job still saves the rest (findings S1, S2)."""

    @classmethod
    def setUpClass(cls):
        CoreCopyTests.setUpClass.__func__(cls)

    def test_a_gap_leaves_the_dolby_digital_copy_out(self):
        why = 'Track 2 has a gap or overlap in its sound, which a copy of its 5.1 would change.'
        for name in ('gap.mkv', 'gap.mp4'):
            with mock.patch.object(helper, 'verify_packet_run', side_effect=ValueError(why)):
                _, sound, log = CoreCopyTests.job(self, name, ['fullest', '5.1'])
            self.assertEqual([(s['codec_name'], s['channels']) for s in sound], [('eac3', 8)], log[-3000:])
            self.assertIn(f'Not copied: {why}', log)

    def test_a_dts_five_one_without_its_back_speakers_is_left_out(self):
        source = self.root / 'dts.mkv'
        ffmpeg('-f', 'lavfi', '-i', 'color=size=160x120:rate=25:duration=2', '-f', 'lavfi', '-i',
               'anullsrc=r=48000:cl=5.1(side)', '-t', '2', '-c:v', 'mpeg4', '-c:a', 'dca', '-strict', '-2',
               '-b:a', '1509k', source)
        output, lines = self.root / 'dts-out.mkv', []
        with mock.patch.object(helper, 'stored_versions_of', return_value=FIVE), \
                mock.patch.object(helper, 'stored_version_complete', return_value=False):
            message = helper.remux(source, output, lines.append, lossless_versions={(1, 'alac'): ['5.1']},
                                   speaker_fallback=helper.DEFAULT_SPEAKER_FALLBACK)
        self.assertEqual(len([s for s in helper.probe(output)['streams'] if s['codec_type'] == 'audio']), 1)
        why = 'Not copied: Track 2’s own 5.1 leaves out its back speakers.'
        self.assertIn(why, '\n'.join(lines))
        self.assertIn(why, message)


class CoreCopyTests(unittest.TestCase):
    """5.1 ticked for a Dolby Digital Plus 7.1 track makes an exact Dolby Digital copy of the stored 5.1 (D-648)."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        sound = cls.root / 'seven.mka'
        cls.core = eac3_fixture.make(sound)
        cls.source = cls.root / 'source.mkv'
        ffmpeg('-f', 'lavfi', '-i', 'color=size=160x120:rate=25:duration=2', '-i', sound, '-map', '0:v', '-map', '1:a',
               '-c:v', 'mpeg4', '-c:a', 'copy', '-metadata:s:a:0', 'language=eng', cls.source)

    def job(self, name, versions, source=None, codecs=()):
        output = self.root / name
        job = {'source': str(source or self.source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'lossless_codecs': list(codecs)}
        if versions is not None:
            job['truehd_versions'] = versions
        printed = io.StringIO()
        with mock.patch('sys.stdout', printed), mock.patch('sys.stderr', printed), \
                mock.patch.object(helper, 'check_dependencies', return_value=True):
            helper.run_native_job(job, batch=True)
        self.assertTrue(output.is_file(), printed.getvalue()[-3000:])
        return output, [s for s in helper.probe(output)['streams'] if s['codec_type'] == 'audio'], printed.getvalue()

    def check(self, name, codecs=()):
        output, sound, log = self.job(name, ['fullest', '5.1'], codecs=codecs)
        self.assertEqual([(s['codec_name'], s['channels']) for s in sound], [('eac3', 8), ('ac3', 6)], log[-3000:])
        self.assertEqual(ffmpeg('-i', output, '-map', f'0:{sound[1]["index"]}', '-c', 'copy', '-f', 'ac3', '-'),
                         self.core.read_bytes())
        self.assertEqual(sound[1]['disposition']['default'], 0)
        tags = sound[1]['tags']
        self.assertEqual(tags.get('title') or tags['handler_name'],
                         "English · Dolby Digital 5.1 · Dolby Digital Plus track's own 5.1")
        self.assertIn('matches the track’s own 5.1, byte for byte', log)
        return output

    def test_mkv_and_a_second_run_adds_nothing(self):
        output = self.check('copy.mkv')
        _, sound, _ = self.job('again.mkv', ['fullest', '5.1'], source=output)
        self.assertEqual(len(sound), 2)

    def test_mp4_with_alac_switched_on_too(self):
        self.check('copy.mp4', ('alac',))

    def test_nothing_without_the_tick(self):
        for name, versions in (('plain.mkv', None), ('fullest.mkv', ['fullest']), ('two.mkv', ['stereo'])):
            self.assertEqual(len(self.job(name, versions)[1]), 1, name)

    def test_a_lossless_five_one_in_the_same_role_replaces_the_copy(self):
        movie = {'streams': [audio(0, 'eac3', 8, '7.1'), audio(1, 'truehd', 8, '7.1')], 'format': {'filename': 'x'}}
        with mock.patch.object(helper, 'stored_versions_of', return_value=FIVE):
            self.assertEqual(helper.plan_core_copies(movie, ('5.1',), {}, {(1, 'alac'): ['5.1']}, lambda text: None), {})
            self.assertEqual(helper.plan_core_copies(movie, ('5.1',), {}, {}, lambda text: None), {(0, 'ac3'): ['5.1']})

    def test_a_gap_in_the_sound_is_refused(self):
        stream = {'index': 0, 'sample_rate': '48000'}
        with mock.patch.object(helper, 'run', return_value='pts_time=0.000000\npts_time=0.032000\npts_time=0.200000\n'):
            with self.assertRaisesRegex(ValueError, 'gap or overlap'):
                helper.verify_packet_run('x', stream)
        with mock.patch.object(helper, 'run', return_value='pts_time=0.000000\npts_time=0.032000\npts_time=0.064000\n'):
            helper.verify_packet_run('x', stream)

    def test_the_screen_plan_lists_the_copy(self):
        plans = helper.companion_plans(helper.probe(self.source), {})
        for container in ('MKV', 'MP4', 'MOV'):
            [outcome] = plans[container]['versions']['copy']
            self.assertEqual(plans[container]['versions']['copyAlone'], [outcome])
            [add] = outcome['adds']
            self.assertEqual((add['codec'], add['version'], outcome['truehd']), ('ac3', '5.1', True))
            self.assertGreater(add['upToBytes'], 0)


class JoinChoiceTests(unittest.TestCase):
    def test_both_sides_of_the_comparison_are_decoded_as_the_join_decodes(self):
        source = audio(0, 'eac3', 8, '7.1')
        target = {'index': 0, 'codec_name': 'aac', 'channels': 6, 'channel_layout': '5.1', 'sample_rate': '48000'}
        plans = [[(source, dict(target))]]
        movie = {'streams': [source], 'format': {'duration': '100'}}
        with mock.patch.object(helper, 'stored_versions_of', return_value=FIVE), \
                mock.patch.object(helper, 'join_track_settings', return_value={}), \
                mock.patch.object(helper, 'speaker_filter', return_value='pan=5.1|FL=FL'), \
                mock.patch.object(helper, 'stored_version_decodes', return_value=True), \
                mock.patch.object(sv, 'loudness', return_value=-20.0) as measured, mock.patch('sys.stdout'):
            helper.join_use_own_versions([Path('a.mkv')], [movie], plans, Path('film.mkv'), 'mix')
        self.assertEqual(plans[0][0][1].get('version'), '5.1')
        self.assertEqual([call.kwargs['decode'] for call in measured.call_args_list],
                         [('-drc_scale:0', '0')] * 2)
        # Only the stored side needs to know the codec: it decides how the version is asked for.
        self.assertEqual(measured.call_args_list[0].kwargs['codec'], 'eac3')


@unittest.skipUnless(os.environ.get('MEEDYA_DTSHD_SAMPLE'), 'set MEEDYA_DTSHD_SAMPLE to a real DTS-HD MA 7.1 file')
class RealDTSTests(unittest.TestCase):
    def test_a_real_track_holds_a_complete_five_one(self):
        path = os.environ['MEEDYA_DTSHD_SAMPLE']
        stream = next(s for s in helper.probe(path)['streams'] if s['codec_type'] == 'audio' and s['channels'] > 6)
        found = sv.read_versions(helper.tool('ffmpeg'), path, stream['index'], stream['channels'], 'dts', stream['profile'])
        self.assertEqual(list(found), ['5.1'])
        self.assertTrue(sv.complete(helper.tool('ffmpeg'), path, stream['index']))


if __name__ == '__main__':
    unittest.main()
