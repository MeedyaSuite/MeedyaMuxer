#!/usr/bin/env python3
"""Reading, guarding and judging the versions stored inside a Dolby TrueHD track (#812, D-644, D-645)."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import remux_helper as helper
import truehd_versions as tv

FRONT = ('0.5*sin(2*PI*300*t)|0.5*sin(2*PI*400*t)|0.01*sin(2*PI*500*t)|0|0.01*sin(2*PI*600*t)|0.01*sin(2*PI*700*t)')


def make(path, layout='5.1(side)', expression=FRONT, seconds=2, container=()):
    """A TrueHD file. FFmpeg's encoder stores a real stereo version beside a 5.1 track."""
    subprocess.run([helper.tool('ffmpeg'), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    f'aevalsrc={expression}:c={layout}:s=48000:d={seconds}', '-c:a', 'truehd',
                    '-strict', 'experimental', '-sample_fmt', 's32p', *container, str(path)], check=True)


class ReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        root = Path(cls.folder.name)
        cls.surround, cls.stereo, cls.changing = root / 'five.mka', root / 'two.mka', root / 'changing.thd'
        make(cls.surround)
        make(cls.stereo, 'stereo', '0.2*sin(2*PI*300*t)|0.2*sin(2*PI*400*t)')
        first, second = root / 'a.thd', root / 'b.thd'
        make(first, container=('-f', 'truehd'))
        make(second, 'stereo', '0.2*sin(2*PI*300*t)|0.2*sin(2*PI*400*t)', container=('-f', 'truehd'))
        cls.changing.write_bytes(first.read_bytes() + second.read_bytes())

    def test_a_five_one_track_lists_its_stereo_version_only(self):
        found = tv.read_versions(helper.tool('ffmpeg'), self.surround, 0, 6)
        self.assertEqual(found, {'stereo': {'layout': 'stereo', 'channels': 2, 'matrix': None}})

    def test_a_stereo_track_lists_nothing(self):
        self.assertEqual(tv.read_versions(helper.tool('ffmpeg'), self.stereo, 0, 2), {})

    def test_a_file_that_cannot_be_read_lists_nothing(self):
        self.assertEqual(tv.read_versions(helper.tool('ffmpeg'), '/nonexistent.mka', 0, 8), {})

    def test_full_layout_name_is_never_asked_for(self):
        self.assertNotIn('5.1', [layout for layout, _ in tv.VERSIONS.values()])

    def test_the_marks_are_read_from_the_filter_report(self):
        line = '[Parsed_ashowinfo_0 @ 0x1] n:0 fmt:s32 channels:2 chlayout:stereo rate:48000\n'
        self.assertEqual(tv.parse_report(line), ('stereo', None))
        marked = line + '[Parsed_ashowinfo_0 @ 0x1]   side data - matrix encoding: Dolby Surround\n'
        self.assertEqual(tv.parse_report(marked), ('stereo', 'Dolby Surround'))
        none = line + '[Parsed_ashowinfo_0 @ 0x1]   side data - matrix encoding: no matrix encoding\n'
        self.assertEqual(tv.parse_report(none), ('stereo', None))
        self.assertEqual(tv.parse_report('nothing here'), (None, None))

    def guarded(self, path, layout, version):
        return subprocess.run([helper.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', *tv.guard_input(),
                               *tv.input_options(0, version), '-i', str(path), '-map', '0:0',
                               '-af', tv.guard_filter(layout), '-c:a', 'pcm_s32le', '-f', 'null', '-'],
                              capture_output=True).returncode

    def test_the_guard_passes_the_right_layout_and_fails_the_wrong_one(self):
        self.assertEqual(self.guarded(self.surround, 'stereo', 'stereo'), 0)
        self.assertNotEqual(self.guarded(self.surround, '5.1(side)', 'stereo'), 0)

    def test_the_guard_fails_when_the_layout_changes_part_way(self):
        self.assertNotEqual(self.guarded(self.changing, '5.1(side)', '5.1(side)'), 0)


class ChooseTests(unittest.TestCase):
    def pick(self, name='stereo', style='plain', stated=None, stored=-20.0, own=-20.0):
        return tv.choose(name, style, stated, stored, own)

    def test_louder_own_mix_wins_only_past_the_margin(self):
        self.assertTrue(self.pick(own=-19.0)[0])
        self.assertFalse(self.pick(own=-18.9)[0])
        self.assertTrue(self.pick(own=-30.0)[0])

    def test_silence_and_unmeasured(self):
        self.assertTrue(self.pick(stored=tv.SILENT, own=tv.SILENT)[0])
        self.assertFalse(self.pick(stored=tv.SILENT)[0])
        self.assertTrue(self.pick(own=tv.SILENT)[0])
        self.assertFalse(self.pick(stored=None)[0])
        self.assertFalse(self.pick(own=None)[0])

    def test_surround_style_needs_the_stated_mark_for_stereo(self):
        self.assertFalse(self.pick(style='surround')[0])
        self.assertTrue(self.pick(style='surround', stated='Dolby Surround')[0])
        self.assertTrue(self.pick(style='surround', stated='Dolby Pro Logic II')[0])
        self.assertFalse(tv.needs_measuring('stereo', 'surround', None))
        self.assertTrue(tv.needs_measuring('stereo', 'plain', None))

    def test_five_one_needs_no_surround_mark(self):
        self.assertTrue(self.pick(name='5.1', style='surround')[0])

    def test_headphone_sound_is_never_used(self):
        self.assertFalse(self.pick(stated='Dolby Headphone')[0])
        self.assertFalse(tv.needs_measuring('stereo', 'plain', 'Dolby Headphone'))

    def test_every_answer_says_why(self):
        for args in ({'own': -30.0}, {'own': -10.0}, {'style': 'surround'}, {'stored': None}):
            self.assertTrue(self.pick(**args)[1])


class LoudnessTests(unittest.TestCase):
    PAN = 'pan=stereo|FL=0.4*FL+0.3*FC+0.3*SL|FR=0.4*FR+0.3*FC+0.3*SR'

    def test_front_and_rear_tones_give_opposite_answers(self):
        rear = '0.01*sin(2*PI*300*t)|0.01*sin(2*PI*400*t)|0.5*sin(2*PI*500*t)|0|0.5*sin(2*PI*600*t)|0.5*sin(2*PI*700*t)'
        answers = []
        with tempfile.TemporaryDirectory() as folder:
            for number, expression in enumerate((FRONT, rear)):
                path = Path(folder) / f'{number}.mka'
                make(path, expression=expression, seconds=5)
                stored = tv.loudness(helper.tool('ffmpeg'), path, 0, 5, layout='stereo')
                own = tv.loudness(helper.tool('ffmpeg'), path, 0, 5, audio_filter=self.PAN)
                answers.append(tv.choose('stereo', 'plain', None, stored, own)[0])
        self.assertEqual(answers, [True, False])

    def test_long_tracks_are_read_in_five_stretches_and_short_ones_whole(self):
        self.assertEqual(tv.stretches(120), [(None, None)])
        found = tv.stretches(1000)
        self.assertEqual(found, [(70.0, 60), (270.0, 60), (470.0, 60), (670.0, 60), (870.0, 60)])


if __name__ == '__main__':
    unittest.main()
