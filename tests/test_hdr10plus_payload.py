# Check the bytes of the HDR10+ message MeedyaMuxer writes against the bytes hdr10plus_tool writes for the same numbers.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

MeedyaMuxer writes its own HDR10+ messages (so the video's pictures, order and times stay exactly as they were). The proof that
the bytes are right is that the independent tool hdr10plus_tool, given the same numbers, writes the same bytes, and that it reads
our bytes back as the numbers we meant. The fixed-layout cases need no tool; the comparison cases use the real hdr10plus_tool and
FFmpeg with x265 (skipped when absent)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_measure as measure
import hdr_metadata as hdr
import media_fixtures as media
from embedded_captions import split_sei

REAL_PLUS = '/opt/homebrew/bin/hdr10plus_tool'
READY = bool(media.FFMPEG and media.has_encoder('libx265')) and os.path.exists(REAL_PLUS)

# Two scenes' numbers (0.1-nit units), as scene_statistics would give them.
LUMINANCE = [
    {'AverageRGB': 1234, 'MaxScl': [4000, 5000, 6000],
     'LuminanceDistributions': {'DistributionIndex': [1, 5, 10, 25, 50, 75, 90, 95, 99],
                                'DistributionValues': [10, 0, 255, 300, 800, 1500, 2500, 3500, 5900]}},
    {'AverageRGB': 70000, 'MaxScl': [100000, 99999, 0],
     'LuminanceDistributions': {'DistributionIndex': [1, 5, 10, 25, 50, 75, 90, 95, 99],
                                'DistributionValues': [1, 0, 255, 2, 3, 99999, 100000, 100000, 100000]}}]


class Layout(unittest.TestCase):
    def test_length_and_fixed_fields(self):
        payload = measure.t35_payload(LUMINANCE[0])
        self.assertEqual(len(payload), 49)
        self.assertTrue(payload.startswith(hdr.HDR10PLUS_T35))
        # The version byte follows the identifier bytes.
        self.assertEqual(payload[6], 1)
        # Recognised as HDR10+ by the existing reader.
        self.assertTrue(hdr._is_hdr10plus(4, payload))

    def test_a_number_that_does_not_fit_is_refused(self):
        bad = dict(LUMINANCE[0], AverageRGB=1 << 17)
        with self.assertRaises(ValueError):
            measure.t35_payload(bad)

    def test_the_sei_unit_shares_the_pictures_temporal_id(self):
        payload = measure.t35_payload(LUMINANCE[0])
        for slice_header in (b'\x26\x01', b'\x02\x02', b'\x02\x03'):
            unit = hdr.hdr10plus_sei(payload, slice_header + b'\x00')
            self.assertEqual(unit[0], 0x4E)
            self.assertEqual(unit[1], slice_header[1] & 7)
            self.assertEqual(hdr.nal_type(unit), hdr.PREFIX_SEI)
            self.assertEqual(hdr.hdr10plus_payloads([unit]), [payload])
        # A slice on another layer is not edited.
        with self.assertRaises(ValueError):
            hdr.hdr10plus_sei(payload, b'\x26\x09\x00')


@unittest.skipUnless(READY, 'FFmpeg with x265 and hdr10plus_tool are needed')
class AgainstHdr10PlusTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        # 10 pictures, no B-frames (so decode order is display order), PQ BT.2020.
        cls.mp4 = cls.scratch / 'clip.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
                  '-vf', 'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
                  '-frames:v', '10', '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params', 'log-level=none:bframes=0:keyint=5', cls.mp4)
        cls.hevc = cls.scratch / 'clip.hevc'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.mp4, '-c:v', 'copy', '-bsf:v', 'hevc_mp4toannexb',
                  '-f', 'hevc', cls.hevc)

    # The numbers of scene 0 for pictures 0 to 5 and scene 1 for the rest, as the JSON hdr10plus_tool reads.
    def json_for(self):
        entries = []
        for k in range(10):
            scene = 0 if k < 6 else 1
            first = 0 if k < 6 else 6
            entries.append({'LuminanceParameters': LUMINANCE[scene], 'NumberOfWindows': 1, 'TargetedSystemDisplayMaximumLuminance': 0,
                            'SceneFrameIndex': k - first, 'SceneId': scene, 'SequenceFrameIndex': k})
        return {'JSONInfo': {'HDR10plusProfile': 'A', 'Version': '1.0'}, 'SceneInfo': entries,
                'SceneInfoSummary': {'SceneFirstFrameIndex': [0, 6], 'SceneFrameNumbers': [6, 4]},
                'ToolInfo': {'Tool': 'test', 'Version': '0'}}

    def test_our_bytes_are_the_tools_bytes(self):
        path = self.scratch / 'numbers.json'
        path.write_text(json.dumps(self.json_for()))
        out = self.scratch / 'injected.hevc'
        media.run(REAL_PLUS, 'inject', '-i', self.hevc, '-j', path, '-o', out)
        units = hdr.split_annexb(out.read_bytes())
        found = [unit for unit in units if hdr.nal_type(unit) == hdr.PREFIX_SEI and hdr.hdr10plus_payloads([unit])]
        self.assertEqual(len(found), 10)
        for k, unit in enumerate(found):
            wanted = measure.t35_payload(LUMINANCE[0 if k < 6 else 1])
            # The payload bytes, and the whole unit (temporal id 0 in these pictures).
            self.assertEqual(hdr.hdr10plus_payloads([unit]), [wanted], k)
            self.assertEqual(unit, hdr.encode_sei_nal(b'\x4e\x01', [(4, wanted)]), k)

    def test_the_tool_reads_our_messages_as_the_numbers_we_meant(self):
        # Put our message into every picture of the MP4 with the project's own writer, then ask hdr10plus_tool to read them.
        layout = hdr.read_video_track(self.mp4)
        length = layout['length_size']
        out = self.scratch / 'ours.mp4'
        hdr.rewrite_mp4_samples(
            self.mp4, out,
            lambda k, sample: hdr.transform_sample(sample, length, {'strip_dolby_vision': False, 'strip_hdr10plus': False},
                                                   None, plus=measure.t35_payload(LUMINANCE[0 if k < 6 else 1]))[0],
            None)
        raw = self.scratch / 'ours.hevc'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', out, '-c:v', 'copy', '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', raw)
        extracted = self.scratch / 'extracted.json'
        media.run(REAL_PLUS, 'extract', '-i', raw, '-o', extracted)
        got = json.loads(extracted.read_text())['SceneInfo']
        self.assertEqual(len(got), 10)
        for k, entry in enumerate(got):
            self.assertEqual(entry['LuminanceParameters'], LUMINANCE[0 if k < 6 else 1], k)


if __name__ == '__main__':
    unittest.main()
