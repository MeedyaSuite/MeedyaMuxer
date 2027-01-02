#!/usr/bin/env python3
"""Lossless copies of the versions inside a Dolby TrueHD track: planning, writing and checking (#812, D-644)."""
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import remux_helper as helper
import truehd_versions as tv
from test_truehd_versions import make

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
        with mock.patch.object(helper, 'truehd_versions_of', return_value=facts):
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
        with mock.patch.object(helper, 'truehd_versions_of', return_value={'stereo': BOTH['stereo']}), \
                mock.patch.object(tv, 'input_options', lambda index, layout: ()):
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


if __name__ == '__main__':
    unittest.main()
