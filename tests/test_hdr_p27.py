# Check HDR10 details found inside the video are written as the container's own, and the staging check's precision
# (run plan P27: #83 F9, #82 F8).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg (x265), MKVToolNix, dovi_tool and hdr10plus_tool on a small generated 10-bit PQ clip whose HDR10
details are inside the video only. Nothing is played; Apple's players are not tried with the written boxes."""
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr
import media_fixtures as media
import remux_helper as worker

MASTER = ('G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')
READY = bool(media.FFMPEG and media.has_encoder('libx265') and worker.shutil.which('mkvmerge')
             and worker.shutil.which('mkvpropedit'))


def container_side_data(path):
    movie = worker.probe(path)
    video = next(s for s in movie['streams'] if s['codec_type'] == 'video')
    return {item['side_data_type']: item for item in video.get('side_data_list', [])}, video


class Boxes(unittest.TestCase):
    def test_the_boxes_hold_the_values_in_the_standard_order_and_steps(self):
        items = [{'side_data_type': 'Mastering display metadata', 'red_x': '34000/50000', 'red_y': '16000/50000',
                  'green_x': '13250/50000', 'green_y': '34500/50000', 'blue_x': '7500/50000',
                  'blue_y': '3000/50000', 'white_point_x': '15635/50000', 'white_point_y': '16450/50000',
                  'min_luminance': '1/10000', 'max_luminance': '10000000/10000'},
                 {'side_data_type': 'Content light level metadata', 'max_content': 1000, 'max_average': 400}]
        (kind, payload), (light, level) = hdr.hdr_boxes(items)
        self.assertEqual((kind, light), (b'mdcv', b'clli'))
        self.assertEqual(len(payload), 24)
        self.assertEqual(level, (1000).to_bytes(2, 'big') + (400).to_bytes(2, 'big'))
        # Green first, then blue, red, white point; luminance in 0.0001 nits, maximum then minimum.
        self.assertEqual(int.from_bytes(payload[0:2], 'big'), 13250)
        self.assertEqual(int.from_bytes(payload[8:10], 'big'), 34000)
        self.assertEqual(int.from_bytes(payload[16:20], 'big'), 10000000)
        self.assertEqual(int.from_bytes(payload[20:24], 'big'), 1)


@unittest.skipUnless(READY, 'FFmpeg with x265 and MKVToolNix are needed')
class InStreamHdr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        mp4 = cls.folder / 'hdr10.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
                  '-vf', 'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
                  '-c:v', 'libx265', '-x265-params',
                  f'log-level=none:keyint=24:master-display={MASTER}:max-cll=1000,400:hdr10=1:repeat-headers=1',
                  '-tag:v', 'hvc1', mp4)
        # The container of this MKV says nothing about mastering or light levels; only the video does.
        cls.mp4 = mp4
        cls.source = cls.folder / 'hdr.mkv'
        media.run('mkvmerge', '-o', cls.source, mp4)

    def remux(self, name, **arguments):
        output = self.folder / name
        worker.remux(self.source, output, lambda _: None, **arguments)
        return output

    def test_the_source_container_says_nothing_but_the_video_does(self):
        held, _ = container_side_data(self.source)
        self.assertNotIn('Mastering display metadata', held)
        self.assertNotIn('Content light level metadata', held)
        found = worker.in_stream_hdr(self.source, worker.probe(self.source)['streams'][0])
        self.assertEqual({item['side_data_type'] for item in found}, set(worker.HDR_STREAM_ITEMS))

    def test_every_output_states_the_details_and_keeps_the_video_packets(self):
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.remux(f'out.{extension}')
                held, video = container_side_data(output)
                mastering, light = held['Mastering display metadata'], held['Content light level metadata']
                # Matroska holds them as decimals, so they are compared in the steps MP4 uses.
                mastering = worker.comparable_side_data(mastering, True)
                self.assertEqual(Fraction(mastering['red_x']), Fraction(34000, 50000))
                self.assertEqual(Fraction(mastering['max_luminance']), 1000)
                self.assertEqual(Fraction(mastering['min_luminance']), Fraction(1, 10000))
                self.assertEqual((int(light['max_content']), int(light['max_average'])), (1000, 400))
                self.assertEqual(video['color_transfer'], 'smpte2084')
                self.assertEqual(worker.packet_hashes(output)[0], worker.packet_hashes(self.source)[0])

    def test_an_unknown_light_level_of_zero_is_left_out_and_the_copy_completes(self):
        # #177 point 1: x265 states 0,0 when no maximum is given. Matroska readers drop it, so it is not written.
        mp4 = self.folder / 'unknown.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
                  '-vf', 'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
                  '-c:v', 'libx265', '-x265-params',
                  f'log-level=none:keyint=24:master-display={MASTER}:max-cll=0,0:hdr10=1:repeat-headers=1',
                  '-tag:v', 'hvc1', mp4)
        source = self.folder / 'unknown.mkv'
        media.run('mkvmerge', '-o', source, mp4)
        found = worker.in_stream_hdr(source, worker.probe(source)['streams'][0])
        self.assertEqual([item['side_data_type'] for item in found], ['Mastering display metadata'])
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'unknown-out.{extension}'
                worker.remux(source, output, lambda _: None)
                held, _ = container_side_data(output)
                self.assertIn('Mastering display metadata', held)
                self.assertNotIn('Content light level metadata', held)

    def test_without_mkvpropedit_the_details_are_skipped_and_said_so(self):
        real = worker.find_tool
        lines = []
        output = self.folder / 'no-propedit.mkv'
        with unittest.mock.patch.object(worker, 'find_tool',
                                        lambda name, dirs: None if name == 'mkvpropedit' else real(name, dirs)):
            worker.remux(self.mp4, output, lines.append)
        self.assertTrue(output.exists())
        self.assertTrue(any('MKVToolNix is not installed' in line for line in lines), lines)
        self.assertNotIn('Mastering display metadata', container_side_data(output)[0])

    def test_a_message_that_is_not_complete_is_not_written(self):
        # A frame that states only some mastering values (seen in a generated clip of another test) must not stop
        # the copy or be written as a whole description.
        half = json.dumps({'frames': [{'side_data_list': [{'side_data_type': 'Mastering display metadata',
                                                           'red_x': '1/2'}]}]})
        stream = worker.probe(self.source)['streams'][0]
        with unittest.mock.patch.object(worker, 'run', return_value=half):
            self.assertEqual(worker.in_stream_hdr(self.source, stream), [])

    def test_a_copy_that_already_states_them_is_left_as_it_is(self):
        first = self.remux('again-source.mkv')
        again = self.folder / 'again.mp4'
        worker.remux(first, again, lambda _: None)
        self.assertEqual(worker.in_stream_hdr(first, worker.probe(first)['streams'][0]), [])
        self.assertIn('Mastering display metadata', container_side_data(again)[0])

    @unittest.skipUnless(worker.shutil.which('dovi_tool') and worker.shutil.which('hdr10plus_tool'),
                         'dovi_tool and hdr10plus_tool are needed')
    def test_a_conversion_of_a_file_with_mastering_details_completes(self):
        # F8: Matroska states mastering values as decimals, the staging MP4 in steps of 1/50000.
        stated = self.remux('stated.mkv')
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'converted.{extension}'
                worker.remux(stated, output, lambda _: None,
                             hdr_conversions={0: hdr.normalize_ops({'generate_dolby_vision': 'hdr10'})})
                held, video = container_side_data(output)
                self.assertIn('Mastering display metadata', held)
                self.assertIn('DOVI configuration record', held)


if __name__ == '__main__':
    unittest.main()
