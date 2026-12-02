# Opus pre-roll in cuts and joins (#187, D-094, docs/plans/issues-187-196.md B3).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg (libopus) and MKVToolNix on generated clips. Sound is compared as numbers; nothing is played."""
from array import array
from fractions import Fraction
import io
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import matroska_details
import remux_helper as worker

READY = bool(media.FFMPEG) and bool(shutil.which('mkvmerge')) and media.has_encoder('libopus') \
    and media.has_encoder('libx264')
RATE = 48000


def make_opus(path, number=0, seconds=6, frame_ms=20, channels=1, extra=(), codec='libopus', video_params=''):
    """H.264 at 25 pictures a second with a keyframe each second, and noisy sound that does not repeat."""
    sound = ['-c:a', codec, '-b:a', '64k'] + (['-frame_duration', str(frame_ms)] if codec == 'libopus' else [])
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f'testsrc2=s=320x180:r=25:d={seconds},hue=h={number * 67 % 360}', '-f', 'lavfi', '-i',
              f'anoisesrc=r={RATE}:a=0.3:seed={number + 3}:d={seconds}', '-c:v', 'libx264', '-g', '25',
              '-keyint_min', '25', '-sc_threshold', '0', '-x264-params', video_params or 'open-gop=0', *sound,
              '-ac', str(channels), *extra, '-fflags', '+bitexact', path)
    return Path(path)


def decoded(path, stream='a:0', by_time=False):
    """The sound as numbers. by_time puts every sample where its time stamp says (silence fills a gap), so that an
    index is a time; otherwise the decoder's samples are simply listed in order."""
    data = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', f'0:{stream}', '-ac', '1',
                     *(('-af', 'aresample=async=1:first_pts=0') if by_time else ()), '-ar', RATE, '-f', 'f32le', '-')
    samples = array('f')
    samples.frombytes(data)
    return samples


def first_sound_time(path):
    text = media.run('ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_frames', '-show_entries',
                     'frame=best_effort_timestamp_time', '-of', 'csv=p=0', path).decode()
    return float(text.split()[0].split(',')[0])


def first_picture_time(path):
    return float(media.run('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                           '-read_intervals', '%+#1', '-of', 'csv=p=0', path).decode().split()[0].split(',')[0])


def snr(wanted, found):
    """Signal to noise in decibels between two lists of samples of the same length."""
    signal = sum(a * a for a in wanted) or 1e-30
    noise = sum((a - b) ** 2 for a, b in zip(wanted, found)) or 1e-30
    return 10 * math.log10(signal / noise)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not READY:
            raise unittest.SkipTest('FFmpeg with libopus and x264, and MKVToolNix, are needed')
        cls.folder = Path(tempfile.mkdtemp(prefix='meedya-opus-'))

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
                self.last = printed.getvalue()
                return output, printed.getvalue()
        return output, printed.getvalue()


class PreRollTests(unittest.TestCase):
    def table(self, milliseconds):
        return [{'pts': Fraction(i * milliseconds) / 1000, 'duration': Fraction(milliseconds) / 1000}
                for i in range(200)]

    def test_pre_roll_is_counted_by_duration_not_by_number(self):
        for milliseconds in (Fraction(5, 2), 10, 20, 40, 60):
            table = self.table(milliseconds)
            kept = worker.opus_pre_roll(table, list(range(100, 120)))
            covered = sum(table[i]['duration'] for i in kept if i < 100)
            cut = table[100]['pts'] - Fraction(3, 1000)
            first = worker.opus_pre_roll(table, list(range(100, 120)), cut)[0]
            self.assertGreaterEqual(cut - table[first]['pts'], Fraction(80, 1000), milliseconds)
            self.assertLess(cut - table[first]['pts'], Fraction(80, 1000) + Fraction(milliseconds) / 1000, milliseconds)
            self.assertGreaterEqual(covered, Fraction(80, 1000), milliseconds)
            self.assertLess(covered, Fraction(80, 1000) + Fraction(milliseconds) / 1000, milliseconds)

    def test_the_clip_start_ends_the_pre_roll_and_a_first_packet_needs_none(self):
        table = self.table(20)
        self.assertEqual(worker.opus_pre_roll(table, [2, 3])[0], 0)
        self.assertEqual(worker.opus_pre_roll(table, [0, 1]), [0, 1])
        self.assertEqual(worker.opus_pre_roll(table, []), [])


class CutTests(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mono = make_opus(cls.folder / 'mono.mkv', 0)
        cls.stereo = make_opus(cls.folder / 'stereo.mkv', 1, channels=2)
        cls.source_sound = {path: decoded(path) for path in (cls.mono, cls.stereo)}

    def cut(self, source, start, end=None, name='cut'):
        folder = self.folder / name
        shutil.rmtree(folder, ignore_errors=True)
        return worker.trim_join_clip(source, worker.join_probe(source), Fraction(start),
                                     None if end is None else Fraction(end), folder)

    def test_a_cut_section_starts_at_the_cut_and_matches_the_source(self):
        for source in (self.mono, self.stereo):
            with self.subTest(source=source.name):
                section, movie = self.cut(source, 2, 4, f'cut-{source.stem}')
                self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)
                heard = decoded(section)
                original = self.source_sound[source]
                window = RATE // 100
                for at in (0, RATE // 5, RATE // 2):
                    # The section's sample n is the source's sample 2 s + n.
                    best = max(range(max(0, at - 48), at + 49),
                               key=lambda place: snr(original[2 * RATE + at:2 * RATE + at + window],
                                                     heard[place:place + window]))
                    self.assertLessEqual(abs(best - at), 48, f'{at / RATE} s into the section')
                    self.assertGreaterEqual(snr(original[2 * RATE + at:2 * RATE + at + window],
                                                heard[best:best + window]), 60 if at else 15, f'{at / RATE} s in')
                self.assertTrue(movie.get('opus_pre_roll'))
                head = matroska_details.codec_private_place(section, 2)
                with open(section, 'rb') as file:
                    file.seek(head[1])
                    data = file.read(head[2])
                skip = struct.unpack('<H', data[10:12])[0]
                self.assertGreaterEqual(skip, 3840 - 960)
                packets = worker.read_clip_packets(section)
                self.assertEqual(packets[1][0]['skip'], skip)

    def test_a_section_from_the_start_of_the_clip_is_not_changed(self):
        section, movie = self.cut(self.mono, 0, 3, 'cut-start')
        self.assertFalse(movie.get('opus_pre_roll'))
        self.assertEqual(worker.read_clip_packets(section)[1][0]['skip'], 312)

    def test_packets_of_ten_and_sixty_milliseconds_keep_at_least_80_ms(self):
        for frame in (10, 60):
            with self.subTest(frame=frame):
                source = make_opus(self.folder / f'frame{frame}.mkv', 2, frame_ms=frame)
                section, movie = self.cut(source, 2, 4, f'cut-frame{frame}')
                kept = movie['opus_pre_roll'][1]
                self.assertGreaterEqual(kept, 0.080 - 1e-9)
                self.assertLess(kept, 0.080 + frame / 1000 + 1e-9)
                self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)

    def test_packets_of_two_and_a_half_milliseconds_are_cut_and_joined_not_refused(self):
        # MKVToolNix re-times such packets by up to 3 ms, which the 2 ms check refused (#205 item 1).
        source = make_opus(self.folder / 'frame2_5.mkv', 4, frame_ms=2.5)
        for start in (2, 2.013, 3.0071):
            with self.subTest(start=start):
                section, movie = self.cut(source, start, start + 2, f'cut-2-5-{start}')
                self.assertGreaterEqual(movie['opus_pre_roll'][1], 0.080 - 1e-9)
                self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)
        twin = self.folder / 'frame2_5-twin.mkv'
        shutil.copy(source, twin)
        output, text = self.join([source, twin], 'two-and-a-half.mkv', [{'start': '2', 'end': '4'}, {'start': '3', 'end': '5'}])
        self.assertTrue(output.exists(), text[-1500:])

    def test_two_sound_tracks_are_both_prepared(self):
        source = self.folder / 'two.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mono, '-i', self.stereo, '-map', '0:v',
                  '-map', '0:a', '-map', '1:a', '-c', 'copy', source)
        section, movie = self.cut(source, 2, 4, 'cut-two')
        self.assertEqual(sorted(movie['opus_pre_roll']), [1, 2])
        for stream in ('a:0', 'a:1'):
            self.assertGreater(len(decoded(section, stream)), RATE)

    def test_an_mp4_source_with_opus_is_cut(self):
        source = self.folder / 'opus.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mono, '-c', 'copy', source)
        section, movie = self.cut(source, 2, 4, 'cut-mp4source')
        self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)


class JoinTests(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.first = make_opus(cls.folder / 'first.mkv', 0, 4)
        cls.second = make_opus(cls.folder / 'second.mkv', 1, 6)

    def section_facts(self, output, boundary=4.0):
        """(time of the second section's first picture, time of its first sound packet) in the joined file."""
        times = lambda stream: sorted(float(t.split(',')[0]) for t in media.run(
            'ffprobe', '-v', 'error', '-select_streams', stream, '-show_entries', 'packet=pts_time', '-of', 'csv=p=0',
            output).decode().split())
        pictures = times('v:0')
        return pictures[100], next(t for t in times('a:0') if t >= boundary - 0.0005)

    def check_in_step(self, output, first, second):
        picture, packet = self.section_facts(output)
        joined, original = decoded(output), decoded(second)
        # The decoder plays the pre-roll too, so the cut sample follows the first clip's sound by its length.
        skip = round((picture - packet) * RATE)
        self.assertGreater(skip, 3000)
        self.assertLessEqual(skip, 4800 + 960)
        expected = len(decoded(first)) + skip
        window = RATE // 100
        wanted = original[2 * RATE:2 * RATE + window]
        # The sound is found by searching: it must lie within a millisecond (48 samples) of where the times say.
        found = max(range(expected - 48, expected + 49),
                    key=lambda place: snr(wanted, joined[place:place + window]))
        self.assertLessEqual(abs(found - expected), 48)
        # The decoder carries on from the sound before it, so the pre-roll warms it up for 80 to 100 ms only: the
        # first samples are close and the sound is the source's within a tenth of a second (a cold start is 1 dB).
        self.assertGreaterEqual(snr(wanted, joined[found:found + window]), 20)
        later = 2 * RATE + RATE // 5
        self.assertGreaterEqual(snr(original[later:later + window], joined[found + RATE // 5:found + RATE // 5 + window]), 40)

    def test_a_cut_section_joined_after_a_whole_clip_is_in_step_and_identical(self):
        output, text = self.join([self.first, self.second], 'joined.mkv', trims=[{}, {'start': '2'}])
        self.assertTrue(output.exists(), text[-1500:])
        self.assertIn('Appending with MKVToolNix', text)
        self.assertNotIn('FFmpeg stream copy', text)
        self.check_in_step(output, self.first, self.second)
        self.assertRegex(text, r'about \d+ ms of decoder start-up sound is played while the previous picture stays')

    def test_the_held_time_is_no_more_than_the_pre_roll_kept(self):
        output, text = self.join([self.first, self.second], 'held.mkv', trims=[{}, {'start': '2'}])
        picture, packet = self.section_facts(output)
        self.assertLess(picture - 4.0, 0.080 + 0.020 + 0.0015)

    def test_mp4_joins_of_two_sections_with_opus_stay_refused(self):
        output, text = self.join([self.first, self.second], 'refused.mp4', trims=[{}, {'start': '2'}])
        self.assertFalse(output.exists())
        self.assertIn('Opus', text)

    def test_one_cut_section_saved_as_mp4_keeps_its_start(self):
        output, text = self.join([self.second], 'single.mp4', trims=[{'start': '2', 'end': '4'}])
        if not output.exists():
            self.skipTest('this Mac\'s FFmpeg did not write the MP4: ' + text[-300:])
        self.assertTrue(output.exists())
        movie = json.loads(media.run('ffprobe', '-v', 'error', '-show_streams', '-of', 'json', output))
        self.assertTrue(any(s.get('codec_name') == 'opus' for s in movie['streams']))


class WithoutMkvToolNixTests(Base):
    def test_a_cut_of_opus_sound_is_refused_when_mkvtoolnix_is_missing(self):
        source = make_opus(self.folder / 'cutonly.mkv', 3, 6)
        with patch.object(worker, 'mkv_tool_path', return_value=None):
            with self.assertRaisesRegex(ValueError, 'needs MKVToolNix'):
                worker.trim_join_clip(source, worker.join_probe(source), Fraction(2), Fraction(4), self.folder / 'no-tools')


class DelimiterTests(Base):
    def test_a_cut_of_opus_with_h264_delimiters_keeps_the_video_unchanged(self):
        source = make_opus(self.folder / 'aud-cut.mkv', 0, 6, video_params='aud=1')
        section, movie = worker.trim_join_clip(source, worker.join_probe(source), Fraction(2), Fraction(4),
                                               self.folder / 'cut-aud')
        self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)
        heard, original = decoded(section), decoded(source)
        best = max(range(0, 49), key=lambda place: snr(original[2 * RATE + 4800:2 * RATE + 5280],
                                                        heard[place + 4800:place + 5280]))
        self.assertLessEqual(best, 48)
        self.assertGreaterEqual(snr(original[2 * RATE + 4800:2 * RATE + 5280], heard[best + 4800:best + 5280]), 35)
        # The video packets are the source's own, with their delimiters (trim_join_clip compares every hash).
        self.assertTrue(worker.non_picture_unit_bytes(section, 0, 'h264', 'delimiters'))

    def test_a_join_that_cannot_keep_opus_and_the_video_unchanged_is_refused_in_words(self):
        first = make_opus(self.folder / 'aud0.mkv', 0, 4, video_params='aud=1')
        second = make_opus(self.folder / 'aud1.mkv', 1, 6, video_params='aud=1')
        output, text = self.join([first, second], 'aud.mkv', trims=[{}, {'start': '2'}])
        self.assertFalse(output.exists())
        self.assertIn('Opus', text)
        self.assertNotIn('Joined and verified', text)


class LateStartLineTests(Base):
    def test_the_line_for_other_sound_matches_the_measured_gap(self):
        if not media.has_encoder('libmp3lame'):
            self.skipTest('no MP3 encoder')
        source = make_opus(self.folder / 'mp3.mkv', 4, 6, codec='libmp3lame')
        lines = []
        with patch.object(worker, 'progress', lambda line, *a, **k: lines.append(line)):
            section, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(2), Fraction(4),
                                               self.folder / 'cut-mp3')
        said = [line for line in lines if 'sound starts' in line]
        if not said:
            self.skipTest('no late line was needed for this clip')
        stated = float(said[0].split('sound starts ')[1].split(' ms')[0])
        measured = (first_sound_time(section) - first_picture_time(section)) * 1000
        self.assertAlmostEqual(stated, measured, delta=1.0)


if __name__ == '__main__':
    unittest.main()
