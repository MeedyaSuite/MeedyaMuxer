# Check HDR10 details found inside the video are written as the container's own, and the staging check's precision
# (run plan P27: #83 F9, #82 F8).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# What this file is for: HDR10 describes the mastering display (primaries, white point, luminance) and the
# content light level (MaxCLL/MaxFALL). Those values can live only inside the video bitstream (SEI messages).
# MeedyaMuxer reads them from the stream and writes them as the container's own boxes (mdcv/clli in MP4 and
# MOV, the equivalent elements in Matroska) so players that read only the container still see them. These
# tests pin that behaviour, plus the precision of the later staged-file comparison. They need real tools, so
# the second class is skipped when they are missing.
"""Real FFmpeg (x265), MKVToolNix, dovi_tool and hdr10plus_tool on a small generated 10-bit PQ clip whose HDR10
details are inside the video only. Nothing is played; Apple's players are not tried with the written boxes."""
# Standard-library imports: exact fractions, JSON, paths, subprocess, temp dirs, unittest and its mock module.
from fractions import Fraction
# json reads ffprobe's output.
import json
# Path builds the scratch-folder file paths.
from pathlib import Path
# subprocess runs the external tools.
import subprocess
# sys.path is extended below.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the standard test framework.
import unittest
# unittest.mock replaces functions temporarily.
import unittest.mock

# Make the project's src/ folder and this tests/ folder importable without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Also put tests/ on the import path, for the shared fixture module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# hdr = HDR metadata code under test; media = helpers that run FFmpeg; worker = the remux pipeline.
import hdr_metadata as hdr
# Helpers that run FFmpeg and build media files.
import media_fixtures as media
# The remux pipeline under test.
import remux_helper as worker

# x265 master-display string: G, B, R primaries and white point in 0.00002 units, then max,min luminance
# in 0.0001 nits (10,000,000 = 1000 nits).
MASTER = ('G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')
# True only when ffmpeg with the libx265 encoder plus mkvmerge and mkvpropedit are all available.
READY = bool(media.FFMPEG and media.has_encoder('libx265') and worker.shutil.which('mkvmerge')
             and worker.shutil.which('mkvpropedit'))


# Helper: probes a file and returns (dict of the first video stream's side data keyed by type, the video
# stream). Side data is where ffprobe reports container-level HDR boxes.
def container_side_data(path):
    # Run the worker's own ffprobe wrapper so tests see what the app sees.
    movie = worker.probe(path)
    # next() over a generator picks the first video stream (raises StopIteration if none exists).
    video = next(s for s in movie['streams'] if s['codec_type'] == 'video')
    # Dict comprehension: side_data_type -> item; an absent list counts as empty.
    return {item['side_data_type']: item for item in video.get('side_data_list', [])}, video


# Protects hdr.hdr_boxes, which turns ffprobe's decimal HDR values into the binary mdcv and clli box
# payloads. A regression would write boxes with values in the wrong order or step size, so players would
# show wrong colours or brightness.
class Boxes(unittest.TestCase):
    # Scenario: a fixed set of mastering and light-level values goes in; the exact bytes are checked.
    # Failure means the box layout (order, size, units) no longer matches the standard.
    def test_the_boxes_hold_the_values_in_the_standard_order_and_steps(self):
        # ffprobe-style input: chromaticities as fractions over 50000, luminance as fractions over 10000.
        items = [{'side_data_type': 'Mastering display metadata', 'red_x': '34000/50000', 'red_y': '16000/50000',
                  'green_x': '13250/50000', 'green_y': '34500/50000', 'blue_x': '7500/50000',
                  'blue_y': '3000/50000', 'white_point_x': '15635/50000', 'white_point_y': '16450/50000',
                  'min_luminance': '1/10000', 'max_luminance': '10000000/10000'},
                 {'side_data_type': 'Content light level metadata', 'max_content': 1000, 'max_average': 400}]
        # Tuple unpacking: (box type, payload) for mastering, then (box type, payload) for light level.
        (kind, payload), (light, level) = hdr.hdr_boxes(items)
        # Box four-character codes: mdcv = mastering display colour volume, clli = content light level info.
        self.assertEqual((kind, light), (b'mdcv', b'clli'))
        # mdcv payload is 24 bytes: 6 x 16-bit primaries, 2 x 16-bit white point, 2 x 32-bit luminance.
        self.assertEqual(len(payload), 24)
        # clli is two big-endian 16-bit numbers: MaxCLL then MaxFALL.
        self.assertEqual(level, (1000).to_bytes(2, 'big') + (400).to_bytes(2, 'big'))
        # Green first, then blue, red, white point; luminance in 0.0001 nits, maximum then minimum.
        # Bytes 0-1 are green x (13250).
        self.assertEqual(int.from_bytes(payload[0:2], 'big'), 13250)
        # Bytes 8-9 are red x (34000), proving the green, blue, red order.
        self.assertEqual(int.from_bytes(payload[8:10], 'big'), 34000)
        # Bytes 16-19 are max luminance in 0.0001 nit steps (1000 nits).
        self.assertEqual(int.from_bytes(payload[16:20], 'big'), 10000000)
        # Bytes 20-23 are min luminance (0.0001 nits).
        self.assertEqual(int.from_bytes(payload[20:24], 'big'), 1)


# Protects the end-to-end path: HDR10 values hidden in the video stream are found and written into the
# output container (MKV, MP4 and MOV) without touching the video packets. Real tools are needed, so the
# class is skipped when FFmpeg with x265 or MKVToolNix is missing.
@unittest.skipUnless(READY, 'FFmpeg with x265 and MKVToolNix are needed')
class InStreamHdr(unittest.TestCase):
    # Builds one small HDR10 clip once for the whole class (encoding is slow).
    @classmethod
    def setUpClass(cls):
        # Temp folder, deleted automatically at the end of the class run.
        folder = tempfile.TemporaryDirectory()
        # Delete the temp folder when the whole class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path for every test.
        cls.folder = Path(folder.name)
        # Intermediate MP4 straight from the encoder.
        mp4 = cls.folder / 'hdr10.mp4'
        # Encode 2 s of 320x180 test video at 24 fps as 10-bit HEVC; the setparams filter marks it BT.2020 PQ,
        # and x265 embeds the mastering display and MaxCLL 1000/MaxFALL 400 inside the video itself.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
                  '-vf', 'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
                  '-c:v', 'libx265', '-x265-params',
                  f'log-level=none:keyint=24:master-display={MASTER}:max-cll=1000,400:hdr10=1:repeat-headers=1',
                  '-tag:v', 'hvc1', mp4)
        # The container of this MKV says nothing about mastering or light levels; only the video does.
        # Remember the MP4 for tests that remux it directly.
        cls.mp4 = mp4
        # The MKV source used by most tests.
        cls.source = cls.folder / 'hdr.mkv'
        # mkvmerge repackages the stream without adding HDR container elements.
        media.run('mkvmerge', '-o', cls.source, mp4)

    # Helper: remuxes the shared source into the named output (extension picks the container) and returns
    # the output path; extra keyword arguments pass straight to worker.remux.
    def remux(self, name, **arguments):
        # Output goes beside the other generated files.
        output = self.folder / name
        # The lambda discards progress messages.
        worker.remux(self.source, output, lambda _: None, **arguments)
        # Return the path of the remuxed file.
        return output

    # Scenario: probe the source. Failure means the fixture is wrong (container already holds the boxes) or
    # in_stream_hdr no longer finds the values hidden in the video, so every later test would prove nothing.
    def test_the_source_container_says_nothing_but_the_video_does(self):
        # Container-level side data of the source.
        held, _ = container_side_data(self.source)
        # Neither box may exist at container level yet.
        self.assertNotIn('Mastering display metadata', held)
        # Likewise the content light level box must not exist yet.
        self.assertNotIn('Content light level metadata', held)
        # Look inside the video stream's own messages.
        found = worker.in_stream_hdr(self.source, worker.probe(self.source)['streams'][0])
        # Both kinds must be found (set comparison ignores order).
        self.assertEqual({item['side_data_type'] for item in found}, set(worker.HDR_STREAM_ITEMS))

    # Scenario: remux to MKV, MP4 and MOV. Failure means a container misses the HDR boxes, holds wrong
    # numbers, loses the PQ transfer flag, or the video packets were altered.
    def test_every_output_states_the_details_and_keeps_the_video_packets(self):
        # One pass per output container.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Remux and re-probe the result.
                output = self.remux(f'out.{extension}')
                # Read the output's container-level and video-stream side data.
                held, video = container_side_data(output)
                # Pick out the two boxes (KeyError here means a box is missing).
                mastering, light = held['Mastering display metadata'], held['Content light level metadata']
                # Matroska holds them as decimals, so they are compared in the steps MP4 uses.
                mastering = worker.comparable_side_data(mastering, True)
                # Red x must equal 34000/50000 exactly (Fraction avoids float rounding).
                self.assertEqual(Fraction(mastering['red_x']), Fraction(34000, 50000))
                # Maximum luminance 1000 nits.
                self.assertEqual(Fraction(mastering['max_luminance']), 1000)
                # Minimum luminance 0.0001 nits.
                self.assertEqual(Fraction(mastering['min_luminance']), Fraction(1, 10000))
                # MaxCLL 1000 and MaxFALL 400, converted to int because probes may give strings.
                self.assertEqual((int(light['max_content']), int(light['max_average'])), (1000, 400))
                # The transfer function must still say PQ (SMPTE ST 2084).
                self.assertEqual(video['color_transfer'], 'smpte2084')
                # The first packet hash (video) must match the source: video data was copied, not re-encoded.
                self.assertEqual(worker.packet_hashes(output)[0], worker.packet_hashes(self.source)[0])

    # Scenario: a clip whose MaxCLL/MaxFALL are 0,0 (x265's way of saying unknown). Failure means a
    # meaningless zero light level is written (Matroska readers drop it) or the copy fails (#177 point 1).
    def test_an_unknown_light_level_of_zero_is_left_out_and_the_copy_completes(self):
        # #177 point 1: x265 states 0,0 when no maximum is given. Matroska readers drop it, so it is not written.
        # Intermediate MP4 for this variant.
        mp4 = self.folder / 'unknown.mp4'
        # Same encode as setUpClass, but max-cll=0,0.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
                  '-vf', 'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
                  '-c:v', 'libx265', '-x265-params',
                  f'log-level=none:keyint=24:master-display={MASTER}:max-cll=0,0:hdr10=1:repeat-headers=1',
                  '-tag:v', 'hvc1', mp4)
        # Wrap it as MKV like the main fixture.
        source = self.folder / 'unknown.mkv'
        # mkvmerge wraps the MP4 into Matroska.
        media.run('mkvmerge', '-o', source, mp4)
        # Only the mastering message may be reported; the zero light level is ignored.
        found = worker.in_stream_hdr(source, worker.probe(source)['streams'][0])
        # Exactly the mastering message is reported.
        self.assertEqual([item['side_data_type'] for item in found], ['Mastering display metadata'])
        # Check every output container.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Destination file.
                output = self.folder / f'unknown-out.{extension}'
                # The copy must complete without raising.
                worker.remux(source, output, lambda _: None)
                # Read the side data of the finished copy.
                held, _ = container_side_data(output)
                # Mastering box present.
                self.assertIn('Mastering display metadata', held)
                # Light-level box absent.
                self.assertNotIn('Content light level metadata', held)

    # Scenario: mkvpropedit (needed to write Matroska HDR elements) is hidden. Failure means the copy
    # aborts, or the user is not told the details were skipped, or a partial box appears.
    def test_without_mkvpropedit_the_details_are_skipped_and_said_so(self):
        # Keep the real tool finder so every tool but mkvpropedit still resolves.
        real = worker.find_tool
        # Collects progress messages the worker prints.
        lines = []
        # Output MKV for this scenario.
        output = self.folder / 'no-propedit.mkv'
        # Patch find_tool to return None (not found) only for mkvpropedit; the lambda forwards everything else.
        with unittest.mock.patch.object(worker, 'find_tool',
                                        lambda name, dirs: None if name == 'mkvpropedit' else real(name, dirs)):
            # Remux from the MP4 (the details are only in the video, so the container step is needed).
            worker.remux(self.mp4, output, lines.append)
        # The copy still produced a file.
        self.assertTrue(output.exists())
        # And a message told the user why the details were skipped.
        self.assertTrue(any('MKVToolNix is not installed' in line for line in lines), lines)
        # No mastering box was written.
        self.assertNotIn('Mastering display metadata', container_side_data(output)[0])

    # Scenario: ffprobe reports a mastering message with only red_x. Failure means an incomplete message
    # is written as if it were a whole description, or it raises and stops the copy.
    def test_a_message_that_is_not_complete_is_not_written(self):
        # A frame that states only some mastering values (seen in a generated clip of another test) must not stop
        # the copy or be written as a whole description.
        # Fake ffprobe JSON with a single partial message.
        half = json.dumps({'frames': [{'side_data_list': [{'side_data_type': 'Mastering display metadata',
                                                           'red_x': '1/2'}]}]})
        # First stream of the real source.
        stream = worker.probe(self.source)['streams'][0]
        # Make worker.run (the subprocess wrapper) return the fake JSON instead of running ffprobe.
        with unittest.mock.patch.object(worker, 'run', return_value=half):
            # Incomplete data must be discarded: empty list.
            self.assertEqual(worker.in_stream_hdr(self.source, stream), [])

    # Scenario: remux a file that already carries the container boxes. Failure means the values are written
    # twice or the second copy loses them.
    def test_a_copy_that_already_states_them_is_left_as_it_is(self):
        # First copy writes the boxes.
        first = self.remux('again-source.mkv')
        # Second copy goes to MP4.
        again = self.folder / 'again.mp4'
        # Copy the Matroska output into MP4.
        worker.remux(first, again, lambda _: None)
        # Nothing more is found in the stream because the container already states it.
        self.assertEqual(worker.in_stream_hdr(first, worker.probe(first)['streams'][0]), [])
        # The MP4 still has the mastering box carried over.
        self.assertIn('Mastering display metadata', container_side_data(again)[0])

    # Scenario: convert a file with mastering details to Dolby Vision generated from HDR10. Failure means
    # the staging-precision check wrongly rejects the conversion (F8: Matroska decimals versus MP4 steps of
    # 1/50000). Skipped unless both helper tools exist.
    # Scenario in the body: a conversion of a file with mastering details completes (F8). Needs dovi_tool and hdr10plus_tool.
    @unittest.skipUnless(worker.shutil.which('dovi_tool') and worker.shutil.which('hdr10plus_tool'),
                         'dovi_tool and hdr10plus_tool are needed')
    # Test method: the conversion keeps the mastering details (see the scenario above).
    def test_a_conversion_of_a_file_with_mastering_details_completes(self):
        # F8: Matroska states mastering values as decimals, the staging MP4 in steps of 1/50000.
        # MKV that already states the mastering details.
        stated = self.remux('stated.mkv')
        # Test both MP4-family outputs.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Destination of the conversion.
                output = self.folder / f'converted.{extension}'
                # Ask for Dolby Vision to be generated from the HDR10 stream (stream 0).
                worker.remux(stated, output, lambda _: None,
                             hdr_conversions={0: hdr.normalize_ops({'generate_dolby_vision': 'hdr10'})})
                # Read back the converted file's side data.
                held, video = container_side_data(output)
                # Mastering box survived the conversion.
                self.assertIn('Mastering display metadata', held)
                # The Dolby Vision configuration record was added.
                self.assertIn('DOVI configuration record', held)


# Allows running this file directly with python3.
if __name__ == '__main__':
    # unittest.main runs the classes above.
    unittest.main()
