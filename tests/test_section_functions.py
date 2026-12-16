# Put one re-compressed section together by itself and check what the checks catch.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for assemble_section and verify_section (docs/plans/exact-starts.md 4.3.4 and 4.3.7) on generated clips.

They need FFmpeg with x265 and MKVToolNix and are skipped without them. test_exact_sections.py tests whole joins.
"""
# Fraction: exact rational arithmetic, so picture times such as 18/25 s are compared without rounding error.
from fractions import Fraction
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds the mkvmerge program on the search path.
import shutil
# subprocess runs ffmpeg to decode a file into per-picture checksums.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders that delete themselves.
import tempfile
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared media fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The module under test: builds and checks one re-compressed section.
import exact_sections
# The rules module that chooses how each start is made (copy or re-compress).
import exact_starts as rules
# Helper that parses ffmpeg framemd5 listings into picture hashes.
import lossless
# Test fixtures: tool paths and small generated media files.
import media_fixtures as media
# The main worker module (probing, packet reading, start planning).
import remux_helper as worker

# Path of the mkvmerge program, or None when MKVToolNix is not installed (the class below is then skipped).
MKVMERGE = shutil.which('mkvmerge')


# Decode the first video stream of a file and return one checksum per picture, so two files can be compared by what
# they show rather than by how they are stored. Inputs: the file path and the pixel format to decode into. Runs
# ffmpeg (up to 120 seconds) and raises CalledProcessError if it fails.
def decoded(path, pixels):
    # Run ffmpeg writing a framemd5 listing (one MD5 per decoded picture) to standard output.
    listing = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-noautorotate', '-i', str(path), '-map',
                              # 0:V:0 is the first real video stream (capital V skips attached cover pictures);
                              # passthrough keeps every picture and its time; pix_fmt makes hashes comparable.
                              '0:V:0', '-fps_mode', 'passthrough', '-pix_fmt', pixels, '-f', 'framemd5', '-'],
                             capture_output=True, text=True, check=True, timeout=120).stdout
    # Keep only the digest of each picture (the pairs also hold the picture number, which is not needed).
    return [digest for _, digest in lossless.picture_hashes(listing)]


# Protects assemble_section and verify_section, which build one short re-compressed piece for an exact start and then
# check it (docs/plans/exact-starts.md 4.3.4 and 4.3.7). A failure means the piece shows different pictures, loses its
# keyframe or rotation, or the check no longer notices a wrong picture or moved sound. Skipped without x265 and mkvmerge.
@unittest.skipUnless(media.has_encoder('libx265') and MKVMERGE, 'needs FFmpeg with x265, and MKVToolNix')
class SectionTests(unittest.TestCase):
    # Make a 4 second test clip (H.265 video plus AAC noise), optionally with display rotation, and return its path.
    # Inputs: scratch folder, pixel format name, optional extra ffmpeg options that set rotation or flip.
    def source(self, folder, pixels, turn=()):
        # Path of the plain clip inside the scratch folder.
        path = folder / 'plain.mp4'
        # Generate it: a test picture at 320x180, 25 pictures a second, and 4 seconds of seeded noise as sound.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4',
                  '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=5:d=4', '-vf', f'format={pixels}', '-c:v',
                  # hvc1 is the tag Apple players expect; keyint=25 puts a keyframe every second, scenecut=0
                  # stops extra keyframes, bframes and open-gop make pictures depend on later ones so the test
                  # has the awkward case an exact start must handle.
                  'libx265', '-tag:v', 'hvc1', '-x265-params',
                  'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1', '-c:a', 'aac', path)
        # Without a rotation request the plain clip is the source.
        if not turn:
            return path
        # Path of the copy that carries the rotation.
        turned = folder / 'turned.mp4'
        # Copy all streams unchanged (-c copy) while adding the display rotation or flip options before the input.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *turn, '-i', path, '-c', 'copy', turned)
        # The rotated copy is the source.
        return turned

    # Build the section for a start at the given picture number and return everything the checks need.
    # Inputs: scratch folder, source clip, and the 1-based picture number to start at (default 33).
    # Returns (movie description, packets, start plan, result of assemble_section).
    def section(self, folder, source, frame=33):
        # Probe the clip for its streams.
        movie = worker.join_probe(source)
        # The first stream is the video.
        video = movie['streams'][0]
        # Read every packet (time and size record) of the clip.
        packets = worker.read_clip_packets(source)
        # Start time in seconds: picture 33 sits at 32/25 s, as a Fraction so no rounding creeps in.
        start = Fraction(frame - 1, 25)
        # Ask the rules how to make this start in an .mkv output.
        choice = rules.choose_start_method(video, '.mkv', packets[0], start, None)
        # This start is not on a keyframe, so the rules must pick re-compressing; anything else voids the test.
        self.assertEqual(choice['method'], 'recompress')
        # The AAC track keeps one packet from before the chosen picture, to start its decoder.
        planned = worker.plan_exact_start(packets, 0, start, None, set(), choice, {1: 1}, {1})
        # Folder the section is built in.
        work = folder / 'section'
        # Create it (it must not exist yet).
        work.mkdir()
        # Build the section file with the function under test.
        made = exact_sections.assemble_section(worker, MKVMERGE, source, movie, packets, planned, work)
        # Hand back all four parts for the caller to check.
        return movie, packets, planned, made

    # Scenario: build a section from 8-bit, 10-bit and rotated sources and verify it. A failure means the section
    # shows the wrong pictures, the copied part does not begin on a keyframe at the right time, or the track
    # description (including rotation) changed.
    def test_pictures_keyframe_and_orientation(self):
        # Three cases: plain 8-bit, 10-bit, and 8-bit with a 90 degree rotation plus horizontal flip.
        for pixels, turn in (('yuv420p', ()), ('yuv420p10le', ()), ('yuv420p', ('-display_rotation', '90',
                                                                                '-display_hflip'))):
            # subTest reports each case separately; the with-statement also removes the scratch folder afterwards.
            with self.subTest(pixels=pixels, turn=turn), tempfile.TemporaryDirectory() as held:
                # The scratch folder as a Path.
                folder = Path(held)
                # Make the source clip for this case.
                source = self.source(folder, pixels, turn)
                # Build the section.
                movie, packets, planned, made = self.section(folder, source)
                # Run the check under test; it returns the written packets and raises if anything is wrong.
                written = exact_sections.verify_section(worker, source, movie, packets, planned, made)
                # The section file that was built.
                output = made['output']
                # The section must show exactly the source pictures from number 33 on (index 32 onward).
                self.assertEqual(decoded(output, pixels), decoded(source, pixels)[32:])
                # The first copied keyframe follows the 18 pictures encoded again, at its own time.
                self.assertEqual(len(planned['recompress']), 18)
                # Packet 18 of the first stream (the video) must be a keyframe, so the copied part can start there.
                self.assertTrue(written[0][18]['key'])
                # Its time must be 18/25 s within 2 ms, so the copied part follows the new pictures without a gap.
                self.assertLess(abs(written[0][18]['pts'] - Fraction(18, 25)), Fraction(1, 500))
                # Probe the finished section.
                result = worker.join_probe(output)
                # Every track's signature (codec, size, rotation and so on) must equal the source's.
                self.assertEqual([worker.join_track_signature(track) for track in result['streams']],
                                 [worker.join_track_signature(track) for track in movie['streams']])

    # Scenario: feed verify_section two deliberately wrong inputs. A failure means the check has gone blind: a section
    # with the wrong pictures, or with sound shifted out of step, would pass as good.
    def test_the_check_catches_another_picture_and_moved_sound(self):
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as held:
            # The scratch folder as a Path.
            folder = Path(held)
            # Plain 8-bit source.
            source = self.source(folder, 'yuv420p')
            # Build a correct section.
            movie, packets, planned, made = self.section(folder, source)
            # A plan claiming each re-encoded picture is one picture (1/25 s) later than it really is.
            later = dict(planned, recompress=[pts + Fraction(1, 25) for pts in planned['recompress']])
            # The check must refuse it with ValueError.
            with self.assertRaises(ValueError):
                exact_sections.verify_section(worker, source, movie, packets, later, made)
            # Path of the damaged copy.
            moved = folder / 'moved.mkv'
            # Rebuild the section taking video from the first input and sound from a second input delayed by 0.05 s.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-copyts', '-i', made['output'], '-itsoffset',
                      '0.05', '-i', made['output'], '-map', '0:v', '-map', '1:a', '-c', 'copy',
                      '-avoid_negative_ts', 'disabled', moved)
            # The check must notice the sound is out of step (message mentions timing/sync or moved).
            with self.assertRaisesRegex(ValueError, 'timing or sync|moved'):
                exact_sections.verify_section(worker, source, movie, packets, planned, dict(made, output=moved))


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
