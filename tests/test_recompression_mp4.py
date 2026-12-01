# Join generated HEVC clips into MP4 and MOV with sections that start by lossless re-compression (#65, D-050).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Package P11b of docs/plans/run-plan.md. Each joined file is compared with its sources: the hash and time of every
picture (FFmpeg), the sound packets and where they sit against the pictures, and Apple's decoder's pictures against
its pictures of the sources' own files. Nothing is played. The media tests need FFmpeg with x265, MKVToolNix and
swiftc and are skipped without them.
"""
from fractions import Fraction
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apple_check
import exact_starts
import lead_in_checks
import remux_helper as worker
from test_exact_sections import READY, copy, make, pictures, sections_joined

TOLERANCE = Fraction(4, 1000)


@unittest.skipUnless(READY and apple_check.SWIFTC, 'needs FFmpeg with x265, MKVToolNix and swiftc')
class Mp4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.helper = cls.folder / 'AppleDecodeCheck'
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(cls.folder / 'cache'), str(Path(worker.__file__).with_name('apple_decode_check.swift')),
                        '-o', str(cls.helper)), check=True, capture_output=True)

    def clips(self, name, **options):
        folder = self.folder / name
        folder.mkdir()
        first, second = (make(folder / f'{n}.mp4', n, **options) for n in range(2))
        return first, second, copy(first, folder / '0.mkv')

    def join(self, chosen, output, **job):
        with patch.dict(os.environ, {'MEEDYA_APPLE_DECODE': str(self.helper)}):
            return sections_joined(chosen, output, job or None)

    def compare(self, output, chosen, pixels, originals):
        """Every picture and the sound of each section, against the source it was cut from."""
        found = pictures(output, pixels)
        sound = worker.read_clip_packets(output)[1]
        position, heard = 0, 0
        for number, ((source, start, end), original) in enumerate(zip(chosen, originals)):
            table = worker.read_clip_packets(source)
            shown = pictures(source, pixels)
            first = (start or 1) - 1
            last = len(shown)
            if end:
                _, until = worker.frame_range_times(table[0], None, worker.FrameNumber(end))
                kept, _, _ = worker.plan_clip_trim(table, 0, None, until)
                times = sorted(packet['pts'] for packet in table[0])
                last = max(i for i, t in enumerate(times) if t <= max(table[0][n]['pts'] for n in kept[0])) + 1
            wanted = shown[first:last]
            got = found[position:position + len(wanted)]
            self.assertEqual([h for _, h in got], [h for _, h in wanted], f'pictures of section {number + 1}')
            for (at, _), (source_at, _) in zip(got, wanted):
                self.assertLess(abs((at - got[0][0]) - (source_at - wanted[0][0])), Fraction(3, 1000),
                                f'picture times of section {number + 1}')
            # The sound packets of the section are a run of the source's, and sit against its pictures as there.
            chosen_time = shown[first][0]
            track = table[1]
            lead = [i for i, packet in enumerate(track) if packet['pts'] + packet['duration'] > chosen_time]
            hashes = [packet['hash'] for packet in sound]
            run = [track[i]['hash'] for i in range(lead[0], lead[0] + 20)]
            at = next((i for i in range(heard, len(hashes)) if hashes[i:i + 20] == run), None)
            self.assertIsNotNone(at, f'the sound of section {number + 1} is not a run of the source\'s sound')
            self.assertLess(abs((sound[at]['pts'] - got[0][0]) - (track[lead[0]]['pts'] - chosen_time)), TOLERANCE,
                            f'sound timing of section {number + 1}')
            heard = at + 20
            position += len(wanted)
        self.assertEqual(len(found), position)
        # Nothing is hidden: the edit lists only place the sections.
        self.assertEqual(sum(track['hidden'] for track in worker.picture_edits(output) or ()), 0)

    def apple_same(self, output, chosen, originals):
        """Apple's decoder shows the pictures of the output as it shows the same ones of the sources' own files."""
        after = [picture[1] for picture in apple_check.decode(output)[0]]
        before = []
        for (_, start, end), original in zip(chosen, originals):
            every = apple_check.decode(original)[0]
            last = len(every)
            if end:
                table = worker.read_clip_packets(original)
                _, until = worker.frame_range_times(table[0], None, worker.FrameNumber(end))
                kept, _, _ = worker.plan_clip_trim(table, 0, None, until)
                times = sorted(packet['pts'] for packet in table[0])
                last = max(i for i, t in enumerate(times) if t <= max(table[0][n]['pts'] for n in kept[0])) + 1
            before += [picture[1] for picture in every[(start or 1) - 1:last]]
        self.assertEqual(after, before)

    def test_hevc_joins_into_mp4_and_mov_start_exactly(self):
        for pixels in ('yuv420p', 'yuv420p10le'):
            for extension in ('mp4', 'mov'):
                with self.subTest(pixels=pixels, output=extension):
                    first, second, third = self.clips(f'{pixels}-{extension}', pixels=pixels)
                    chosen = [(first, 13, None), (second, 40, 83), (third, 62, 90)]
                    originals = [first, second, first]
                    output = first.parent / f'joined.{extension}'
                    text = self.join(chosen, output)
                    self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), 3,
                                     text[-3000:])
                    self.assertIn('FFmpeg and Apple\'s decoder show the original pictures', text)
                    self.assertNotIn('could not be', text)
                    self.compare(output, chosen, pixels, originals)
                    self.apple_same(output, chosen, originals)

    def hidden(self, output):
        return sum(track['hidden'] for track in worker.picture_edits(output) or ())

    def pair(self, name, extension='mp4', **options):
        # Without B-frames, so that a hidden lead-in is possible (it is not for video with them, notice K).
        first, second, _ = self.clips(name, **{'extra': ':bframes=0', **options})
        return first, second, first.parent / f'joined.{extension}'

    def test_one_section_alone_starts_exactly(self):
        first, second, _ = self.clips('single')
        for extension in ('mp4', 'mov'):
            with self.subTest(output=extension):
                output = first.parent / f'single.{extension}'
                text = self.join([(second, 27, 90)], output)
                self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), 1)
                self.compare(output, [(second, 27, 90)], 'yuv420p', [second])
                self.apple_same(output, [(second, 27, 90)], [second])

    def test_a_check_that_fails_gives_way_to_a_hidden_lead_in_and_then_to_the_keyframe(self):
        first, second, output = self.pair('chain')
        chosen = [(first, 13, None), (second, 40, 83)]
        text = self.join(chosen, output)
        self.assertEqual(self.hidden(output), 0)
        # Re-compression fails its check: the whole join is made again with a hidden lead-in.
        failing = lead_in_checks.CheckFailed('injected failure of the check')
        attempts = []
        real = worker.build_join

        def build(sources, movies, trims, methods, folder, plan, early):
            attempts.append((folder.name, list(methods)))
            return real(sources, movies, trims, methods, folder, plan, early)

        again = first.parent / 'again.mp4'
        with patch.object(worker, 'check_recompressions', side_effect=failing), patch.object(worker, 'build_join', build):
            text = self.join(chosen, again)
        self.assertEqual([name for name, _ in attempts], ['attempt-1', 'attempt-2'], text[-2500:])
        self.assertEqual(attempts[1][1][1:], ['lead-in'])
        self.assertIn('a hidden lead-in of', text)
        self.assertGreater(self.hidden(again), 0)
        self.assertFalse(list(first.parent.glob('.meedya-join-*')))
        # Both fail: the third attempt starts each section at its keyframe, and hides nothing.
        attempts.clear()
        last = first.parent / 'last.mp4'
        broken = patch.object(worker, 'check_lead_ins', side_effect=lead_in_checks.CheckFailed('injected again'))
        with patch.object(worker, 'check_recompressions', side_effect=failing), broken, \
                patch.object(worker, 'build_join', build):
            text = self.join(chosen, last)
        self.assertEqual([name for name, _ in attempts], ['attempt-1', 'attempt-2', 'attempt-3'], text[-2500:])
        self.assertEqual(attempts[2][1], ['keyframe', 'keyframe'])
        self.assertEqual(self.hidden(last), 0)
        self.assertIn('starts at its keyframe' if False else 'at keyframe', text)
        self.assertFalse(list(first.parent.glob('.meedya-join-*')))

    def test_video_with_b_frames_has_no_lead_in_to_fall_back_on(self):
        first, second, _ = self.clips('bframes')
        output = first.parent / 'bframes.mp4'
        chosen = [(first, 13, None), (second, 40, 83)]
        with patch.object(worker, 'check_recompressions', side_effect=lead_in_checks.CheckFailed('injected')):
            text = self.join(chosen, output)
        self.assertEqual(self.hidden(output), 0)
        self.assertIn('so every such section starts at its keyframe', text)

    def test_a_cut_that_fails_gives_way_to_a_lead_in_on_its_own(self):
        first, second, output = self.pair('cut')
        chosen = [(first, 13, None), (second, 40, 83)]
        real, methods = worker.trim_join_clip, []

        def cut(*arguments, **named):
            methods.append(named['method'])
            if named['method'] == 'recompress':
                raise ValueError('injected cut failure')
            return real(*arguments, **named)

        with patch.object(worker, 'trim_join_clip', cut):
            text = self.join(chosen, output)
        self.assertIn('hidden lead-in of', text)
        self.assertGreater(self.hidden(output), 0)
        self.assertIn('lead-in', methods)
        self.assertNotIn('Joining again', text)

    def test_a_failure_in_track_pairing_with_a_re_compressed_start_is_retried_at_keyframes(self):
        first, second, output = self.pair('pairing')
        chosen = [(first, 13, None), (second, 40, 83)]
        real, built, failed = worker.align_join_tracks, worker.build_join, []

        def build(*arguments):
            failed.append(len(failed))
            return built(*arguments)

        def align(*arguments, **options):
            # Only in the first attempt's track pairing, which comes after build_join starts.
            if failed == [0] and len(failed) == 1 and not getattr(align, 'done', False):
                align.done = True
                raise RuntimeError('injected pairing failure')
            return real(*arguments, **options)

        with patch.object(worker, 'align_join_tracks', align), patch.object(worker, 'build_join', build):
            text = self.join(chosen, output)
        self.assertTrue(output.exists(), text[-2000:])
        self.assertIn('injected pairing failure', text)
        self.assertIn('Joining again', text)
        # One step down the chain: a hidden lead-in, since there is one.
        self.assertGreater(self.hidden(output), 0)
        self.assertEqual(list(first.parent.glob('.meedya-join-*')), [])

    def test_not_enough_room_stops_a_join_before_anything_is_made(self):
        first, second, output = self.pair('room')
        chosen = [(first, 13, None), (second, 40, 83)]
        room = type('Room', (), {'free': 1})
        with patch.object(worker.shutil, 'disk_usage', return_value=room), self.assertRaises(AssertionError) as error:
            self.join(chosen, output)
        self.assertIn('Not enough free space', str(error.exception))
        self.assertFalse(output.exists())
        self.assertEqual(list(first.parent.glob('.meedya-*')), [])
        # The same join, with room, is made, so the refusal was about room and nothing else.
        self.join(chosen, output)
        self.assertTrue(output.exists())

    def test_the_estimate_counts_a_re_compressed_start(self):
        movie = {'streams': [{'codec_type': 'video', 'codec_name': 'hevc', 'width': 1920, 'height': 1080,
                              'pix_fmt': 'yuv420p10le', 'disposition': {}}]}
        self.assertEqual(worker.recompression_bytes(movie, 10), exact_starts.run_bytes(movie['streams'][0], 10))
        self.assertGreater(worker.recompression_bytes(movie, 10), 10 * 1920 * 1080 * 3)

    def test_stop_leaves_nothing_behind(self):
        first, second, output = self.pair('stop')
        for name in ('check_recompressions', 'check_apple_runs'):
            with self.subTest(stopped_in=name):
                target = worker if name == 'check_recompressions' else lead_in_checks
                with patch.object(target, name, side_effect=worker.job_control.Cancelled()), \
                        self.assertRaises(worker.job_control.Cancelled):
                    self.join([(first, 13, None), (second, 40, 83)], output)
                self.assertFalse(output.exists())
                self.assertEqual(list(first.parent.glob('.meedya-*')), [])

    def test_stop_during_encoding_in_mp4_ends_the_encoder_and_leaves_nothing(self):
        import media_fixtures as media
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            source = folder / 'long.mp4'
            subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                            'testsrc2=s=1920x1080:r=25:d=12', '-vf', 'format=yuv420p', '-c:v', 'libx265', '-preset',
                            'ultrafast', '-x265-params', 'log-level=none:keyint=290:min-keyint=290:scenecut=0',
                            '-tag:v', 'hvc1', source], check=True, capture_output=True, timeout=120)
            home, out = folder / 'home', folder / 'out'
            home.mkdir()
            out.mkdir()
            job = {'sources': [str(source)], 'destination': str(out / 'joined.mp4'),
                   'trims': [{'start': '2', 'unit': 'frames'}], 'exactStarts': {'mp4': 'recompress'}}
            printed = folder / 'printed.txt'
            with printed.open('w') as log:
                process = subprocess.Popen([sys.executable, '-B', str(Path(worker.__file__)), '--join',
                                            json.dumps(job)], stdout=log, stderr=subprocess.STDOUT,
                                           env=dict(os.environ, HOME=str(home)), start_new_session=True)
            try:
                encoder, deadline = None, time.monotonic() + 120
                while encoder is None and time.monotonic() < deadline and process.poll() is None:
                    found = subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid), '-f', 'c:v libx265'],
                                           capture_output=True, text=True).stdout.split()
                    encoder = int(found[0]) if found else None
                    time.sleep(0.05)
                self.assertIsNotNone(encoder, printed.read_text()[-2000:])
                time.sleep(0.5)
                os.kill(process.pid, signal.SIGTERM)
                status = process.wait(timeout=60)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            self.assertEqual(status, 130, printed.read_text()[-2000:])
            with self.assertRaises(ProcessLookupError):
                os.kill(encoder, 0)
            self.assertEqual(subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid)],
                                            capture_output=True).stdout, b'')
            self.assertEqual(list(out.iterdir()), [])

    def test_settings_and_a_sections_own_choice_change_the_method(self):
        first, second, _ = self.clips('asked', extra=':bframes=0')
        chosen = [(first, 13, None), (second, 40, 83)]
        cases = (('lead-in', {'exactStarts': {'mp4': 'lead-in'}}, True),
                 ('keyframe', {'exactStarts': {'mp4': 'keyframe'}}, False),
                 ('automatic', {'exactStarts': {'mp4': 'automatic'}}, False))
        for name, job, hides in cases:
            with self.subTest(setting=name):
                output = first.parent / f'asked-{name}.mp4'
                text = self.join(chosen, output, **job)
                self.assertEqual(self.hidden(output) > 0, hides)
                if name == 'keyframe':
                    self.assertIn('You asked for sections to start at a keyframe', text)
                if name == 'automatic':
                    self.assertEqual(text.count('the re-compressed pictures match'), 2)
        # One section's own choice beats the setting; the other keeps it.
        output = first.parent / 'asked-own.mp4'
        trims = [{'start': '13', 'unit': 'frames', 'method': 'keyframe'},
                 {'start': '40', 'end': '83', 'unit': 'frames'}]
        with patch.dict(os.environ, {'MEEDYA_APPLE_DECODE': str(self.helper)}):
            text = sections_joined(chosen, output, {'trims': trims})
        self.assertEqual(text.count('the re-compressed pictures match'), 1)
        self.assertIn('You asked for sections to start at a keyframe', text)
        with self.assertRaisesRegex(ValueError, 'is not one this app knows'):
            worker.start_preference({'trims': [{'method': 'sideways'}]}, 0, '.mp4')
        # A choice that MKV cannot offer gives way to the next in the chain.
        self.assertEqual(worker.start_preference({'exactStarts': {'mkv': 'keyframe'}}, 0, '.mkv'), 'keyframe')

    def test_a_run_longer_than_the_limit_is_hidden_in_a_lead_in(self):
        first, second, output = self.pair('long')
        with patch.object(exact_starts, 'MAX_RUN_PICTURES', 3):
            text = self.join([(first, 13, None), (second, 40, 83)], output)
        self.assertIn('a re-compressed start was not used, because 13 pictures would be re-compressed', text)
        self.assertGreater(self.hidden(output), 0)


if __name__ == '__main__':
    unittest.main()
