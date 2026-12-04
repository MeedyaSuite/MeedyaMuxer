# Check that the trim player ends every FFmpeg process it starts.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Builds src/TrimPlayer.swift with a check program and runs it on generated clips. No window is opened.

Skipped without swiftc, FFmpeg and ffprobe. The sound in the clips is silence.
"""
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_starts as rules
import media_fixtures as media
import broadcast_fixtures as fixtures
import remux_helper as worker
from test_exact_starts import EXACT_START_CASES, PACKETS

FFMPEG = shutil.which('ffmpeg')


def command_of(pid):
    return subprocess.run(['/bin/ps', '-o', 'command=', '-p', pid], capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(FFMPEG and shutil.which('ffprobe') and shutil.which('swiftc'),
                     'swiftc, ffmpeg and ffprobe are needed')
class TrimPlayerProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name).resolve()
        cls.program = cls.folder / 'trim-player-check'
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        str(ROOT / 'src/TrimPlayer.swift'), str(ROOT / 'src/ResizableSheet.swift'), str(ROOT / 'src/SettingsStore.swift'), str(ROOT / 'tests/trim_player_check.swift'),
                        '-o', str(cls.program)], check=True, capture_output=True, timeout=300)
        one, two, endless = (cls.folder / name for name in ('one.mp4', 'two.mp4', 'endless.mp4'))
        # Long and large enough that FFmpeg fills its pipe long before the clip ends.
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=40', '-f', 'lavfi',
                        '-i', 'anullsrc=r=48000:cl=stereo', '-t', '40', '-c:v', 'mpeg4', '-c:a', 'aac', str(one)],
                       check=True, timeout=120)
        shutil.copyfile(one, two)
        os.mkfifo(endless)
        cls.clips = [str(one), str(two), str(endless)]

    def check(self, *extra):
        result = subprocess.run([str(self.program), *self.clips, *extra], capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_stopping_switching_and_closing_leave_no_process(self):
        self.assertIn('PASSED', self.check())

    def test_a_television_recording_opens_and_shows_pictures(self):
        recording = self.folder / 'recording.ts'
        fixtures.make_transport(recording, seconds=3)
        result = subprocess.run([str(self.program), str(recording), str(recording), self.clips[2], 'television'],
                                capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASSED', result.stdout)
        self.assertIn('PICTURES 75', result.stdout)

    def test_quitting_leaves_no_process(self):
        lines = dict((line.split(' ', 1) + [''])[:2] for line in self.check('quit').splitlines())
        started = lines['STARTED'].split()
        self.assertGreaterEqual(len(started), 3)
        time.sleep(1)
        # Only a process still working on this test's own files counts, and only such a process is ended.
        left = [pid for pid in started if str(self.folder) + '/' in command_of(pid)]
        for pid in left:
            os.kill(int(pid), signal.SIGKILL)
        self.assertEqual((left, lines['QUIT'].split()), ([], []))


@unittest.skipUnless(FFMPEG and shutil.which('ffprobe') and shutil.which('swiftc'),
                     'swiftc, ffmpeg and ffprobe are needed')
class TrimPlayerStartTests(unittest.TestCase):
    """The trim player says how a section will start by its own copy of the worker's rules."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name).resolve()
        cls.program = cls.folder / 'start-method-check'
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        str(ROOT / 'src/TrimPlayer.swift'), str(ROOT / 'src/ResizableSheet.swift'), str(ROOT / 'src/SettingsStore.swift'), str(ROOT / 'tests/start_method_check.swift'),
                        '-o', str(cls.program)], check=True, capture_output=True, timeout=300)

    def player(self, mode, cases):
        listed = self.folder / f'{mode}.json'
        listed.write_text(json.dumps(cases), encoding='utf-8')
        result = subprocess.run([str(self.program), mode, str(listed)], capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return [tuple(line.split('\t', 1)) for line in result.stdout.splitlines()]

    def worker_says(self, choice):
        if choice is None or choice['method'] == 'copy':
            return 'copy', ''
        method = choice['method'] if choice['method'] == 'keyframe' else f'{choice["method"]} {choice["frames"]}'
        return method, choice['message']

    def test_every_row_the_player_can_see_matches_the_worker(self):
        # Track pairing and the tools present are the worker's to know. No row's outcome as built depends on them
        # in a way the player shows, so those rows are left to the worker.
        seen = [row for row in EXACT_START_CASES if not {'reordered', 'encoder', 'appender'} & set(row[3])]
        # And starts beyond the table: sound the join cannot line up, and a frame after the last keyframe.
        extra = [('hevc', 'yuv420p', '.mp4', {}, 17, 'alac'), ('hevc', 'yuv420p', '.mkv', {}, 37, None),
                 ('h264', 'yuv420p', '.mp4', {}, 21, None)]
        cases = [(*row[:4], 17, None, False) for row in seen] + [(*row, False) for row in extra]
        # PCM sound can be placed in a first section only (#152).
        cases += [('hevc', 'yuv420p', extension, {}, 17, 'pcm_s16le', later)
                  for extension in ('.mp4', '.mkv') for later in (False, True)]
        cases += [('hevc', 'yuv420p', '.mkv', {}, 17, sound, False) for sound in ('flac', 'vorbis', 'aac')]
        # Ends either side of the keyframe after the start, which an MKV re-compression has to reach.
        cases = [(*case, None) for case in cases]
        cases += [('hevc', 'yuv420p', '.mkv', {}, 17, None, False, end) for end in (18, 20, 21, 30)]
        rows, wanted = [], []
        for codec, pixels, extension, flags, frame, sound, later, end in cases:
            rows.append({'codec': codec, 'pixels': pixels, 'output': extension[1:], 'frame': frame,
                         'bFrames': 'has_b_frames' in flags, 'fieldOrder': flags.get('field_order'),
                         'sound': sound, 'later': later, 'end': end,
                         'prefer': flags.get('prefer'), 'width': flags.get('width'), 'height': flags.get('height')})
            video = {'codec_name': codec, 'pix_fmt': pixels,
                     **{key: value for key, value in flags.items() if key not in ('prefer',)}}
            movie = {'streams': [{'codec_type': 'audio', 'codec_name': sound}] if sound else []}
            obstacle = worker.lead_in_obstacle(movie, int(later), None, False)
            wanted.append(self.worker_says(rules.choose_start_method(
                video, extension, PACKETS, Fraction(frame - 1, 25), None if end is None else Fraction(end, 25),
                obstacle=obstacle, append_obstacle=worker.append_obstacle([movie]),
                prefer=flags.get('prefer', 'automatic'))))
        answers = self.player('table', rows)
        self.assertEqual(len(answers), len(wanted))   # zip(strict=True) needs Python 3.10
        for row, found, expected in zip(rows, answers, wanted):
            with self.subTest(**row):
                self.assertEqual(found, expected)

    @unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265'), 'needs x264 and x265')
    def test_generated_clips_are_read_the_same_way_by_both(self):
        clips = [media.make_clip(self.folder / 'hevc-plain.mp4', media.HEVC, 0, b_frames=0),
                 media.make_clip(self.folder / 'hevc-reordered.mp4', media.HEVC, 1),
                 media.make_clip(self.folder / 'h264-plain.mov', media.H264, 2, b_frames=0),
                 media.make_clip(self.folder / 'h264-reordered.mkv', media.H264, 3),
                 media.make_clip(self.folder / 'flac-sound.mkv', media.H264, 4, b_frames=0, codec='alac')]
        cases, wanted = [], []
        for clip in clips:
            movie = worker.join_probe(clip)
            for extension in ('.mp4', '.mkv'):
                cases.append([str(clip), '1.459', extension[1:]])
                choice = worker.join_start_choices([clip], [movie], [(Fraction('1.459'), None)], extension, False)[0]
                wanted.append(self.worker_says(choice))
        found = self.player('clips', cases)
        self.assertEqual(len(found), len(wanted))   # zip(strict=True) needs Python 3.10
        for case, got, expected in zip(cases, found, wanted):
            with self.subTest(clip=Path(case[0]).name, output=case[2]):
                self.assertEqual(got, expected)
        self.assertEqual({method.split()[0] for method, _ in found}, {'lead-in', 'recompress', 'keyframe'})


if __name__ == '__main__':
    unittest.main()
