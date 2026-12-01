# Put one re-compressed section together by itself and check what the checks catch.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for assemble_section and verify_section (docs/plans/exact-starts.md 4.3.4 and 4.3.7) on generated clips.

They need FFmpeg with x265 and MKVToolNix and are skipped without them. test_exact_sections.py tests whole joins.
"""
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_sections
import exact_starts as rules
import lossless
import media_fixtures as media
import remux_helper as worker

MKVMERGE = shutil.which('mkvmerge')


def decoded(path, pixels):
    listing = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-noautorotate', '-i', str(path), '-map',
                              '0:V:0', '-fps_mode', 'passthrough', '-pix_fmt', pixels, '-f', 'framemd5', '-'],
                             capture_output=True, text=True, check=True, timeout=120).stdout
    return [digest for _, digest in lossless.picture_hashes(listing)]


@unittest.skipUnless(media.has_encoder('libx265') and MKVMERGE, 'needs FFmpeg with x265, and MKVToolNix')
class SectionTests(unittest.TestCase):
    def source(self, folder, pixels, turn=()):
        path = folder / 'plain.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4',
                  '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=5:d=4', '-vf', f'format={pixels}', '-c:v',
                  'libx265', '-tag:v', 'hvc1', '-x265-params',
                  'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1', '-c:a', 'aac', path)
        if not turn:
            return path
        turned = folder / 'turned.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *turn, '-i', path, '-c', 'copy', turned)
        return turned

    def section(self, folder, source, frame=33):
        movie = worker.join_probe(source)
        video = movie['streams'][0]
        packets = worker.read_clip_packets(source)
        start = Fraction(frame - 1, 25)
        choice = rules.choose_start_method(video, '.mkv', packets[0], start, None)
        self.assertEqual(choice['method'], 'recompress')
        # The AAC track keeps one packet from before the chosen picture, to start its decoder.
        planned = worker.plan_exact_start(packets, 0, start, None, set(), choice, {1: 1}, {1})
        work = folder / 'section'
        work.mkdir()
        made = exact_sections.assemble_section(worker, MKVMERGE, source, movie, packets, planned, work)
        return movie, packets, planned, made

    def test_pictures_keyframe_and_orientation(self):
        for pixels, turn in (('yuv420p', ()), ('yuv420p10le', ()), ('yuv420p', ('-display_rotation', '90',
                                                                                '-display_hflip'))):
            with self.subTest(pixels=pixels, turn=turn), tempfile.TemporaryDirectory() as held:
                folder = Path(held)
                source = self.source(folder, pixels, turn)
                movie, packets, planned, made = self.section(folder, source)
                written = exact_sections.verify_section(worker, source, movie, packets, planned, made)
                output = made['output']
                self.assertEqual(decoded(output, pixels), decoded(source, pixels)[32:])
                # The first copied keyframe follows the 18 pictures encoded again, at its own time.
                self.assertEqual(len(planned['recompress']), 18)
                self.assertTrue(written[0][18]['key'])
                self.assertLess(abs(written[0][18]['pts'] - Fraction(18, 25)), Fraction(1, 500))
                result = worker.join_probe(output)
                self.assertEqual([worker.join_track_signature(track) for track in result['streams']],
                                 [worker.join_track_signature(track) for track in movie['streams']])

    def test_the_check_catches_another_picture_and_moved_sound(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held)
            source = self.source(folder, 'yuv420p')
            movie, packets, planned, made = self.section(folder, source)
            later = dict(planned, recompress=[pts + Fraction(1, 25) for pts in planned['recompress']])
            with self.assertRaises(ValueError):
                exact_sections.verify_section(worker, source, movie, packets, later, made)
            moved = folder / 'moved.mkv'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-copyts', '-i', made['output'], '-itsoffset',
                      '0.05', '-i', made['output'], '-map', '0:v', '-map', '1:a', '-c', 'copy',
                      '-avoid_negative_ts', 'disabled', moved)
            with self.assertRaisesRegex(ValueError, 'timing or sync|moved'):
                exact_sections.verify_section(worker, source, movie, packets, planned, dict(made, output=moved))


if __name__ == '__main__':
    unittest.main()
