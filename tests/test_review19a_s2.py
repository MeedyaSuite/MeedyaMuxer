# Review R19-A, S2: H.264 and HEVC are always converted to a plain stream by name before the shape reads.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A clip whose first picture is a unit of 256 to 511 bytes. In an MP4 or MOV its 4-byte length then looks like a start
code, so FFmpeg's raw writer, left to guess, writes the stream unconverted and nothing can be read from it."""
# Fraction holds exact ratios such as 64/45 without rounding.
from fractions import Fraction
# Path builds file paths portably.
from pathlib import Path
# struct.unpack reads fixed-width binary fields from the MP4 bytes.
import struct
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives scratch folders that are deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so media_fixtures is found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module under test: reads the pixel-shape signals straight from the video headers.
import lossless
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Module under test: reads the shape of each key picture from a raw stream.
import picture_shapes
# Worker module under test: probing and the join-time shape refusal.
import remux_helper as worker

# True only when FFmpeg has both the x264 (H.264) and x265 (HEVC) encoders; otherwise the tests are skipped.
READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('libx265'))
# Path of ffprobe as the worker resolves it, so the tests use the same binary the app does.
FFPROBE = worker.tool('ffprobe')


# Test helper. Returns the 4-byte big-endian length that starts the first stored unit in a clip's mdat box
# (the MP4 media-data atom), so a test can prove the clip really has a unit of the troublesome size.
def first_unit_length(path):
    # Read the whole clip into memory; test clips are tiny.
    data = Path(path).read_bytes()
    # Find the 'mdat' box name and step past its 4 letters; the first sample's length field follows directly.
    where = data.index(b'mdat') + 4
    # '>I' means big-endian unsigned 32-bit integer, the width of an MP4 length prefix.
    return struct.unpack('>I', data[where:where + 4])[0]


# Test helper. Generates a clip whose first stored unit is the picture itself and is 256 to 511 bytes long, the size
# that makes a length prefix look like a start code. Returns the file path. Takes the scratch folder and 'hevc' or 'h264'.
def tiny_first_picture(folder, codec):
    """A 720x576 clip, pixel shape 64:45, whose first stored unit is the picture itself, 256 to 511 bytes long."""
    # HEVC goes in a .mov and H.264 in a .mp4, so both container families are exercised.
    name = folder / ('first-small-' + codec + ('.mov' if codec == 'hevc' else '.mp4'))
    # FFmpeg arguments shared by both codecs: quiet, no stdin, overwrite, synthetic SMPTE colour bars at PAL size, 2 seconds,
    # and a pixel shape (setsar) of 64:45 so the shape read has a known answer.
    common = ('-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'smptebars=size=720x576:rate=25', '-t', '2', '-vf',
              'format=yuv420p,setsar=64/45')
    # HEVC branch.
    if codec == 'hevc':
        # Encode with x265 at 25-frame key spacing; tag hvc1 is the form QuickTime accepts for HEVC.
        media.run(media.FFMPEG, *common, '-c:v', 'libx265', '-x265-params', 'info=0:log-level=error:keyint=25',
                  '-tag:v', 'hvc1', name)
    # H.264 branch.
    else:
        # x264 always writes a text message first; it is taken out so the picture is the first unit.
        # Encode with x264 at a very low quality (crf 40) so the picture is small; the filter_units bitstream filter drops
        # NAL type 6 (the SEI text message) so the picture becomes the first unit.
        media.run(media.FFMPEG, *common, '-c:v', 'libx264', '-crf', '40', '-x264-params', 'keyint=25:log-level=error',
                  '-bsf:v', 'filter_units=remove_types=6', name)
    # Hand back the generated clip path.
    return name


# Protects the rule (review R19-A S2) that H.264 and HEVC are always converted to a plain stream by name before the
# shape is read. When the first unit is 256 to 511 bytes its MP4 length prefix looks like a start code, FFmpeg's raw
# writer guesses wrong, and no shape can be read, so joins and lossless runs would mis-handle the file.
# Skipped when x264 or x265 is missing.
@unittest.skipUnless(READY, 'FFmpeg with x264 and x265 is needed')
class FirstPictureOf256To511Bytes(unittest.TestCase):
    # Runs once for the class so the slow clip generation is shared by all four tests.
    @classmethod
    # Creates one scratch folder and one clip per codec.
    def setUpClass(cls):
        # A scratch folder that outlives single tests but not the class.
        folder = tempfile.TemporaryDirectory()
        # Delete the folder when the class finishes, even if a test failed.
        cls.addClassCleanup(folder.cleanup)
        # Keep the folder path for the tests.
        cls.folder = Path(folder.name)
        # Dictionary mapping codec name to its generated clip.
        cls.clips = {codec: tiny_first_picture(cls.folder, codec) for codec in ('hevc', 'h264')}

    # Scenario: measure each clip's first unit. Expectation: 256 to 511 bytes. A failure means the fixture no longer
    # reproduces the trouble, so the other tests would pass for the wrong reason.
    def test_the_clips_really_start_with_a_unit_of_the_troublesome_size(self):
        # Check both codecs.
        for codec, clip in self.clips.items():
            # Size is in the troublesome range; the (codec, size) tuple is the failure message.
            self.assertTrue(256 <= first_unit_length(clip) <= 511, (codec, first_unit_length(clip)))

    # Scenario: ask picture_shapes.raw_key_shapes to read each clip. Expectation: two key pictures, both with the stated
    # shape 64:45. A failure means the stream was written unconverted and nothing could be read from it.
    def test_raw_key_shapes_reads_the_stream(self):
        # Check both codecs.
        for codec, clip in self.clips.items():
            # subTest reports each codec separately instead of stopping at the first failure.
            with self.subTest(codec=codec):
                # Read the key-picture shapes; the final 0 is the stream index.
                shapes = picture_shapes.raw_key_shapes(media.FFMPEG, codec, FFPROBE, clip, 0)
                # Element 2 of each shape is the sample aspect ratio; both must equal 64/45 exactly.
                self.assertEqual([shape[2] for shape in shapes], [Fraction(64, 45)] * 2)

    # Scenario: run the join-time refusal on each single clip. Expectation: no exception, because the video itself
    # states its shape. A failure means a normal clip would be wrongly refused for a join.
    def test_a_join_check_does_not_refuse_a_file_whose_video_states_its_shape(self):
        # Check both codecs.
        for codec, clip in self.clips.items():
            # Report each codec separately.
            with self.subTest(codec=codec):
                # Raises if a shape is known only from the container; passing silently is the expected result.
                worker.refuse_container_only_shapes([clip], [worker.probe(clip)])

    # Scenario: read the aspect signals for the video stream of each clip. Expectation: exactly one signal, (255, 64, 45).
    # A failure means a lossless run would copy the wrong pixel shape (decision D-144 says read the headers field by field).
    def test_a_lossless_run_reads_the_pixel_shape_the_video_states(self):
        # Check both codecs.
        for codec, clip in self.clips.items():
            # Report each codec separately.
            with self.subTest(codec=codec):
                # Pick the first stream whose type is video from the ffprobe result; next() takes the first match from the generator.
                video = next(stream for stream in worker.probe(clip)['streams'] if stream['codec_type'] == 'video')
                # The statement is read from the headers themselves, field by field (D-144).
                # 255 is the 'extended SAR' code; 64 and 45 are the ratio. A set must hold only that one tuple.
                self.assertEqual(set(lossless.aspect_signals(media.FFMPEG, clip, video['index'])), {(255, 64, 45)})


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
