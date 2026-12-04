# Review R19-A, S2: H.264 and HEVC are always converted to a plain stream by name before the shape reads.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A clip whose first picture is a unit of 256 to 511 bytes. In an MP4 or MOV its 4-byte length then looks like a start
code, so FFmpeg's raw writer, left to guess, writes the stream unconverted and nothing can be read from it."""
from fractions import Fraction
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lossless
import media_fixtures as media
import picture_shapes
import remux_helper as worker

READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('libx265'))
FFPROBE = worker.tool('ffprobe')


def first_unit_length(path):
    data = Path(path).read_bytes()
    where = data.index(b'mdat') + 4
    return struct.unpack('>I', data[where:where + 4])[0]


def tiny_first_picture(folder, codec):
    """A 720x576 clip, pixel shape 64:45, whose first stored unit is the picture itself, 256 to 511 bytes long."""
    name = folder / ('first-small-' + codec + ('.mov' if codec == 'hevc' else '.mp4'))
    common = ('-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'smptebars=size=720x576:rate=25', '-t', '2', '-vf',
              'format=yuv420p,setsar=64/45')
    if codec == 'hevc':
        media.run(media.FFMPEG, *common, '-c:v', 'libx265', '-x265-params', 'info=0:log-level=error:keyint=25',
                  '-tag:v', 'hvc1', name)
    else:
        # x264 always writes a text message first; it is taken out so the picture is the first unit.
        media.run(media.FFMPEG, *common, '-c:v', 'libx264', '-crf', '40', '-x264-params', 'keyint=25:log-level=error',
                  '-bsf:v', 'filter_units=remove_types=6', name)
    return name


@unittest.skipUnless(READY, 'FFmpeg with x264 and x265 is needed')
class FirstPictureOf256To511Bytes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {codec: tiny_first_picture(cls.folder, codec) for codec in ('hevc', 'h264')}

    def test_the_clips_really_start_with_a_unit_of_the_troublesome_size(self):
        for codec, clip in self.clips.items():
            self.assertTrue(256 <= first_unit_length(clip) <= 511, (codec, first_unit_length(clip)))

    def test_raw_key_shapes_reads_the_stream(self):
        for codec, clip in self.clips.items():
            with self.subTest(codec=codec):
                shapes = picture_shapes.raw_key_shapes(media.FFMPEG, codec, FFPROBE, clip, 0)
                self.assertEqual([shape[2] for shape in shapes], [Fraction(64, 45)] * 2)

    def test_a_join_check_does_not_refuse_a_file_whose_video_states_its_shape(self):
        for codec, clip in self.clips.items():
            with self.subTest(codec=codec):
                worker.refuse_container_only_shapes([clip], [worker.probe(clip)])

    def test_a_lossless_run_reads_the_pixel_shape_the_video_states(self):
        for codec, clip in self.clips.items():
            with self.subTest(codec=codec):
                video = next(stream for stream in worker.probe(clip)['streams'] if stream['codec_type'] == 'video')
                # The statement is read from the headers themselves, field by field (D-144).
                self.assertEqual(set(lossless.aspect_signals(media.FFMPEG, clip, video['index'])), {(255, 64, 45)})


if __name__ == '__main__':
    unittest.main()
