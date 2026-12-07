# Matrix and extension flags of Dolby and DTS sound (src/audio_flags.py, D-155, D-156).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Dolby Surround, Surround EX and Headphone flags come from FFmpeg's own encoder, so they are real. FFmpeg cannot make a
DTS-ES, DTS 96/24 or DTS-HD frame, so those flags are SYNTHETIC: the extension bits of the core header are set by hand
in a generated DTS stream, and a made-up extension substream follows each frame. They test that the flags are read and
kept; they say nothing about how a real DTS-ES or DTS:X recording looks, which was not measured (no sample exists here).
"""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_flags
import media_fixtures as media

FFPROBE = media.shutil.which('ffprobe')


def encode(path, codec, layout, *options):
    # FFmpeg's experimental DTS encoder crashes (a bus error) about one run in three on this machine, so it is tried
    # again; the stream it writes when it does not crash is complete.
    for attempt in range(8):
        try:
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:d=2', '-af',
                      f'aformat=channel_layouts={layout}', '-c:a', codec, *options, '-strict', '-2', path)
            return path
        except media.subprocess.CalledProcessError:
            if codec != 'dca' or attempt == 7:
                raise


def set_core_extension(data, kind):
    """DTS core frames with their extension flag (bit 83) and kind (bits 80 to 82) set by hand: SYNTHETIC."""
    out, at = bytearray(data), 0
    while (at := out.find(audio_flags.DTS_CORE_SYNC, at)) >= 0:
        out[at + 10] = (out[at + 10] & 0x0F) | (kind << 5) | 0x10
        at += 4
    return bytes(out)


def add_substream(data):
    """A made-up extension substream (its sync word and filler) after each core frame: SYNTHETIC."""
    starts = [i for i in range(len(data) - 3) if data[i:i + 4] == audio_flags.DTS_CORE_SYNC]
    extra = audio_flags.DTS_HD_SYNC + bytes(60)
    return b''.join(data[a:b] + extra for a, b in zip(starts, starts[1:] + [len(data)]))


@unittest.skipUnless(media.FFMPEG and FFPROBE, 'FFmpeg is needed')
class FlagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def flags(self, path, codec):
        found = audio_flags.stream_flags(media.FFMPEG, path, 0, codec, ffprobe=FFPROBE)
        return {audio_flags.describe(key): count for key, count in found.items()}

    def copy_to(self, source, extension):
        out = self.folder / f'{source.name}.{extension}'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', source, '-c', 'copy', out)
        return out

    def test_dolby_flags_are_read_and_kept_in_every_container(self):
        cases = [('ac3', 'stereo', ['-dsur_mode', '2'], 'Dolby Surround (Pro Logic)'),
                 ('ac3', '5.1', ['-dsurex_mode', '2'], 'Dolby Surround EX'),
                 ('ac3', 'stereo', ['-dheadphone_mode', '2'], 'Dolby Headphone'),
                 ('eac3', 'stereo', ['-dsur_mode', '2'], 'Dolby Surround (Pro Logic)'),
                 ('eac3', '5.1', ['-dsurex_mode', '2'], 'Dolby Surround EX')]
        for number, (codec, layout, options, expected) in enumerate(cases):
            source = encode(self.folder / f'flag-{number}.{codec}', codec, layout, *options)
            for extension in (None, 'mkv', 'mp4', 'mov'):
                with self.subTest(codec=codec, flag=expected, container=extension):
                    path = source if extension is None else self.copy_to(source, extension)
                    found = self.flags(path, codec)
                    self.assertEqual(set(found), {expected})

    def test_plain_dolby_sound_has_no_flag(self):
        source = encode(self.folder / 'plain.ac3', 'ac3', 'stereo')
        self.assertEqual(set(self.flags(source, 'ac3')), {'no matrix or extension flag'})

    def test_dts_extension_flags_and_substreams_are_read_and_kept(self):
        base = encode(self.folder / 'core.dts', 'dca', '5.1', '-b:a', '768k').read_bytes()
        cases = {'es': (set_core_extension(base, 0), 'DTS extension XCh (DTS-ES discrete 6.1)'),
                 'x96': (set_core_extension(base, 2), 'DTS extension X96 (96/24)'),
                 'hd': (add_substream(base), 'DTS-HD extension substream')}
        for name, (data, expected) in cases.items():
            source = self.folder / f'{name}.dts'
            source.write_bytes(data)
            for extension in (None, 'mkv', 'mp4', 'mov'):
                with self.subTest(case=name, container=extension):
                    path = source if extension is None else self.copy_to(source, extension)
                    self.assertEqual(set(self.flags(path, 'dts')), {expected})

    def test_a_dropped_flag_or_substream_is_a_problem_with_a_reason(self):
        surround = {(('acmod', 2), ('dheadphonmod', None), ('dsurexmod', None), ('dsurmod', 2)): 90}
        plain = {(('acmod', 2), ('dheadphonmod', None), ('dsurexmod', None), ('dsurmod', 1)): 90}
        self.assertEqual(audio_flags.compare(surround, surround), [])
        problems = audio_flags.compare(surround, plain)
        self.assertTrue(any('Dolby Surround (Pro Logic)' in line for line in problems), problems)
        with_substream = {(('amode', 9), ('extension', None), ('substream', True)): 5}
        without = {(('amode', 9), ('extension', None), ('substream', False)): 5}
        self.assertTrue(audio_flags.compare(with_substream, without))
        # A codec with no flags here is not compared, and a one-sided result is said, not passed.
        self.assertEqual(audio_flags.compare(None, None), [])
        self.assertTrue(audio_flags.compare(surround, None))

    def test_frames_of_a_codec_without_flags_report_none(self):
        self.assertIsNone(audio_flags.stream_flags(media.FFMPEG, self.folder / 'x', 0, 'flac'))


class SyntheticAc3FrameTests(unittest.TestCase):
    """A hand-made AC-3 header (SYNTHETIC; only the information block matters) with a stated downmix before Surround EX."""

    @staticmethod
    def frame(downmix):
        fields = [(0x0B77, 16), (0, 16), (0, 2), (0, 6), (6, 5), (0, 3), (7, 3), (1, 2), (1, 2), (1, 1), (27, 5),
                  (0, 1), (0, 1), (0, 1), (0, 1), (0, 1)]   # ..., compre, langcode, audprodie, copyrightb, origbs
        if downmix:
            fields += [(1, 1), (1, 2), (3, 3), (4, 3), (5, 3), (6, 3)]   # xbsi1e and its 14 bits
        else:
            fields += [(0, 1)]
        fields += [(1, 1), (2, 2), (1, 2), (0, 1), (0, 8), (0, 1)]       # xbsi2e, dsurexmod 2, dheadphonmod 1, ...
        text = ''.join(format(value, f'0{width}b') for value, width in fields)
        text += '0' * (-len(text) % 8) + '0' * 64
        return int(text, 2).to_bytes(len(text) // 8, 'big')

    def test_surround_ex_is_read_after_a_stated_downmix(self):
        for downmix in (False, True):
            with self.subTest(downmix=downmix):
                flags = audio_flags.ac3_flags(self.frame(downmix))
                self.assertEqual((flags['dsurexmod'], flags['dheadphonmod']), (2, 1))


class SyntheticEac3FrameTests(unittest.TestCase):
    """A hand-made E-AC-3 header (SYNTHETIC) in the lower-sample-rate form, where fscod is 3 and a 2-bit fscod2 follows."""

    @staticmethod
    def frame(fscod, second):
        fields = [(0x0B77, 16), (0, 2), (0, 3), (100, 11), (fscod, 2), (second, 2), (2, 3), (0, 1), (16, 5), (27, 5),
                  (0, 1), (0, 1), (1, 1), (0, 3), (0, 1), (0, 1), (2, 2), (1, 2)]
        # ... compre 0, strmtyp 0 so no chanmap, mixmdate 0, infomdate 1: bsmod, copyrightb, origbs, dsurmod 2, dheadphonmod 1
        text = ''.join(format(value, f'0{width}b') for value, width in fields)
        text += '0' * (-len(text) % 8) + '0' * 64
        return int(text, 2).to_bytes(len(text) // 8, 'big')

    def test_the_flags_are_read_after_fscod2_when_fscod_is_3(self):
        flags = audio_flags.eac3_flags(self.frame(3, 1))
        self.assertEqual((flags['dsurmod'], flags['dheadphonmod']), (2, 1))

    def test_the_normal_form_still_reads_the_same_flags(self):
        flags = audio_flags.eac3_flags(self.frame(0, 3))
        self.assertEqual((flags['dsurmod'], flags['dheadphonmod']), (2, 1))


if __name__ == '__main__':
    unittest.main()
