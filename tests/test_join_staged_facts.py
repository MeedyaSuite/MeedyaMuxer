# J1 (b110): the picture shape a clip was corrected to survives every temporary copy the join makes of it.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects probe_staged_clip and its use in trim_join_clip, arrange_join_clip, convert_join_audio and stage_for_append.
# A failure means a clip marked 4:3 in its wrapper but 16:9 inside its video is refused after pairing or trimming, although
# Check Clips said it was ready, or that a real change of shape is no longer refused.

"""Synthetic MPEG-2 MKV clips with a wrong wrapper flag on clip 1, taken through the copies a join makes."""
# Path gives object-style file paths.
from pathlib import Path
# shutil.which finds mkvmerge on PATH.
import shutil
# sys extends the import path.
import sys
# tempfile gives a throw-away folder.
import tempfile
# unittest is the standard test framework.
import unittest
# subprocess runs mkvmerge for the wrapper edit.
import subprocess
# patch replaces the probe in the pure tests.
from unittest.mock import patch

# Put src/ first so the repository's worker imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path so media_fixtures imports by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helpers for running FFmpeg.
import media_fixtures as media
# The worker module under test.
import remux_helper as worker

# The MKVToolNix program, or None.
MKVMERGE = shutil.which('mkvmerge') or worker.mkv_tool_path('mkvmerge')
# True when the clips can be made.
READY = bool(media.FFMPEG and media.has_encoder('mpeg2video') and MKVMERGE)


# Pure tests of probe_staged_clip with a made-up probe.
class ProbeStagedClipTests(unittest.TestCase):
    # A clip description whose video was corrected from 4:3 to 16:9.
    @staticmethod
    def corrected():
        # One corrected video track.
        return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'sample_aspect_ratio': '64:45',
                             'display_aspect_ratio': '16:9', 'own_shape': {'wrapper': '4:3', 'video': '16:9'}}]}

    # A copy's description with the given display shape.
    @staticmethod
    def copy(display):
        # One video track as the copy states it.
        return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'sample_aspect_ratio': '16:15',
                             'display_aspect_ratio': display}]}

    # Scenario: the copy states the old wrapper shape again; the corrected shape is put back.
    def test_old_wrapper_shape_is_corrected_again(self):
        # The copy says 4:3.
        with patch.object(worker, 'join_probe', return_value=self.copy('4:3')):
            result = worker.probe_staged_clip(Path('x.mkv'), self.corrected())
        # Both numbers and the mark are back.
        track = result['streams'][0]
        self.assertEqual((track['sample_aspect_ratio'], track['display_aspect_ratio']), ('64:45', '16:9'))
        self.assertEqual(track['own_shape'], {'wrapper': '4:3', 'video': '16:9'})

    # Scenario: the copy states a shape that is neither; that is a real change and stays visible.
    def test_any_other_shape_stays_as_read(self):
        # The copy says 2:1.
        with patch.object(worker, 'join_probe', return_value=self.copy('2:1')):
            result = worker.probe_staged_clip(Path('x.mkv'), self.corrected())
        # Untouched.
        self.assertEqual(result['streams'][0]['display_aspect_ratio'], '2:1')
        self.assertEqual(result['streams'][0]['sample_aspect_ratio'], '16:15')

    # Scenario: a clip that was never corrected is read exactly as join_probe reads it (D-516).
    def test_uncorrected_clip_is_untouched(self):
        # A clip description without a correction.
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'display_aspect_ratio': '16:9'}]}
        # The copy says 4:3.
        with patch.object(worker, 'join_probe', return_value=self.copy('4:3')):
            result = worker.probe_staged_clip(Path('x.mkv'), movie)
        # Left as read.
        self.assertEqual(result['streams'][0]['display_aspect_ratio'], '4:3')


# Real clips: clip 1 marked 4:3 in its wrapper, 16:9 inside the video; clip 2 plain 16:9.
@unittest.skipUnless(READY and media.has_encoder('ac3'), 'FFmpeg with MPEG-2 and AC-3 and MKVToolNix are needed')
class CorrectedShapeSurvivesCopies(unittest.TestCase):
    # Runs once: the two clips, probed and corrected as run_join_job does.
    @classmethod
    def setUpClass(cls):
        # Temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Cleanup even if the set-up fails.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Three seconds of 16:9 MPEG-2 (pixel shape 64/45) with a Dolby Digital track, for the wrong-wrapper clip.
        for name in ('wide', 'other'):
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x576:rate=25',
                      '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000', '-t', '3', '-vf', 'format=yuv420p,setsar=64/45',
                      '-c:v', 'mpeg2video', '-g', '5', '-c:a', 'ac3', '-shortest', cls.folder / f'{name}.mkv')
        # Clip 1: the wrapper says 4:3.
        subprocess.run([MKVMERGE, '-o', str(cls.folder / 'marked43.mkv'), '--aspect-ratio', '0:4/3', str(cls.folder / 'wide.mkv')],
                       check=True, capture_output=True)
        # Clip 2: written by MKVToolNix too, wrapper 16:9.
        subprocess.run([MKVMERGE, '-o', str(cls.folder / 'plain.mkv'), '--aspect-ratio', '0:16/9', str(cls.folder / 'other.mkv')],
                       check=True, capture_output=True)

    # Probe both clips and apply the correction, as read_join_inputs does.
    def read(self):
        # The sources, probed.
        sources = [self.folder / 'marked43.mkv', self.folder / 'plain.mkv']
        movies = [worker.join_probe(source) for source in sources]
        # The correction.
        worker.trust_video_own_shapes(sources, movies)
        # Both back.
        return sources, movies

    # Scenario: the rows pair each clip's sound track; after arranging, clip 1 still says 16:9 and the clips compare equal.
    def test_paired_clip_keeps_its_shape(self):
        # Read.
        sources, movies = self.read()
        # One audio row for each clip's only sound track.
        rows = [{'type': 'audio', 'template': (0, 1), 'cells': [1, 1]}]
        # Arrange both clips.
        arranged = [worker.arrange_join_clip(number, sources, sources, movies, rows, self.folder / f'arranged{number}')
                    for number in (0, 1)]
        # Clip 1 is still 16:9 after its copy.
        self.assertEqual(arranged[0][1]['streams'][0]['display_aspect_ratio'], '16:9')
        # And the two clips' pictures compare equal in everything the join compares.
        self.assertEqual(worker.join_track_signature(arranged[0][1]['streams'][0]),
                         worker.join_track_signature(arranged[1][1]['streams'][0]))

    # Scenario: the marked clip, trimmed from 1 s, is not refused for "different track parameters".
    def test_trimmed_clip_keeps_its_shape(self):
        # Read.
        sources, movies = self.read()
        # Cut from 1 s to the end.
        staged, movie = worker.trim_join_clip(sources[0], movies[0], worker.Fraction(1), None, self.folder / 'cut')
        # Still 16:9.
        self.assertEqual(movie['streams'][0]['display_aspect_ratio'], '16:9')

    # Scenario: staging for the append keeps the shape and the mark.
    def test_staging_keeps_its_shape(self):
        # Read.
        sources, movies = self.read()
        # Stage the clips.
        parts, described = worker.stage_for_append(sources, list(sources), movies, self.folder / 'staged')
        # Clip 1 is still 16:9 and still marked.
        track = described[0]['streams'][0]
        self.assertEqual(track['display_aspect_ratio'], '16:9')
        self.assertTrue(track.get('own_shape'))


# Real clips whose sound carries a dialogue level, taken through the pairing copies (J2).
@unittest.skipUnless(READY and media.has_encoder('ac3'), 'FFmpeg with MPEG-2 and AC-3 and MKVToolNix are needed')
class LabelsReadFromTheRightFile(unittest.TestCase):
    # Runs once: clip B (one mono Dolby Digital Plus track) and clip C (a 5.1 and a mono Dolby Digital track), all at level -27.
    @classmethod
    def setUpClass(cls):
        # Temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Cleanup even if the set-up fails.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # The picture shared by both clips.
        picture = ('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=25')
        # B: mono Dolby Digital Plus sound.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *picture, '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                  '-t', '2', '-c:v', 'mpeg2video', '-c:a', 'eac3', '-ac', '1', '-dialnorm', '-27', cls.folder / 'b.mkv')
        # C: a 5.1 and a mono track at 48 kHz.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *picture, '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                  '-t', '3', '-map', '0:v', '-map', '1:a', '-map', '1:a', '-c:v', 'mpeg2video', '-c:a:0', 'ac3', '-ac:a:0', '6',
                  '-dialnorm:a:0', '-27', '-c:a:1', 'ac3', '-ac:a:1', '1', '-dialnorm:a:1', '-27', cls.folder / 'c.mkv')

    # Scenario: clip B's only sound track becomes the second sound track of its working copy (a silent track comes first), so
    # the original has no track of that number. The labels must still be read from the copy, so clip B's -27 is seen and the
    # conversion to clip C's mono format is not refused for "no dialogue level".
    def test_renumbered_track_keeps_its_dialogue_level(self):
        # The originals.
        sources = [self.folder / 'b.mkv', self.folder / 'c.mkv']
        movies = [worker.join_probe(source) for source in sources]
        # Row 1: C's 5.1 track (B has none, so it is made as silence); row 2: C's mono track with B's only track.
        rows = [{'type': 'audio', 'template': (1, 1), 'cells': [None, 1]}, {'type': 'audio', 'template': (1, 2), 'cells': [1, 2]}]
        # Arrange both clips, silencing the progress lines.
        with patch.object(worker, 'progress'):
            arranged = [worker.arrange_join_clip(number, sources, sources, movies, rows, self.folder / f'arranged{number}')
                        for number in (0, 1)]
        # The working copies and their descriptions.
        staged, described = [list(part) for part in zip(*arranged)]
        # B's real sound track now has a number the original does not have.
        mono = next(track for track in described[0]['streams'] if track['codec_type'] == 'audio' and track['channels'] == 1)
        self.assertGreaterEqual(mono['index'], 2)
        # The slots that differ and the answer "match clip C" for each.
        answers = {slot['key']: 1 for slot in worker.join_differing_tracks(described)}
        # Plan as the job does.
        plans, blocked = worker.plan_join_tracks(sources, described, staged, answers, 'keep', '.mkv')
        # No refusal about the dialogue level.
        self.assertFalse([line for line in blocked if 'dialogue level' in line], blocked)
        # And the label B's copy carries is read from the copy.
        self.assertEqual(worker.join_track_settings(staged[0], mono).get('dialnorm'), -27)
        # Reading it from the original with the renumbered number finds nothing, which is the fault that was fixed.
        self.assertFalse(worker.join_track_settings(sources[0], mono))


if __name__ == '__main__':
    unittest.main()
