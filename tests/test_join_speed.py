# Join speed (#188, docs/plans/issues-187-196.md B2): hash only what is copied, cut by seeking, MKVToolNix passthrough.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix on generated clips. Nothing here reads a recording of the owner's."""
import contextlib
from fractions import Fraction
import io
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

@contextlib.contextmanager
def no_warnings(test, logger):
    """Fails the test when `logger` logs a warning inside the block (assertNoLogs needs Python 3.10; the app's Python is 3.9)."""
    records = []

    class Collect(logging.Handler):
        def emit(self, record):
            records.append(record)
    handler, before = Collect(level=logging.WARNING), logger.level
    logger.addHandler(handler)
    if not logger.isEnabledFor(logging.WARNING):
        logger.setLevel(logging.WARNING)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(before)
    test.assertEqual([record.getMessage() for record in records], [])


READY = bool(media.FFMPEG) and bool(shutil.which('mkvmerge')) and media.has_encoder('libx264')


def make_h264(path, number=0, seconds=4, extra=(), picture='testsrc2', sound=True):
    command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'{picture}' + ('=s=320x180:r=30:d=' if picture == 'testsrc2' else ':s=320x180:r=30:d=') + f'{seconds}' + (f',hue=h={number * 67 % 360}' if picture == 'testsrc2' else '')]
    if sound:
        command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={number + 11}:d={seconds}']
    command += ['-c:v', 'libx264', '-x264-params', ':'.join(['keyint=30', 'min-keyint=30', 'scenecut=0', *extra])]
    if sound:
        command += ['-c:a', 'aac', '-ac', '1']
    media.run(*command, '-fflags', '+bitexact', path)
    return path


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not READY:
            raise unittest.SkipTest('FFmpeg with x264 and MKVToolNix are needed')
        cls.folder = Path(tempfile.mkdtemp(prefix='meedya-speed-'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def join(self, clips, name, trims=None):
        output = self.folder / name
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        if trims:
            job['trims'] = trims
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                self.fail(printed.getvalue()[-3000:])
        return output, printed.getvalue()


class QuickCutTests(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clips = {ext: media.make_clip(cls.folder / f'long.{ext}', seconds=20) for ext in ('mkv', 'mp4')}

    def cut(self, ext, quick):
        source = self.clips[ext]
        folder = self.folder / f'cut-{ext}-{quick}'
        commands = []
        real = worker.run

        def watched(*arguments, **keywords):
            commands.append(arguments)
            return real(*arguments, **keywords)

        with patch.object(worker, 'run', watched):
            if quick:
                output, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(8), Fraction(12), folder)
            else:
                with patch.object(worker, 'seek_window', return_value=None):
                    output, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(8), Fraction(12), folder)
        return output, commands

    def test_the_quick_cut_makes_the_same_section_as_the_whole_file_cut(self):
        for ext in ('mkv', 'mp4'):
            with self.subTest(ext=ext):
                with no_warnings(self, worker.LOG):
                    quick, quick_commands = self.cut(ext, True)
                whole, whole_commands = self.cut(ext, False)
                self.assertTrue(any('-ss' in command for command in quick_commands), 'the quick cut did not seek')
                self.assertFalse(any('-ss' in command for command in whole_commands))
                self.assertEqual(worker.read_clip_packets(quick), worker.read_clip_packets(whole))

    def test_a_file_whose_first_time_is_not_zero_is_cut_the_quick_way_too(self):
        # Television recordings and many camera files start at a later time (#205 item 2).
        offset = self.folder / 'offset.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clips['mkv'], '-c', 'copy',
                  '-output_ts_offset', '7.3', offset)
        self.assertAlmostEqual(float(worker.probe(offset)['format']['start_time']), 7.3, delta=0.05)
        self.clips['offset'] = offset
        with no_warnings(self, worker.LOG):
            quick, commands = self.cut('offset', True)
        whole, _ = self.cut('offset', False)
        self.assertTrue(any('-ss' in command for command in commands), 'the quick cut did not seek')
        self.assertEqual(worker.read_clip_packets(quick), worker.read_clip_packets(whole))

    def test_hashing_only_the_kept_stretch_gives_the_whole_file_hashes(self):
        for ext in ('mkv', 'mp4'):
            with self.subTest(ext=ext):
                source = self.clips[ext]
                full = worker.read_clip_packets(source)
                table = worker.read_clip_packets(source, hashed=False)
                self.assertTrue(all(packet['hash'] is None for track in table.values() for packet in track))
                kept = {0: list(range(240, 360)), 1: list(range(380, 560))}
                calls = []
                real = worker.scan_join_packets
                with patch.object(worker, 'scan_join_packets',
                                  lambda *arguments, **keywords: (calls.append(arguments), real(*arguments, **keywords))[1]):
                    worker.hash_kept(source, table, kept)
                self.assertEqual(len(calls), 1, 'it read the file more than once')
                self.assertIsNotNone(calls[0][3], 'it did not read a window')
                for index, chosen in kept.items():
                    for i in chosen:
                        self.assertEqual(table[index][i]['hash'], full[index][i]['hash'])
                self.assertIsNone(table[0][0]['hash'])

    def test_doubt_about_a_packet_reads_the_whole_file(self):
        source = self.clips['mkv']
        table = worker.read_clip_packets(source, hashed=False)
        table[0][300]['ts'] = None
        calls = []
        real = worker.scan_join_packets
        with patch.object(worker, 'scan_join_packets',
                          lambda *arguments, **keywords: (calls.append(arguments), real(*arguments, **keywords))[1]):
            worker.hash_kept(source, table, {0: [299, 300, 301]})
        self.assertTrue(calls and all(len(call) == 3 for call in calls), 'it read a window although it doubted')
        full = worker.read_clip_packets(source)
        self.assertEqual([table[0][i]['hash'] for i in (299, 300, 301)], [full[0][i]['hash'] for i in (299, 300, 301)])

    def test_a_cut_that_times_cannot_name_reads_the_whole_file(self):
        def stretch(pts, key=False):
            return {'pts': Fraction(pts), 'duration': Fraction(1, 30), 'key': key, 'ts': round(pts * 1000), 'hash': 'x'}

        # Packet 1 is shown between the kept ones but is not kept (open-group pictures before a keyframe).
        table = {0: [stretch(0), stretch(1, True), stretch(2)]}
        self.assertIsNone(worker.seek_window(table, {0: [0, 2]}))
        self.assertIsNotNone(worker.seek_window(table, {0: [0, 1, 2]}))
        table[0][1]['ts'] = None
        self.assertIsNone(worker.seek_window(table, {0: [0, 1, 2]}))

    def test_a_bad_quick_cut_is_cut_again_the_whole_file_way(self):
        source = self.clips['mkv']
        real = worker.verify_staged_packets
        seen = []

        def once(*arguments, **keywords):
            seen.append(1)
            if len(seen) == 1:
                raise ValueError('Preparing the clip changed the packets in track 1.')
            return real(*arguments, **keywords)

        with patch.object(worker, 'verify_staged_packets', once):
            output, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(8), Fraction(12),
                                              self.folder / 'again')
        self.assertEqual(len(seen), 2)
        self.assertEqual(len(worker.read_clip_packets(output)[0]), 120)


class MkvToolNixPassthroughTests(Base):
    def made(self, name, extra, picture='testsrc2'):
        return [make_h264(self.folder / f'{name}{n}.mkv', n, 4, extra, picture, sound=picture == 'testsrc2')
                for n in range(2)]

    def test_delimiters_and_filler_no_longer_send_the_join_to_ffmpeg(self):
        for name, extra, picture in (('aud', ('aud=1',), 'testsrc2'),
                                     ('filler', ('nal-hrd=cbr', 'bitrate=2000', 'vbv-maxrate=2000', 'vbv-bufsize=2000'),
                                      'color=c=blue')):
            with self.subTest(name=name):
                clips = self.made(name, extra, picture)
                output, text = self.join(clips, f'{name}.mkv')
                self.assertIn('Appending with MKVToolNix', text)
                self.assertIn('run again told to copy packets unchanged', text)
                self.assertIn('MKVToolNix removed the ' + ('access unit delimiters' if name == 'aud' else 'filler data'),
                              text)
                self.assertNotIn('FFmpeg stream copy', text)
                self.assertEqual(media.picture_hashes(output),
                                 [h for clip in clips for h in media.picture_hashes(clip)])

    def test_a_plain_join_does_not_run_mkvtoolnix_twice(self):
        clips = [make_h264(self.folder / f'plain{n}.mkv', n) for n in range(2)]
        _, text = self.join(clips, 'plain.mkv')
        self.assertNotIn('told to copy packets unchanged', text)


class InventoryFromTheSectionTests(Base):
    def test_the_first_clips_parameter_sets_are_read_from_its_section_not_its_whole_file(self):
        clips = [make_h264(self.folder / f'inv{n}.mkv', n, 6) for n in range(2)]
        read = []
        real = worker.video_units

        def watched(path, stream):
            read.append(Path(path))
            return real(path, stream)

        with patch.object(worker, 'video_units', watched):
            output, text = self.join(clips, 'inventory.mkv', trims=[{'start': '1', 'end': '4'}, {}])
        self.assertTrue(output.exists())
        self.assertNotIn(clips[0], read, read)
        self.assertTrue(any(path.name == 'inv0.mkv' and path != clips[0] for path in read), read)


@unittest.skipUnless(os.environ.get('MEEDYA_BIG_TESTS', '1') == '1', 'switched off')
class LargeFileTests(Base):
    """Two files of about 1.5 GB each, made here and deleted after: two 5 second sections joined."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if shutil.disk_usage(cls.folder).free < 10 * 10 ** 9:
            raise unittest.SkipTest('less than 10 GB is free')
        cls.big = []
        for number in range(2):
            piece = cls.folder / f'piece{number}.mkv'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      f'testsrc2=s=1920x1080:r=25:d=10,noise=alls=40:allf=t+u,hue=h={number * 90}', '-f', 'lavfi', '-i',
                      f'anoisesrc=r=48000:a=0.3:seed={number + 5}:d=10', '-c:v', 'libx264', '-crf', '4', '-g', '25',
                      '-keyint_min', '25', '-sc_threshold', '0', '-c:a', 'aac', '-ac', '1', '-fflags', '+bitexact', piece)
            copies = max(2, int(1.5e9 // piece.stat().st_size) + 1)
            target = cls.folder / f'big{number}.mkv'
            media.run('mkvmerge', '--quiet', '-o', target, piece, *(f'+{piece}' for _ in range(copies - 1)))
            piece.unlink()
            cls.big.append(target)

    def test_two_sections_from_two_large_files(self):
        started = time.perf_counter()
        output, text = self.join(self.big, 'big.mkv', trims=[{'start': '12', 'end': '17'}, {'start': '12', 'end': '17'}])
        quick = time.perf_counter() - started
        self.assertNotIn('FFmpeg stream copy', text)
        print(f'\nlarge join, two 5 s sections from two {self.big[0].stat().st_size / 1e9:.2f} GB files: {quick:.1f} s',
              file=sys.stderr)
        # What reading each source's whole packet table with hashes alone costs, which is what a join used to do.
        started = time.perf_counter()
        for clip in self.big:
            worker.read_clip_packets(clip)
        whole = time.perf_counter() - started
        started = time.perf_counter()
        for clip in self.big:
            table = worker.read_clip_packets(clip, hashed=False)
            worker.hash_kept(clip, table, {0: list(range(300, 400))})
        windowed = time.perf_counter() - started
        print(f'hashed table of both files {whole:.1f} s; times only plus one window {windowed:.1f} s', file=sys.stderr)
        self.assertLess(windowed, whole / 2)
        self.assertTrue(output.exists())


if __name__ == '__main__':
    unittest.main()
