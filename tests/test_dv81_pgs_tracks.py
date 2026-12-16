# Changing Dolby Vision 7 to 8.1 in a file that also has bitmap (PGS) subtitle tracks, one of them empty (#595, #596, #597, D-442).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

A real UHD disc rip with four PGS subtitle tracks (one with no subtitles in it) used to fail the 7 to 8.1 job in the checks:
the subtitle tracks seemed to change their picture size and the empty one seemed to change its start time. The file here is
made small: a one second Dolby Vision 7 clip, a PGS track with subtitles in it, a PGS track with none and a second PGS track
with subtitles. Needs FFmpeg with x265 and the real dovi_tool (skipped when absent). Nothing is played."""
import os
import struct
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr
import media_fixtures as media
import remux_helper as worker
from test_dv81_worker import READY, REAL_DOVI, make_profile_7_clip, ops


def segment(pts, kind, payload):
    # One PGS segment: 'PG', the time (90 kHz units), a decoding time of 0, the kind and the size, then the payload.
    return b'PG' + struct.pack('>IIBH', pts, 0, kind, len(payload)) + payload


def display_set(milliseconds):
    # A tiny but complete PGS picture (2 by 1 pixels on a 1920 by 1080 screen) shown at the given time.
    pts = milliseconds * 90
    pcs = struct.pack('>HHBHBBBB', 1920, 1080, 0x10, 1, 0x80, 0, 0, 1) + struct.pack('>HBBHH', 0, 0, 0, 100, 100)
    wds = struct.pack('>BBHHHH', 1, 0, 100, 100, 2, 1)
    pds = struct.pack('>BB', 0, 0) + bytes([1, 235, 128, 128, 255])
    rle = bytes([1, 1, 0, 0])
    ods = struct.pack('>HBB', 0, 0, 0xC0) + (len(rle) + 4).to_bytes(3, 'big') + struct.pack('>HH', 2, 1) + rle
    return b''.join(segment(pts, kind, body) for kind, body in
                    ((0x16, pcs), (0x17, wds), (0x14, pds), (0x15, ods), (0x80, b'')))


def clear_screen(milliseconds):
    # The picture that takes the subtitle away again.
    pts = milliseconds * 90
    pcs = struct.pack('>HHBHBBBB', 1920, 1080, 0x10, 2, 0x00, 0, 0, 0)
    return segment(pts, 0x16, pcs) + segment(pts, 0x80, b'')


def packet_hashes(path, index):
    # The SHA-256 of every packet of one track, in order.
    text = worker.run(worker.tool('ffprobe'), '-v', 'error', '-select_streams', str(index), '-show_packets',
                      '-show_entries', 'packet=data_hash', '-show_data_hash', 'sha256', '-of', 'csv=p=0', str(path))
    return text.split()


@unittest.skipUnless(READY, 'FFmpeg with x265 and the real dovi_tool are needed')
class SubtitleTracksSurviveTheChange(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        # Long enough that the first subtitle comes after the part of the file FFprobe looks at when it opens it (#595).
        clip = make_profile_7_clip(cls.scratch, 'fel_orig.bin', seconds=30)
        first, second = cls.scratch / 'first.sup', cls.scratch / 'second.sup'
        first.write_bytes(display_set(20000) + clear_screen(20400) + display_set(24000) + clear_screen(24400))
        second.write_bytes(display_set(22000) + clear_screen(22400))
        # Track order: video, subtitles, an empty subtitle track (its packets are all dropped on the way in), subtitles.
        cls.source = cls.scratch / 'source.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-i', first, '-i', first, '-i', second,
                  '-map', '0:v', '-map', '1:s', '-map', '2:s', '-map', '3:s', '-c', 'copy', '-bsf:s:1', 'noise=drop=1', cls.source)

    def run_job(self, name, **keys):
        output = self.scratch / name
        with unittest.mock.patch.dict(os.environ, {'MEEDYA_DOVI_TOOL': REAL_DOVI}):
            worker.remux(self.source, output, lambda _: None, hdr_conversions={0: ops(accept_fel_loss=True, **keys)})
        return output

    def test_the_source_really_has_an_empty_subtitle_track(self):
        self.assertEqual([len(packet_hashes(self.source, index)) > 0 for index in (1, 2, 3)], [True, False, True])

    def test_the_job_saves_and_every_subtitle_track_is_kept_exactly(self):
        output = self.run_job('changed.mkv')
        record = worker.dovi_side_data(worker.probe(output)['streams'][0])
        self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 1))
        self.assertEqual(len(worker.probe(output)['streams']), 4)
        for index in (1, 2, 3):
            self.assertEqual(packet_hashes(output, index), packet_hashes(self.source, index), f'track {index + 1}')

    def test_an_empty_subtitle_track_is_left_out_of_the_export_with_a_message_and_the_others_are_exported(self):
        movie = worker.probe(self.source)
        tracks = [stream for stream in movie['streams'] if stream['codec_type'] == 'subtitle']
        folder = Path(tempfile.mkdtemp(dir=self.scratch))
        said = []
        with unittest.mock.patch.object(worker, 'progress', said.append):
            manifest = worker.extract_pgs_sidecars(self.source, movie, tracks, folder)
        self.assertEqual([entry['source_stream_index'] for entry in manifest], [1, 3])
        self.assertEqual(sorted(path.name[:2] for path in folder.iterdir()), ['02', '04'])
        self.assertEqual(len(said), 1)
        self.assertIn('Subtitle track 3 has no subtitles', said[0])

    def test_a_file_whose_only_subtitle_track_is_empty_exports_nothing_and_does_not_fail(self):
        movie = worker.probe(self.source)
        empty = [stream for stream in movie['streams'] if stream['index'] == 2]
        folder = Path(tempfile.mkdtemp(dir=self.scratch))
        with unittest.mock.patch.object(worker, 'progress', lambda _: None):
            self.assertEqual(worker.extract_pgs_sidecars(self.source, movie, empty, folder), [])

    def test_the_frame_rate_the_source_states_is_kept(self):
        output = self.run_job('rate.mkv')
        self.assertEqual(worker.probe(output)['streams'][0]['r_frame_rate'],
                         worker.probe(self.source)['streams'][0]['r_frame_rate'])

    def test_a_full_second_layer_that_was_not_approved_is_refused_before_the_video_is_copied(self):
        output = self.scratch / 'refused.mkv'
        with unittest.mock.patch.dict(os.environ, {'MEEDYA_DOVI_TOOL': REAL_DOVI}), \
                unittest.mock.patch.object(worker, 'run_with_fraction') as copy:
            with self.assertRaises(RuntimeError) as caught:
                worker.remux(self.source, output, lambda _: None, hdr_conversions={0: ops()})
        self.assertIn('full second layer', str(caught.exception))
        copy.assert_not_called()
        self.assertFalse(output.exists())


class TheChecks(unittest.TestCase):
    def track(self, **keys):
        return dict({'index': 5, 'codec_type': 'subtitle', 'codec_name': 'hdmv_pgs_subtitle', 'time_base': '1/1000',
                     'start_time': '0.042000', 'disposition': {}}, **keys)

    def test_an_empty_track_has_no_start_to_compare(self):
        source, output = self.track(), self.track(start_time='0.066000')
        with unittest.mock.patch.object(worker, 'earliest_presentation_time', return_value=None), \
                unittest.mock.patch.object(worker, 'has_packets', return_value=False):
            worker.verify_first_packet_offset('a', source, 'b', output)

    def test_a_track_that_lost_its_packets_still_fails(self):
        source, output = self.track(), self.track(start_time='0.066000')
        with unittest.mock.patch.object(worker, 'earliest_presentation_time', side_effect=['4.2', None]), \
                unittest.mock.patch.object(worker, 'has_packets', return_value=True):
            with self.assertRaises(RuntimeError):
                worker.verify_first_packet_offset('a', source, 'b', output)

    def test_a_subtitle_size_found_by_the_probe_is_not_a_change_but_a_different_one_is(self):
        def streams(**keys):
            return {'streams': [dict(self.track(), index=0, **keys)], 'format': {'format_name': 'matroska,webm'}, 'chapters': []}
        worker.verify_metadata(streams(), streams(width=1920, height=1080))
        with self.assertRaises(RuntimeError):
            worker.verify_metadata(streams(width=1280, height=720), streams(width=1920, height=1080))


if __name__ == '__main__':
    unittest.main()
