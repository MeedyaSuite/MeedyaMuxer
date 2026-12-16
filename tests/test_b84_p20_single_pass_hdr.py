# Build 84 P20 (#544, D-363): several video tracks converted for Dolby Vision are staged in a single pass over the source.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

When more than one video track of one file is converted for Dolby Vision, the worker used to copy each track out of the
source, fingerprint it and time it one track at a time, reading the whole source about three times per track. It now copies
all chosen tracks out in ONE FFmpeg run and fingerprints and times every video track in ONE FFprobe run. Every safety check is
kept: each converted track is compared packet by packet with the source, checked sample by sample, and compared again after
the copy; a failure on any track stops the job and saves nothing; a stop request removes the staging folder.

The clip is generated (1 second, 10-bit PQ, two HEVC video tracks of different sizes, with mastering data and MaxCLL in the
video itself). The Dolby Vision tool is a stand-in script (set through MEEDYA_DOVI_TOOL) that writes one fake RPU per frame,
so most tests do not depend on the real tool; one case uses the real tool when it is installed. Needs FFmpeg with x265.
Nothing is played."""
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr
import media_fixtures as media
import remux_helper as worker

# Mastering display and light level for the two tracks (different values so each track is recognisable).
MASTER_A = 'G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)'
MASTER_B = 'G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(4000000,50)'
READY = bool(media.FFMPEG and media.has_encoder('libx265'))
MAX_A, MAX_B = 1000.0, 400.0
REAL_DOVI = '/opt/homebrew/bin/dovi_tool'
# The worker program, to run a job as the app does (--job) when a stop request is tried.
WORKER = Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'remux_helper.py'

# A stand-in for dovi_tool. It answers --version, generate (one fake RPU per frame), info --summary and info -f 0. Which
# `generate` run fails, or waits to be stopped, is set through environment variables (FAKE_DOVI_*). Each run is counted.
FAKE_DOVI = '''#!%(python)s
import json, os, sys, time
args = sys.argv[1:]
if args[:1] == ['--version']:
    print('dovi_tool 2.0.0')
elif args[:1] == ['generate']:
    counter = os.environ['FAKE_DOVI_COUNT']
    with open(counter, 'a') as handle:
        handle.write('x')
    runs = len(open(counter).read())
    if os.environ.get('FAKE_DOVI_FAIL_RUN') == str(runs):
        sys.stderr.write('fake dovi_tool: this run is made to fail\\n')
        sys.exit(3)
    if os.environ.get('FAKE_DOVI_WAIT_RUN') == str(runs):
        open(os.environ['FAKE_DOVI_MARKER'], 'w').write('waiting')
        time.sleep(120)
    length = json.load(open(args[args.index('-j') + 1]))['length']
    # Every record: start code, the three bytes every RPU starts with, then two bytes that differ per frame (never zero,
    # so no start code can appear inside).
    data = b''.join(b'\\x00\\x00\\x00\\x01\\x19\\x08\\x09' + bytes([1 + i %% 250, 1 + i // 250]) + b'\\x55' * 8
                    for i in range(length))
    open(args[args.index('-o') + 1], 'wb').write(data)
elif args[:1] == ['info'] and '--summary' in args:
    print('Frames: fake')
elif args[:1] == ['info'] and '-f' in args:
    print(json.dumps({'dovi_profile': 8}))
else:
    sys.stderr.write('fake dovi_tool: not understood\\n')
    sys.exit(2)
'''


# Make the two-track source: a 1 second MKV with two HEVC video tracks (320x180 and 256x144).
def make_source(folder):
    path = Path(folder) / 'two-tracks.mkv'
    common = 'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc'
    params = 'log-level=none:keyint=12:hdr10=1:repeat-headers=1:master-display=%s:max-cll=1000,400'
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y',
              '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=1', '-f', 'lavfi', '-i', 'testsrc2=s=256x144:r=24:d=1',
              '-map', '0:v', '-map', '1:v', '-vf', common, '-c:v', 'libx265',
              '-x265-params:v:0', params % MASTER_A, '-x265-params:v:1', params % MASTER_B, '-tag:v', 'hvc1', path)
    return path


# Write the stand-in dovi_tool in the folder and return its path.
def make_fake_tool(folder):
    path = Path(folder) / 'dovi_tool'
    path.write_text(FAKE_DOVI % {'python': sys.executable})
    path.chmod(0o755)
    return path


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# The convert-to-Dolby-Vision request for one track (profile 8.1 generated from the HDR10 in the video).
def ops():
    return hdr.normalize_ops({'generate_dolby_vision': 'hdr10'})


# Every .meedya- staging folder left in a folder.
def leftovers(folder):
    return sorted(p.name for p in Path(folder).iterdir() if p.name.startswith('.meedya-'))


@unittest.skipUnless(READY, 'FFmpeg with x265 is needed')
class SinglePassStaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.source = make_source(cls.scratch)
        cls.fake = make_fake_tool(cls.scratch)
        cls.source_hash = sha256(cls.source)
        # Stream numbers of the two video tracks.
        cls.indices = [s['index'] for s in worker.probe(cls.source)['streams'] if s['codec_type'] == 'video']

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(dir=self.scratch))
        self.counter = self.out / 'dovi-runs'
        # After every case the source must be byte for byte what it was.
        self.addCleanup(lambda: self.assertEqual(sha256(self.source), self.source_hash, 'the source was changed'))
        self.environment = {'MEEDYA_DOVI_TOOL': str(self.fake), 'FAKE_DOVI_COUNT': str(self.counter)}

    # Run worker.remux in this process with the stand-in tool.
    def convert(self, name, tracks, extra_environment=None):
        output = self.out / name
        with mock.patch.dict(os.environ, dict(self.environment, **(extra_environment or {}))):
            worker.remux(self.source, output, lambda _: None, hdr_conversions={t: ops() for t in tracks})
        return output

    # The brightest mastering value (nits) found in the video of each track, by track number, read from the video itself.
    def mastering(self, path):
        found = worker.analyze_movie_hdr(path, worker.probe(path))
        return {index: float(info['mastering']['max_luminance']) for index, info in found.items()}

    def video(self, path):
        return [s for s in worker.probe(path)['streams'] if s['codec_type'] == 'video']

    # Scenario: convert only the second track, into each container. The first track's packets must be byte-identical to
    # the source's; the second must carry a profile 8 record with compatibility 1 and keep the mastering data.
    def test_converting_the_second_track_only(self):
        first, second = self.indices
        first_out, second_out = 0, 1
        for extension in ('mp4', 'mkv', 'mov'):
            with self.subTest(extension=extension):
                output = self.convert(f'one.{extension}', [second])
                self.assertEqual(worker.stream_packet_digest(self.source, first),
                                 worker.stream_packet_digest(output, 0))
                videos = self.video(output)
                self.assertEqual(len(videos), 2)
                record = worker.dovi_side_data(videos[1])
                self.assertIsNotNone(record)
                self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 1))
                self.assertIsNone(worker.dovi_side_data(videos[0]))
                # The mastering data is still in the video itself (the converted track's own values, not the other's).
                self.assertEqual(self.mastering(output), {first_out: MAX_A, second_out: MAX_B})
                self.assertEqual(leftovers(self.out), [])

    # Scenario: convert both tracks. Both carry the record; the stand-in tool ran once per track.
    def test_converting_both_tracks(self):
        output = self.convert('both.mp4', self.indices)
        for video in self.video(output):
            record = worker.dovi_side_data(video)
            self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 1))
        self.assertEqual(self.mastering(output), {0: MAX_A, 1: MAX_B})
        self.assertEqual(len(self.counter.read_text()), 2)
        self.assertEqual(leftovers(self.out), [])

    # Scenario (#546 item 1): the stage line for a track is sent just before that track's own conversion, one line per track
    # in track order, not all together at the start. Failure means the app shows the last track's label for the whole stage.
    def test_each_track_is_named_just_before_its_own_conversion(self):
        lines = []
        output = self.out / 'named.mp4'
        with mock.patch.dict(os.environ, self.environment):
            worker.remux(self.source, output, lambda _: None, hdr_conversions={t: ops() for t in self.indices},
                         report_statistics=lambda text, fields=None: lines.append(text))
        named = [text for text in lines if text.startswith('Changing the HDR data')]
        self.assertEqual(named, [f'Changing the HDR data of video track {index + 1} ({n + 1} of 2)'
                                 for n, index in enumerate(self.indices)])

    # Scenario (#546 item 2): the single copy run reports a rising fraction between 0 and 1 and ends near 1.
    def test_the_copy_run_reports_progress(self):
        seen = []
        worker.run_with_fraction([worker.tool('ffmpeg'), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', 'testsrc=d=1:r=10',
                                  '-f', 'null', '-'], 1.0, seen.append)
        self.assertTrue(seen)
        self.assertTrue(all(0.0 <= value <= 1.0 for value in seen), seen)
        self.assertGreaterEqual(max(seen), 0.9)
        # A failing command still raises with FFmpeg's own text.
        with self.assertRaises(RuntimeError):
            worker.run_with_fraction([worker.tool('ffmpeg'), '-v', 'error', '-i', '/nonexistent/x.mkv', '-f', 'null', '-'], 1.0, seen.append)

    # Scenario: the tool fails on the second track. The job stops, leaves no output and no staging folder.
    def test_a_failure_on_the_second_track_saves_nothing(self):
        output = self.out / 'fails.mp4'
        with self.assertRaises(RuntimeError) as caught:
            self.convert('fails.mp4', self.indices, {'FAKE_DOVI_FAIL_RUN': '2'})
        self.assertIn('fake dovi_tool', str(caught.exception))
        self.assertFalse(output.exists())
        self.assertEqual(leftovers(self.out), [])

    # Scenario: a stop request (SIGTERM) while the tool is working on the second track. Exit 130, no output, no staging.
    def test_a_stop_while_staging_removes_everything(self):
        output = self.out / 'stopped.mp4'
        marker = self.out / 'marker'
        job = {'source': str(self.source), 'destination': str(output), 'subtitles': True, 'aac': False, 'titles': '',
               'package': False, 'overwrite': False, 'audio_changes': False, 'lookup': False, 'trickplay': False,
               'catalog_artwork': False, 'cea_formats': [],
               'hdr_streams': [{'stream': i, 'generate_dolby_vision': 'hdr10'} for i in self.indices]}
        environment = dict(os.environ, **self.environment, FAKE_DOVI_WAIT_RUN='2', FAKE_DOVI_MARKER=str(marker))
        process = subprocess.Popen([sys.executable, '-B', str(WORKER), '--job', json.dumps(job)], env=environment,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.monotonic() + 90
            while not marker.exists():
                self.assertIsNone(process.poll(), 'the worker ended before the tool was running')
                self.assertLess(time.monotonic(), deadline, 'the second run of the tool never started')
                time.sleep(0.1)
            process.send_signal(signal.SIGTERM)
            text = process.communicate(timeout=30)[0]
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        self.assertEqual(process.returncode, 130, text)
        self.assertFalse(output.exists())
        self.assertEqual(leftovers(self.out), [])

    # Scenario: count the programs that read the source while tracks are staged. One FFmpeg run copies all chosen tracks
    # and one FFprobe run fingerprints and times them, for one converted track and for two alike (before this change it was
    # one copy, one fingerprint and one timing read per track).
    def test_the_source_is_read_twice_in_total_whatever_the_number_of_tracks(self):
        counts = {}
        real_popen = subprocess.Popen
        for tracks in ([self.indices[1]], self.indices):
            calls = []

            def record(command):
                command = [str(part) for part in command]
                if any(part in (str(self.source), os.path.realpath(self.source)) for part in command) and Path(command[0]).name in ('ffmpeg', 'ffprobe'):
                    calls.append(command)

            class Recording(real_popen):
                def __init__(self, command, *args, **kwargs):
                    record(command)
                    super().__init__(command, *args, **kwargs)

            # subprocess.run starts its program through Popen, so recording Popen sees every program once.
            with mock.patch.object(worker.subprocess, 'Popen', Recording):
                self.convert(f'count{len(tracks)}.mp4', tracks)
            staging = [c for c in calls if (Path(c[0]).name == 'ffmpeg' and any(part.endswith('split.mp4') for part in c))
                       or (Path(c[0]).name == 'ffprobe' and '-show_packets' in c and '-select_streams' in c)]
            counts[len(tracks)] = len(staging)
        # Staging reads the source twice (one copy run, one fingerprint-and-timing run) for one track and for two.
        self.assertEqual(counts[1], 2)
        self.assertEqual(counts[2], 2)

    # Scenario: the same conversion with the real dovi_tool, when it is installed.
    @unittest.skipUnless(os.path.exists(REAL_DOVI), 'the real dovi_tool is not installed')
    def test_with_the_real_dovi_tool(self):
        output = self.out / 'real.mp4'
        with mock.patch.dict(os.environ, {'MEEDYA_DOVI_TOOL': REAL_DOVI}):
            worker.remux(self.source, output, lambda _: None, hdr_conversions={i: ops() for i in self.indices})
        for video in self.video(output):
            record = worker.dovi_side_data(video)
            self.assertEqual((record['dv_profile'], record['dv_bl_signal_compatibility_id']), (8, 1))
        self.assertEqual(leftovers(self.out), [])


if __name__ == '__main__':
    unittest.main()
