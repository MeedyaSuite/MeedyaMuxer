# Build 84 P17: the HDR frame sample must still find frames in a film that starts on an open group of pictures.
# What this file is for: the owner's 16 GB film returned NO decoded frames from the first 24 packets (its first pictures lean on
# earlier ones that are not in the file), so the HDR10+ on its first video track was never seen and "Remove HDR10+ Metadata"
# said "No HDR10+ metadata". The sample now reads four times as many packets and keeps the first `count` decoded frames, and an
# empty sample is not counted as a complete scan. Mock probe output only; the owner's file is never read here.
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import remux_helper as helper  # noqa: E402


class SamplingTests(unittest.TestCase):
    # The call asks ffprobe for four times the wanted number of packets and trims the answer to the wanted count.
    def test_reads_more_packets_and_trims(self):
        frames = [{'side_data_list': []} for _ in range(40)]
        with mock.patch.object(helper, 'run_with_timeout', return_value=json.dumps({'frames': frames})) as run, \
                mock.patch.object(helper, 'tool', return_value='ffprobe'):
            got = helper.sample_video_frames('/x.mkv', 0, 24)
        self.assertEqual(len(got), 24)
        self.assertIn('%+#96', run.call_args[0])

    # No decoded frames at all: the analysis is marked incomplete, so no format is wrongly reported as absent.
    def test_empty_sample_is_incomplete(self):
        stream = {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'profile': 'Main 10', 'pix_fmt': 'yuv420p10le',
                  'width': 3836, 'height': 2070, 'avg_frame_rate': '24000/1001', 'color_transfer': 'smpte2084',
                  'color_primaries': 'bt2020', 'color_space': 'bt2020nc', 'side_data_list': [], 'disposition': {}}
        movie = {'streams': [stream], 'format': {'format_name': 'mov,mp4'}}
        with mock.patch.object(helper, 'sample_video_frames', return_value=[]):
            result = helper.analyze_movie_hdr('/x.mp4', movie)
        self.assertNotIn('strip-hdr10plus', result[0]['eligible'])
        self.assertIn('could not be sampled', result[0]['reasons']['strip-hdr10plus'])


if __name__ == '__main__':
    unittest.main()
