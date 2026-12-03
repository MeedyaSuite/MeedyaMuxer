# Check HDR10 details in joins, in H.264, and where they change during a file (#193, D-097).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg (x264 and x265), MKVToolNix and Apple's AVFoundation on small generated 10-bit PQ clips whose HDR10
details are inside the video only (or, where a test says so, also in the MKV's own tags). Nothing is played; no
player is tried with the written boxes, only the framework that reads them."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr
import media_fixtures as media
import remux_helper as worker

ONE = 'G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)'
TWO = 'G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(4000000,50)'
READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and shutil.which('mkvmerge') and shutil.which('mkvpropedit'))
SWIFTC = shutil.which('swiftc')
_checker = []


def checker():
    """Apple's reader of the details, built once from tests/hdr_box_check.swift."""
    if not _checker:
        folder = tempfile.TemporaryDirectory(prefix='hdrbox-')
        _checker.append(folder)
        binary = Path(folder.name, 'hdr_box_check')
        built = subprocess.run((SWIFTC, '-parse-as-library', '-O', '-module-cache-path', str(Path(folder.name, 'c')),
                                str(Path(__file__).resolve().parent / 'hdr_box_check.swift'), '-o', str(binary)),
                               capture_output=True, text=True)
        if built.returncode:
            raise RuntimeError(built.stderr)
        _checker.append(binary)
    return _checker[1]


def apple_reads(path):
    """(mastering bytes, light bytes) as hex strings, or 'none', from AVFoundation."""
    out = subprocess.run((str(checker()), str(path)), capture_output=True, text=True, timeout=120).stdout.split()
    return out[1], out[3]


def expected_boxes(items):
    boxes = dict(hdr.hdr_boxes(items))
    return (boxes[b'mdcv'].hex() if b'mdcv' in boxes else 'none', boxes[b'clli'].hex() if b'clli' in boxes else 'none')


def make_raw(path, codec, master, light, number, seconds=2):
    """A raw stream whose HDR10 messages are inside the video; no container states them."""
    if codec == 'hevc':
        parameters = ('-c:v', 'libx265', '-x265-params',
                      f'log-level=none:keyint=24:master-display={master}:max-cll={light}:hdr10=1:'
                      'repeat-headers=1:info=0')
    else:
        # x264 reads the light level first; after the mastering display it is dropped.
        parameters = ('-c:v', 'libx264', '-x264-params', f'cll={light}:mastering-display={master}:keyint=24')
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f'testsrc2=s=320x180:r=24:d={seconds},hue=h={number * 60}', '-vf',
              'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
              *parameters, '-f', codec, path)
    return path


def make_clip(folder, name, codec, master, light, number):
    raw = make_raw(folder / f'{name}.{codec}', codec, master, light, number)
    clip = folder / f'{name}.mkv'
    # From a raw stream, so that the setup data holds no copy of the messages and two clips can be joined.
    media.run('mkvmerge', '-o', clip, '--default-duration', '0:24fps', raw)
    return clip


def video_of(path):
    movie = worker.probe(path)
    return next(s for s in movie['streams'] if s['codec_type'] == 'video')


def held(path):
    """What a file's own tags state: {side data type: item}."""
    return {item['side_data_type']: item for item in video_of(path).get('side_data_list', [])
            if item['side_data_type'] in worker.HDR_STREAM_ITEMS}


def frames(path):
    text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                           'stream=nb_read_packets', '-of', 'json', str(path)), capture_output=True, text=True).stdout
    return int(json.loads(text)['streams'][0]['nb_read_packets'])


@unittest.skipUnless(READY, 'FFmpeg with x264 and x265, and MKVToolNix, are needed')
class Hdr10Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name)
        cls.a = make_clip(cls.folder, 'a', 'hevc', ONE, '1000,400', 0)
        cls.a2 = make_clip(cls.folder, 'a2', 'hevc', ONE, '1000,400', 1)
        cls.b = make_clip(cls.folder, 'b', 'hevc', TWO, '500,200', 2)
        cls.h264 = make_clip(cls.folder, 'h264', 'h264', ONE, '1000,400', 3)
        cls.h264b = make_clip(cls.folder, 'h264b', 'h264', ONE, '1000,400', 4)
        # One clip whose details change halfway: two encodes with different values appended.
        cls.changing = cls.folder / 'changing.mkv'
        media.run('mkvmerge', '-o', cls.changing, cls.a, '+', cls.b)
        cls.items = worker.in_stream_hdr(cls.a, video_of(cls.a))
        cls.items_h264 = worker.in_stream_hdr(cls.h264, video_of(cls.h264))
        cls.count = 0

    def run_job(self, function, job):
        out = io.StringIO()
        failed = None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                function(job)
            except SystemExit:
                failed = str(report.call_args.args[1]) if report.call_args else 'failed'
        return out.getvalue(), failed

    def target(self, extension):
        type(self).count += 1
        return self.folder / f'out{self.count}{extension}'

    def join(self, clips, extension):
        output = self.target(extension)
        text, failed = self.run_job(worker.run_join_job, {'sources': [str(c) for c in clips],
                                                          'destination': str(output)})
        return output, text, failed

    def remux(self, source, extension):
        output = self.target(extension)
        lines = []
        worker.remux(source, output, lines.append)
        return output, '\n'.join(lines)

    def assert_written(self, path, items, apple=True):
        """The file's own tags state exactly these items; where it is MP4 or MOV, Apple's reader gives the boxes."""
        got = held(path)
        self.assertEqual({kind for kind in got}, {item['side_data_type'] for item in items})
        self.assertEqual(worker.hdr_key(got.values()), worker.hdr_key(items))
        if apple and Path(path).suffix in {'.mp4', '.mov'}:
            self.assertEqual(apple_reads(path), expected_boxes(items))

    def test_the_messages_of_a_track_are_read_from_its_units(self):
        sets = worker.stream_hdr_sets(self.a, video_of(self.a))
        self.assertEqual((len(sets['mastering']), len(sets['light'])), (1, 1))
        sets = worker.stream_hdr_sets(self.changing, video_of(self.changing))
        self.assertEqual((len(sets['mastering']), len(sets['light'])), (2, 2))
        self.assertEqual(worker.hdr_changes(sets), 2)
        sets = worker.stream_hdr_sets(self.h264, video_of(self.h264))
        self.assertEqual((len(sets['mastering']), len(sets['light'])), (1, 1))

    def test_a_payload_with_emulation_prevention_and_long_sizes_is_read(self):
        # 00 00 03 01 holds the bytes 00 00 01; a size of 255 + 2 is 257 bytes long.
        unit = bytes((6, 137, 6, 0, 0, 3, 1, 5, 6, 7, 144, 4, 3, 232, 1, 144, 0x80))
        self.assertEqual(worker.sei_hdr_payloads(unit, 1),
                         [('mastering', bytes((0, 0, 1, 5, 6, 7))), ('light', bytes((3, 232, 1, 144)))])
        long = bytes((6, 255, 2, 255, 2)) + bytes(257) + bytes((0x80,))
        self.assertEqual(worker.sei_hdr_payloads(long, 1), [])
        self.assertEqual(worker.sei_hdr_payloads(bytes((0x4e, 1, 137, 2, 9, 9, 0x80)), 2), [('mastering', bytes((9, 9)))])
        # A size that runs past the unit stops the read; it does not raise.
        self.assertEqual(worker.sei_hdr_payloads(bytes((6, 137, 200, 1, 2)), 1), [])

    def test_h264_details_are_found_and_written_in_every_output(self):
        self.assertEqual({item['side_data_type'] for item in self.items_h264}, set(worker.HDR_STREAM_ITEMS))
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, text = self.remux(self.h264, extension)
                self.assert_written(output, self.items_h264)
                self.assertIn('Wrote the HDR10 details', text)

    def test_two_clips_with_the_same_details_join_to_every_output_with_them(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, text, failed = self.join([self.a, self.a2], extension)
                self.assertIsNone(failed, text)
                self.assertEqual(frames(output), 2 * frames(self.a))
                self.assert_written(output, self.items)
                self.assertIn('Wrote the HDR10 details', text)

    def test_h264_clips_join_with_their_details(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                output, text, failed = self.join([self.h264, self.h264b], extension)
                self.assertIsNone(failed, text)
                self.assert_written(output, self.items_h264)

    def test_clips_with_different_details_write_none_and_say_so(self):
        # Before this fix an MP4 or MOV join wrote the first clip's details for the whole file.
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, text, failed = self.join([self.a, self.b], extension)
                self.assertIsNone(failed, text)
                self.assertEqual(frames(output), frames(self.a) + frames(self.b))
                self.assertEqual(held(output), {})
                self.assertIn('state different HDR10 details inside their video track 1, so none is written', text)
                self.assertNotIn('Wrote the HDR10 details', text)
                if extension != '.mkv':
                    self.assertEqual(apple_reads(output), ('none', 'none'))

    def test_clips_whose_own_tags_differ_are_refused(self):
        first, second = self.folder / 'tagged1.mkv', self.folder / 'tagged2.mkv'
        shutil.copy(self.a, first)
        shutil.copy(self.b, second)
        worker.write_mkv_hdr(first, {1: worker.in_stream_hdr(self.a, video_of(self.a))}, lambda line: None)
        worker.write_mkv_hdr(second, {1: worker.in_stream_hdr(self.b, video_of(self.b))}, lambda line: None)
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                output, text, failed = self.join([first, second], extension)
                self.assertIn('state different HDR10 details.', failed or '')
                self.assertFalse(output.exists())
        # The same details in both tags join as before and keep them.
        twin = self.folder / 'tagged3.mkv'
        shutil.copy(first, twin)
        output, text, failed = self.join([first, twin], '.mp4')
        self.assertIsNone(failed, text)
        self.assertEqual(worker.hdr_key(held(output).values()), worker.hdr_key(held(first).values()))

    def test_tagged_and_untagged_clips_with_the_same_details_join_206(self):
        # One clip states the details in its tags, the other only inside its video (what a plain copy leaves).
        tagged = self.folder / 'mixed-tagged.mkv'
        shutil.copy(self.a, tagged)
        worker.write_mkv_hdr(tagged, {1: worker.in_stream_hdr(self.a, video_of(self.a))}, lambda line: None)
        remuxed = self.folder / 'mixed-remuxed.mp4'
        worker.remux(self.a, remuxed, lambda line: None)
        for clips, extension in (([tagged, self.a2], '.mkv'), ([self.a2, tagged], '.mkv'),
                                 ([remuxed, self.a2], '.mp4')):
            with self.subTest(clips=[clip.name for clip in clips], extension=extension):
                output, text, failed = self.join(clips, extension)
                self.assertIsNone(failed, text)
                self.assertEqual(frames(output), 2 * frames(self.a))
                # Stated in the file's tags or inside its video, the details are the clips' own.
                self.assertEqual(worker.hdr_key(held(output).values()) or worker.hdr_key(
                    worker.in_stream_hdr(output, video_of(output))), worker.hdr_key(self.items))

    def test_tagged_and_untagged_clips_with_different_details_are_refused_before_any_work_206(self):
        tagged = self.folder / 'mixed-tagged-b.mkv'
        shutil.copy(self.a, tagged)
        worker.write_mkv_hdr(tagged, {1: worker.in_stream_hdr(self.a, video_of(self.a))}, lambda line: None)
        for function in (worker.run_join_check, worker.run_join_job):
            with self.subTest(function=function.__name__), \
                    patch.object(worker, 'build_join', side_effect=AssertionError('the join was started')):
                output = self.target('.mkv')
                text, failed = self.run_job(function, {'sources': [str(tagged), str(self.b)],
                                                       'destination': str(output)})
                self.assertIn('state different HDR10 details.', failed or '', text)
                self.assertFalse(output.exists())

    def test_details_that_change_during_a_file_are_not_written_as_its_own(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, text = self.remux(self.changing, extension)
                self.assertEqual(held(output), {})
                self.assertIn('inside video track 1 change during the file (2 different sets), so none is written',
                              text)
                self.assertEqual(frames(output), frames(self.changing))

    def test_a_join_of_a_clip_with_changing_details_says_so_and_writes_none(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                output, text, failed = self.join([self.changing, self.a2], extension)
                self.assertIsNone(failed, text)
                self.assertEqual(held(output), {})
                self.assertIn('change during the clip, so none is written', text)

    def test_without_mkvpropedit_an_mkv_join_says_the_details_are_not_written(self):
        original = worker.mkv_tool_path
        with patch.object(worker, 'mkv_tool_path',
                          side_effect=lambda name: None if name == 'mkvpropedit' else original(name)):
            output, text, failed = self.join([self.a, self.a2], '.mkv')
        self.assertIsNone(failed, text)
        self.assertIn('MKVToolNix is not installed, so the HDR10 details found inside the video are not written', text)
        self.assertEqual(held(output), {})

    def test_a_join_without_hdr_is_unchanged(self):
        clip = media.make_clip(self.folder / 'sdr.mkv', media.H264, 0, seconds=2)
        other = media.make_clip(self.folder / 'sdr2.mkv', media.H264, 1, seconds=2)
        output, text, failed = self.join([clip, other], '.mp4')
        self.assertIsNone(failed, text)
        self.assertNotIn('HDR10', text)


if __name__ == '__main__':
    unittest.main()
