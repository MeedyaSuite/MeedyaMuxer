#!/usr/bin/env python3
"""Which Dolby and DTS tracks hold a second version, and how each is decoded (#812, D-644, D-645).

DTS-HD Master Audio cannot be made with FFmpeg, so those cases are mocked. Set MEEDYA_DTSHD_SAMPLE to a real DTS-HD MA 7.1
file to run the one test that needs it.
"""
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
