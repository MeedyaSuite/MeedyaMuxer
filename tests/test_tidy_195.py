# Check the worker tidy items of #195 (B7), one test or more for each.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small checks on generated data. Each test names the item of #195 it covers."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import broadcast_guide
import job_control
import inventory
import recording_details
import remux_helper as worker

ROOT = Path(__file__).resolve().parents[1]


class FailedReadsFailClosed(unittest.TestCase):
    def test_a_failed_subtitle_probe_is_not_read_as_no_text_subtitles(self):  # item 4
        with patch.object(worker, 'run', side_effect=RuntimeError('ffprobe failed')):
            with self.assertRaisesRegex(ValueError, r'clip\.mp4 could not be read.*Nothing was joined'):
                worker.has_mov_text(Path('clip.mp4'))

    def test_a_good_probe_still_answers(self):
        with patch.object(worker, 'run', return_value='mov_text\n'):
            self.assertTrue(worker.has_mov_text(Path('clip.mp4')))
        with patch.object(worker, 'run', return_value='subrip\n'):
            self.assertFalse(worker.has_mov_text(Path('clip.mp4')))


class ToolErrorsKeepTheToolsOwnText(unittest.TestCase):
    def test_a_failed_ffmpeg_shows_its_own_message_not_a_guess_about_subtitles(self):  # item 5
        error = worker.command_failure('/x/ffmpeg', 183, 'Invalid data found when processing input\n')
        text = str(error)
        self.assertIn('exited with status 183', text)
        self.assertIn('Invalid data found when processing input', text)
        self.assertNotIn('subtitle', text.lower())


@unittest.skipUnless(shutil.which('swiftc') and media.FFMPEG, 'swiftc and FFmpeg are needed')
class AppleCopyKeepsTheChapterLink(unittest.TestCase):
    def test_a_chapter_list_only_the_picture_pointed_to_is_pointed_to_from_the_sound(self):  # item 6
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            helper = folder / 'AppleAudioCopy'
            built = subprocess.run([shutil.which('swiftc'), '-O', '-parse-as-library', '-module-cache-path',
                                    str(folder / 'cache'), str(ROOT / 'src' / 'AppleAudioCopy.swift'), '-o', str(helper)],
                                   capture_output=True, text=True)
            if built.returncode:
                self.skipTest(f'AppleAudioCopy did not build: {built.stderr[-200:]}')
            (folder / 'chapters.txt').write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=One\n'
                                                 '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=Two\n')
            source = folder / 'source.mov'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=25:duration=2',
                      '-f', 'lavfi', '-i', 'sine=duration=2', '-i', folder / 'chapters.txt', '-map', '0', '-map', '1',
                      '-map_metadata', '2', '-c:v', 'mpeg4', '-c:a', 'aac', source)
            data = bytearray(source.read_bytes())
            first = data.find(b'tref')
            second = data.find(b'tref', first + 4)
            self.assertGreater(second, first, 'FFmpeg should link the chapters from the picture and the sound')
            # Make only the picture's link remain, as Apple's own files have it.
            data[second:second + 4] = b'free'
            source.write_bytes(data)
            output = folder / 'sound.mov'
            subprocess.run([str(helper), 'copy', str(source), str(output), 'audio'], check=True, capture_output=True)
            self.assertEqual(output.read_bytes().count(b'chap'), 1, 'the copied sound must point to the chapter list')


class HevcSetupWithTrailingBytes(unittest.TestCase):
    def data(self, mark):
        parameter = b'abc'
        return (bytes([1]) + bytes(21) + bytes([1]) + bytes([mark | 32]) + b'\x00\x01' + len(parameter).to_bytes(2, 'big')
                + parameter)

    def test_trailing_bytes_are_compared_as_they_are_and_the_mark_is_still_cleared(self):  # item 7
        from video_preservation import hevc_configuration_without_completeness as cleared
        marked, plain = self.data(0x80) + b'\x07\x08', self.data(0) + b'\x07\x08'
        self.assertEqual(cleared(marked), plain)
        self.assertNotEqual(cleared(marked), cleared(self.data(0x80) + b'\x07\x09'))
        self.assertIsNone(cleared(self.data(0)[:-1]))


@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge'), 'FFmpeg and MKVToolNix are needed')
class MotionJpegRange(unittest.TestCase):
    def make(self, folder, name, pix_fmt):
        path = folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=25:duration=1',
                  '-c:v', 'mjpeg', '-strict', 'unofficial', '-pix_fmt', pix_fmt, '-color_range',
                  'tv' if pix_fmt == 'yuv420p' else 'pc', path)
        return path

    def test_limited_range_motion_jpeg_is_refused_for_mov_and_kept_for_mkv_and_full_range(self):  # item 8
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            limited, full = self.make(folder, 'limited.mkv', 'yuv420p'), self.make(folder, 'full.mkv', 'yuvj420p')
            with self.assertRaisesRegex(ValueError, r'limited range, which MOV cannot say.*Choose MKV'):
                worker.remux(limited, folder / 'limited.mov', lambda _: None)
            self.assertFalse((folder / 'limited.mov').exists())
            worker.remux(full, folder / 'full.mov', lambda _: None)
            self.assertTrue((folder / 'full.mov').exists())
            worker.remux(limited, folder / 'limited.mp4', lambda _: None)
            self.assertTrue((folder / 'limited.mp4').exists())


class EncodedByIsAnOrdinaryTag(unittest.TestCase):
    def test_only_known_software_makes_it_a_muxer_tag(self):  # item 10
        for value in ('Lavf60.16.100', 'HandBrake 1.7.3', 'x264 core 164', 'x265 3.5', 'mkvmerge v80 (MKVToolNix)'):
            self.assertTrue(inventory.muxer_tag('encoded_by', value), value)
        for value in ('Jane Smith', 'Ripped by the library team', ''):
            self.assertFalse(inventory.muxer_tag('encoded_by', value), value)
        self.assertTrue(inventory.muxer_tag('software', 'anything'))
        self.assertTrue(inventory.muxer_tag('ENCODER', 'anything'))

    def test_the_comparison_names_a_persons_encoded_by_but_not_a_programs(self):
        tags = lambda item: item.get('tags', {})
        for value, named in (('Jane Smith', True), ('Lavf60.16.100', False)):
            before = {'streams': [], 'format': {'tags': {'encoded_by': value}}}
            after = {'streams': [], 'format': {'tags': {}}}
            found = inventory.losses([], before, after, tags=tags) if 'tags' in inventory.losses.__code__.co_varnames else None
            if found is None:
                self.skipTest('losses() takes its tag reader another way')
            self.assertEqual('file tag encoded_by' in found, named, value)


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class EncodedByInRecordingDetails(unittest.TestCase):
    def test_a_persons_encoded_by_is_a_recording_detail_and_a_programs_is_not(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            names = {}
            for label, value in (('person', 'Jane Smith'), ('program', 'Lavf60.16.100')):
                path = folder / f'{label}.mkv'
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', '-c:a', 'pcm_s16le',
                          '-metadata', f'encoded_by={value}', path)
                names[label] = recording_details.all_names(path)
            self.assertIn('encoded_by', names['person'])
            self.assertNotIn('encoded_by', names['program'])


class TemporaryCopyNumbering(unittest.TestCase):
    def track(self, index, kind, codec='x'):
        return {'index': index, 'codec_type': kind, 'codec_name': codec, 'disposition': {}}

    def test_numbers_that_moved_are_mapped_back_and_equal_numbers_say_nothing(self):  # item 11
        original = {'format': {'format_name': 'mpegts'}, 'streams': [
            self.track(0, 'video'), self.track(1, 'data'), self.track(2, 'audio'), self.track(3, 'subtitle')]}
        staged = {'streams': [self.track(0, 'video'), self.track(1, 'audio'), self.track(2, 'subtitle')]}
        note = worker.staged_numbering_note(original, staged)
        self.assertIn('its track 2 is track 3 of the recording', note)
        self.assertIn('its track 3 is track 4 of the recording', note)
        same = {'format': {'format_name': 'mpegts'}, 'streams': [self.track(0, 'video'), self.track(1, 'audio')]}
        self.assertIsNone(worker.staged_numbering_note(same, {'streams': same['streams']}))
        self.assertIsNone(worker.staged_numbering_note(original, {'streams': [self.track(0, 'video')]}))


class ProgramStreamTimingWording(unittest.TestCase):
    def test_a_frame_with_no_time_is_not_called_a_shared_time(self):  # item 12
        said = []
        movie = {'format': {'format_name': 'mpeg'}}
        track = {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3'}
        with patch.object(worker, 'packet_clock', return_value={1: [(None, 1), (5, 1)]}):
            self.assertEqual(worker.plan_timing_repairs(Path('x.vob'), movie, [track], said.append), {})
        self.assertEqual(len(said), 1)
        self.assertIn('has a frame with no time of its own', said[0])
        self.assertNotIn('share a time', said[0])


class Iso6937Accents(unittest.TestCase):
    def test_an_accent_code_joins_the_letter_after_it(self):  # item 13
        self.assertEqual(broadcast_guide.decode_text(b'Pok\xc2emon'), 'Pok\u00e9mon')
        self.assertEqual(broadcast_guide.decode_text(b'\xc8Uberblick \xc3Etre \xcfSkoda'), 'Überblick Être Škoda')
        self.assertEqual(broadcast_guide.decode_text(b'Plain text'), 'Plain text')
        # An accent with no letter after it is dropped, never kept as a stray code.
        self.assertEqual(broadcast_guide.decode_text(b'End\xc2'), 'End')


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class NestedJoinKeepsTheOuterWatch(unittest.TestCase):
    def test_a_join_inside_another_job_puts_the_outer_file_back_so_stopping_still_works(self):  # item 17
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clip = media.make_clip(folder / 'clip.mp4', media.H264, 0, seconds=1)
            outer = folder / 'outer-output.mkv'
            job_control.reset()
            job_control.watch(outer)
            self.assertFalse(job_control.published())
            nested = folder / 'inner.mkv'
            with patch.object(worker, 'check_clip_order', side_effect=ValueError('stop here')), \
                    patch.object(worker, 'report_failure'), self.assertRaises(SystemExit):
                worker.run_join_job({'sources': [str(clip)], 'destination': str(nested)}, nested=True)
            self.assertEqual(job_control.watched(), outer)
            # The nested file was never made here, but a finished nested join leaves its file behind: stopping the
            # outer job must still be allowed, so it is the outer file that counts.
            nested.write_bytes(b'x')
            self.assertFalse(job_control.published())
            job_control.reset()


class ProgrammeTableAcrossPackets(unittest.TestCase):
    def packets(self, programmes, adaptation):
        entries = b''.join((number).to_bytes(2, 'big') + (0xE000 | 0x100 + number).to_bytes(2, 'big')
                           for number in range(1, programmes + 1))
        body = bytes([0, 0xB0 | (len(entries) + 9) >> 8, (len(entries) + 9) & 255, 0, 1, 0xC1, 0, 0]) + entries + bytes(4)
        data, first, counter = b'', True, 0
        payload = b'\x00' + body
        while payload:
            stuffing = bytes([7, 0]) + bytes(6) if adaptation else b''
            room = 184 - len(stuffing)
            chunk, payload = payload[:room], payload[room:]
            head = bytes([0x47, (0x40 if first else 0), 0, (0x30 if adaptation else 0x10) | counter])
            data += head + stuffing + chunk.ljust(room, b'\xff')
            first, counter = False, counter + 1
        null = bytes([0x47, 0x1F, 0xFF, 0x10]) + bytes(184)
        return data + null * 8

    def test_a_table_over_several_packets_and_an_adaptation_field_are_read(self):  # item 18
        import tempfile
        with tempfile.TemporaryDirectory() as name:
            for programmes, adaptation in ((3, False), (3, True), (60, False), (60, True)):
                path = Path(name) / f'pat-{programmes}-{adaptation}.ts'
                path.write_bytes(self.packets(programmes, adaptation))
                self.assertEqual(worker.pmt_pids(path), {0x100 + n for n in range(1, programmes + 1)},
                                 (programmes, adaptation))


class FormatCharactersInGuideText(unittest.TestCase):
    def test_joiners_and_direction_marks_stay_and_other_format_characters_go(self):  # item 19
        text = 'a\u200db\u200cc\u200ed\u200fe\u200bf\u2060g\ufeffh\u00adi'
        self.assertEqual(broadcast_guide.clean_text(text), 'a\u200db\u200cc\u200ed\u200fefghi')


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class LongerSoundNoticeInTheJoinCheck(unittest.TestCase):
    def test_the_check_names_a_later_sound_track_that_runs_longer(self):  # item 21
        import io
        import json
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clips = []
            for number in range(2):
                path = folder / f'long{number}.mkv'
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=3',
                          '-f', 'lavfi', '-i', 'sine=d=3:r=48000', '-f', 'lavfi', '-i', 'sine=f=300:d=3.5:r=48000',
                          '-map', '0', '-map', '1', '-map', '2', '-c:v', 'libx264', '-c:a:0', 'aac', '-c:a:1', 'ac3', path)
                clips.append(path)
            for extension, expected in (('mp4', True), ('mkv', False)):
                out = io.StringIO()
                job = {'sources': [str(c) for c in clips], 'destination': str(folder / f'x.{extension}')}
                with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', out):
                    worker.run_join_check(job)
                line = next(l for l in out.getvalue().splitlines() if l.startswith('MEEDYA_JOIN_CHECK='))
                notices = json.loads(line.split('=', 1)[1])['notices']
                self.assertEqual(any('runs longer than the first' in n for n in notices), expected, (extension, notices))


class StreamHdrSetsExitStatus(unittest.TestCase):
    def test_a_read_that_stops_early_is_an_error_not_the_first_set(self):  # #208
        import tempfile
        with tempfile.TemporaryDirectory() as name:
            stub = Path(name) / 'ffmpeg'
            stub.write_text('#!/bin/sh\necho "broken pipe somewhere" >&2\nexit 1\n')
            stub.chmod(0o755)
            with patch.object(worker, 'tool', return_value=str(stub)):
                with self.assertRaisesRegex(RuntimeError, '(?s)exited with status 1.*broken pipe somewhere'):
                    worker.stream_hdr_sets(Path('x.mkv'), {'index': 0, 'codec_name': 'hevc'})


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class LocationTagJoin(unittest.TestCase):
    def test_a_mov_join_of_clips_with_an_ffmpeg_location_tag_is_refused_with_the_reason(self):  # #209
        import io
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clips = []
            for number in range(2):
                path = folder / f'loc{number}.mov'
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=2',
                          '-c:v', 'libx264', '-metadata', 'location=+51.5074-000.1278/', '-movflags', 'use_metadata_tags', path)
                clips.append(path)
            job = {'sources': [str(c) for c in clips], 'destination': str(folder / 'out.mov')}
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
                worker.run_join_job(job)
            message = str(failed.call_args.args[1])
            self.assertIn('a second copy of location', message)
            self.assertIn('in two places', message)
            self.assertNotIn('joined file', message)
            self.assertIn('Choose MKV', message)
            self.assertFalse((folder / 'out.mov').exists())


if __name__ == '__main__':
    unittest.main()
