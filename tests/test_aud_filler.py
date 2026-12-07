# Access-unit delimiters and filler data are not a functional loss (D-108, D-111): what each path does with them.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated H.264 and HEVC files that carry access-unit delimiters (AUD: H.264 unit type 9, HEVC type 35). mkvmerge
drops them (MKV and MP4 store each picture as its own packet, so nothing is lost); FFmpeg's transport-stream writer puts
one in front of every picture again. The app writes no transport stream of video itself, so this pins the measured
behaviour of the tool it would use, and shows that the app's copy and join checks do not call the removal a lost detail."""
# How it fits: video in MP4 or transport streams carries optional marker units that MKV does not keep: access-unit
# delimiters (AUD, a marker at the start of each picture) and filler data (padding that makes a constant-bit-rate file
# constant). mkvmerge drops both. Decisions D-108 and D-111 say this is not a functional loss, so the app must not report
# it as "Not kept". These tests measure the real behaviour of FFmpeg and mkvmerge on generated clips and check that the
# worker's remux and join do not warn. A failure means either a tool changed behaviour or the app started to report a false loss.
# Imports: io (captured output), pathlib, re (finding start codes), shutil, subprocess, sys, tempfile, unittest, mock.patch.
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# The worker's source folder is not a package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# The tests folder, for media_fixtures (makes clips and finds encoders).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

# True only when FFmpeg with the x264 and x265 encoders and mkvmerge are all present; otherwise both test classes skip.
READY = bool(media.FFMPEG and media.has_encoder('libx264') and media.has_encoder('libx265') and shutil.which('mkvmerge'))


# Counts, in the first video stream of a file, the pictures, the AUD units and the filler units. form is "h264" or "hevc": the video is copied out as a raw stream (Annex B, units separated by 00 00 01 start codes) and the unit types are read from the byte after each start code. Returns (pictures, delimiters, filler).
def counts(path, form):
    """(pictures, access-unit delimiters, filler units) in the video as FFmpeg writes it out as a raw stream."""
    # FFmpeg writes the raw video stream to standard output ("-" is stdout); "-c copy" avoids re-encoding.
    raw = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v:0', '-c', 'copy', '-f',
                          form, '-'], capture_output=True).stdout
    # ffprobe counts the stream's packets (one per picture); the output may carry a trailing comma, which is stripped.
    packets = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                              'stream=nb_read_packets', '-of', 'csv=p=0', str(path)], capture_output=True,
                             text=True).stdout.split()[0].strip(',')
    # The first byte after each 3-byte start code holds the unit type.
    kinds = [raw[found.end()] for found in re.finditer(b'\x00\x00\x01', raw)]
    # H.264: type is the low 5 bits; 9 is an access-unit delimiter, 12 is filler data.
    if form == 'h264':
        types = [kind & 31 for kind in kinds]
        return int(packets), types.count(9), types.count(12)
    # HEVC: type is bits 1 to 6 of the first header byte; 35 is an access-unit delimiter, 38 is filler data.
    types = [(kind >> 1) & 63 for kind in kinds]
    return int(packets), types.count(35), types.count(38)


@unittest.skipUnless(READY, 'FFmpeg with x264 and x265 and MKVToolNix are needed')
# Protects D-108: delimiters are dropped by mkvmerge, FFmpeg's transport stream writer adds one per picture again, and the app does not call the dropped delimiters a lost detail on remux or join. Failure means a tool's behaviour changed or the app raises a false alarm.
class AccessUnitDelimiterTests(unittest.TestCase):
    @classmethod
    # Runs once: makes a 2-second 25 fps H.264 clip and an HEVC clip that carry delimiters (encoder option aud=1) with a keyframe every 25 pictures.
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.h264 = cls.folder / 'aud.mp4'
        # testsrc2 is FFmpeg's generated test pattern, so no real media is used.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  '-c:v', 'libx264', '-x264-params', 'aud=1', '-g', '25', cls.h264)
        cls.hevc = cls.folder / 'audh.mp4'
        # -tag:v hvc1 is the MP4 sample entry name that Apple software expects for HEVC.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  '-c:v', 'libx265', '-x265-params', 'aud=1:log-level=error', '-g', '25', '-tag:v', 'hvc1', cls.hevc)

    # Helper: remuxes source into an MKV file in the scratch folder with mkvmerge (quiet) and returns its path; raises if it fails.
    def mkv(self, source, name):
        path = self.folder / name
        subprocess.run(['mkvmerge', '-q', '-o', str(path), str(source)], check=True)
        return path

    # Scenario: the H.264 source has 50 pictures and 50 delimiters; after mkvmerge there are none; writing either to a transport stream puts one back in front of every picture. A failure means one of those behaviours changed.
    def test_mkvmerge_drops_the_h264_delimiters_and_a_transport_stream_gets_one_per_picture_again(self):
        pictures, found, filler = counts(self.h264, 'h264')
        self.assertEqual((pictures, found), (50, 50))
        made = self.mkv(self.h264, 'aud.mkv')
        self.assertEqual(counts(made, 'h264')[1], 0)
        for source in (self.h264, made):
            out = self.folder / f'{source.stem}-{source.suffix[1:]}.ts'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', source, '-c', 'copy', '-f', 'mpegts', out)
            pictures, found, filler = counts(out, 'h264')
            self.assertEqual((pictures, found), (50, 50), source.name)

    # Scenario: the HEVC equivalent. NOTE: unlike the H.264 test, the MKV leg is not asserted to hold no delimiters; only the transport stream result is checked.
    def test_the_same_for_hevc(self):
        made = self.mkv(self.hevc, 'audh.mkv')
        for source in (self.hevc, made):
            out = self.folder / f'{source.stem}-{source.suffix[1:]}.ts'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', source, '-c', 'copy', '-f', 'mpegts', out)
            pictures, found, filler = counts(out, 'hevc')
            self.assertEqual(found, pictures, source.name)

    def test_the_app_does_not_call_dropped_delimiters_a_lost_detail(self):
        # A remux into MKV and a join into MKV both finish, and neither names the delimiters as not kept.
        for source in (self.h264, self.hevc):
            with self.subTest(source=source.name):
                output = self.folder / f'remuxed-{source.stem}.mkv'
                # Collects the progress lines the worker prints, so the test can search them for "Not kept".
                lines = []
                worker.remux(source, output, lines.append)
                self.assertTrue(output.exists())
                self.assertFalse([line for line in lines if 'Not kept' in line], lines)
                joined = self.folder / f'joined-{source.stem}.mkv'
                other = self.folder / f'second-{source.name}'
                # Join the clip with a copy of itself.
                shutil.copy(source, other)
                job = {'sources': [str(source), str(other)], 'destination': str(joined)}
                # Patch out the run log and failure report, and capture standard output so it can be searched.
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()) as printed, \
                        patch.object(worker, 'report_failure') as failed:
                    try:
                        worker.run_join_job(job)
                    # A failed join exits; turn that into a test failure showing what report_failure was called with.
                    except SystemExit:
                        self.fail(str(failed.call_args))
                self.assertTrue(joined.exists())
                self.assertNotIn('Not kept', printed.getvalue())


@unittest.skipUnless(READY, 'FFmpeg with x264 and x265 and MKVToolNix are needed')
# D-111, R19-A: protects the documented consequence that mkvmerge drops filler data and nothing recreates it, so a constant-bit-rate file gets smaller. Failure means that behaviour changed.
class FillerDataTests(unittest.TestCase):
    """D-111, R19-A: mkvmerge drops filler data too, and nothing creates it again, so a constant-bit-rate file loses the
    padding that made it constant. Playback is unaffected; the file is not byte-identical."""

    @classmethod
    # Runs once: makes a clip encoded with x264's constant-bit-rate HRD signalling (nal-hrd=cbr), which makes the encoder pad with filler units.
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.cbr = cls.folder / 'cbr.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=2',
                  '-c:v', 'libx264', '-g', '25', '-x264-params', 'nal-hrd=cbr:bitrate=2000:vbv-maxrate=2000:vbv-bufsize=2000',
                  cls.cbr)

    # Scenario: the clip has filler (asserted first so the test cannot pass vacuously), the MKV has none, the transport stream written from the MKV has none, and the MKV file is smaller than the original.
    def test_filler_is_dropped_by_mkvmerge_and_not_made_again(self):
        _, _, before = counts(self.cbr, 'h264')
        self.assertGreater(before, 0, 'the clip must carry filler for this test to mean anything')
        made = self.folder / 'cbr.mkv'
        subprocess.run(['mkvmerge', '-q', '-o', str(made), str(self.cbr)], check=True)
        self.assertEqual(counts(made, 'h264')[2], 0)
        out = self.folder / 'cbr.ts'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', made, '-c', 'copy', '-f', 'mpegts', out)
        self.assertEqual(counts(out, 'h264')[2], 0)
        self.assertLess(made.stat().st_size, self.cbr.stat().st_size)


if __name__ == '__main__':
    unittest.main()
