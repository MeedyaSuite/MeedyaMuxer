# D-512 and D-513: a join trusts the video's own picture shape over a contradicting MKV wrapper, and MPEG-2 setup data the video repeats is not compared.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects trust_video_own_shapes, append_join_clips' display shape, mpeg2_core_setup and join_refusal_words in the worker.
# A failure means a clip marked 4:3 in its wrapper but 16:9 inside its video is refused or joined in the wrong shape, or that
# harmless header differences (matrices, buffer size, bit rate) block a join, or that the refusal text repeats itself.

"""Real MPEG-2 MKV clips whose wrapper and video disagree, plus pure tests of the comparison and the refusal words."""
# Path gives object-style file paths.
from pathlib import Path
# shutil.which finds mkvmerge on PATH.
import shutil
# sys is used to extend the import path.
import sys
# tempfile gives a throw-away folder for the clips.
import tempfile
# unittest is the standard test framework.
import unittest
# json reads mkvmerge's description of the joined file.
import json
# subprocess runs mkvmerge for the wrapper edit.
import subprocess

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


# Build a minimal MPEG-2 sequence header plus extension for the pure tests. Inputs: width, bit rate, matrix byte, vbv, aspect code,
# profile and level byte. Output: bytes.
def header(width=720, bit_rate=15000, matrix=0x10, vbv=112, aspect=2, profile=0x48):
    # Pack the fields of the sequence header (ISO/IEC 13818-2 6.2.2.1) into 8 bytes.
    packed = (width << 52 | 576 << 40 | aspect << 36 | 3 << 32 | bit_rate << 14 | 1 << 13 | vbv << 3 | 1).to_bytes(8, 'big')
    # Header, matrix bytes, then the extension: id 1 with the profile, progressive 1, chroma 4:2:0 (1) and frame rate extension 0/0.
    return (b'\x00\x00\x01\xb3' + packed + bytes([matrix]) * 4
            + b'\x00\x00\x01\xb5' + bytes([0x10 | profile >> 4, (profile & 15) << 4 | 0x08 | 0x02, 0, 1, 0, 0]))


# Pure tests of the MPEG-2 setup comparison (D-513).
class CoreSetupTests(unittest.TestCase):
    # Scenario: matrices, buffer size, bit rate and the aspect code differ; the core is the same.
    def test_repeated_values_do_not_count(self):
        # Compare the two cores.
        self.assertEqual(worker.mpeg2_core_setup(header()),
                         worker.mpeg2_core_setup(header(bit_rate=9000, matrix=0x33, vbv=50, aspect=3)))

    # Scenario: a different coded size or profile still counts.
    def test_size_and_profile_still_count(self):
        # Different width.
        self.assertNotEqual(worker.mpeg2_core_setup(header()), worker.mpeg2_core_setup(header(width=704)))
        # Different profile and level.
        self.assertNotEqual(worker.mpeg2_core_setup(header()), worker.mpeg2_core_setup(header(profile=0x58)))

    # Scenario: bytes that are no header give None.
    def test_junk_gives_none(self):
        # None, so the caller falls back.
        self.assertIsNone(worker.mpeg2_core_setup(b'junk'))


# Pure tests of the grouped refusal words (D-512).
class RefusalWordsTests(unittest.TestCase):
    # Scenario: a picture reason and two sound tracks with the same reason: each group once, picture first, no 'Not offered' prefix.
    def test_groups_each_reason_once(self):
        # A result shaped like check_join_clips' own.
        result = {'options': [], 'why': ['b.mkv video differs: width (720 → 704). Joining does not re-encode video.'],
                  'tracks': [{'label': 'Audio track 2', 'options': [], 'notOffered': ['Not offered: b.mkv: DTS cannot keep this track\'s dialogue level (-27 dB).']},
                             {'label': 'Audio track 5', 'options': [], 'notOffered': ['Not offered: b.mkv: 5.1 audio cannot be placed in mono.']}]}
        # The words.
        words = worker.join_refusal_words(result, '.mkv')
        # The summary starts plainly and ends by pointing at the Run Log.
        self.assertTrue(words['summary'].startswith("These clips can't be joined into one MKV:\n• Picture and subtitles: "))
        self.assertTrue(words['summary'].endswith('Details are in the Run Log.'))
        # The log has the picture group before the two sound groups, each reason once.
        self.assertEqual([line for line in words['report'] if not line.startswith('  ')],
                         ["These clips can't be joined:", 'Picture and subtitles:', 'Audio track 2:', 'Audio track 5:'])
        # No 'Not offered:' prefix and no video line under a sound heading.
        self.assertFalse(any('Not offered' in line for line in words['report']))

    # Scenario (#679 a): a non-sound line the old wording match would miss stays under the picture heading, and a frame-rate difference is not labelled "Picture shape".
    def test_picture_lines_come_from_the_record_not_the_wording(self):
        # A subtitle line the old match did not know, recorded as a picture line, and one sound track with no answer.
        result = {'options': [], 'why': ['a.mkv has no single subtitle track matching b.mkv\'s.', 'Sound reason.'],
                  'pictureWhy': ['a.mkv has no single subtitle track matching b.mkv\'s.'], 'tracks': []}
        words = worker.join_refusal_words(result, '.mkv')
        # It is under the picture heading and not repeated under Sound.
        self.assertEqual(words['report'], ["These clips can't be joined:", 'Picture and subtitles:', "  • a.mkv has no single subtitle track matching b.mkv's.",
                                           'Sound:', '  • Sound reason.'])
        self.assertNotIn('Picture shape', words['summary'])

    # Scenario (#679 b): shapes are said plainly.
    def test_plain_display_shape(self):
        self.assertEqual(worker.plain_display_shape('853:480'), '16:9')
        self.assertEqual(worker.plain_display_shape('4:3'), '4:3')
        self.assertEqual(worker.plain_display_shape('2:1'), '2.00:1')
        self.assertEqual(worker.plain_display_shape('N/A'), 'N/A')

    # Scenario: an answer exists for every track: nothing is refused.
    def test_no_words_when_answers_exist(self):
        # One option for the whole join.
        self.assertIsNone(worker.join_refusal_words({'options': [{}], 'why': [], 'tracks': []}))


# Tests of the block of choices at the start of the run log (D-514).
class ChoicesBlockTests(unittest.TestCase):
    # Scenario: an MP4 join with per-track answers, downmix, a drift limit and the setting: each choice appears once, in plain words.
    def test_lists_the_choices(self):
        # A job as the app sends it.
        job = {'destination': '/out/Film.mp4', 'speakers': 'mix', 'convertAudioTracks': {'2': 2, '5': worker.LOSSLESS_FLAC},
               'mp4SoundDriftLimitMs': 20, 'mp4OverLimit': 'ask', 'audioPreselect': 'majority', 'quickCheck': True}
        # Three clips, one of them noted as overruled by its own video.
        sources = [Path('/in/a.mkv'), Path('/in/b.mkv'), Path('/in/c.mkv')]
        # The movies carry a shape note on clip 1.
        movies = [{'streams': [], 'shape_notes': ['a.mkv is marked 4:3 in its file wrapper, but its video says 16:9; treating it as 16:9.']}, {'streams': []}, {'streams': []}]
        # The lines.
        text = '\n'.join(worker.join_choices_lines(job, sources, movies))
        # Each choice is there.
        for wanted in ('Choices for this join:', 'Output: MP4, Film.mp4', '1. a.mkv; 2. b.mkv; 3. c.mkv', 'upmix or downmix',
                       'track 2: the format of c.mkv; track 5: lossless FLAC', 'Sound drift: limit 20 ms, above it: ask',
                       'the format of the longest clip', 'treating it as 16:9', 'quick check on'):
            # Present.
            self.assertIn(wanted, text)

    # Scenario: a layout that cannot be read does not raise.
    def test_unreadable_layout_is_said_not_raised(self):
        # A nonsense layout.
        lines = worker.join_choices_lines({'destination': 'x.mkv', 'layout': 'nonsense'}, [Path('a.mkv')], [{'streams': []}])
        # Said plainly.
        self.assertIn('  Track pairing: could not be read for this log.', lines)


# Real clips: 4:3 in the wrapper, 16:9 inside the video.
@unittest.skipUnless(READY, 'FFmpeg with the MPEG-2 encoder and MKVToolNix are needed')
class WrapperContradictsVideo(unittest.TestCase):
    # Runs once: a 16:9 MPEG-2 clip, the same clip with a 4:3 wrapper, and a 16:9 clip of its own.
    @classmethod
    def setUpClass(cls):
        # Temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Cleanup even if the set-up fails.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Two seconds of 720x576 test pattern whose video states a pixel shape of 64/45 (16:9).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x576:rate=25', '-t', '2',
                  '-vf', 'format=yuv420p,setsar=64/45', '-c:v', 'mpeg2video', cls.folder / 'wide.mkv')
        # A second clip written by MKVToolNix too, so both carry the same kind of codec setup data in their wrapper.
        subprocess.run([MKVMERGE, '-o', str(cls.folder / 'other.mkv'), '--aspect-ratio', '0:16/9', str(cls.folder / 'wide.mkv')],
                       check=True, capture_output=True)
        # The wrapper of a copy is changed to 4:3 (mkvmerge --aspect-ratio edits only the display size).
        subprocess.run([MKVMERGE, '-o', str(cls.folder / 'marked43.mkv'), '--aspect-ratio', '0:4/3', str(cls.folder / 'wide.mkv')],
                       check=True, capture_output=True)

    # Scenario: the wrapper really says 4:3 and the video 16:9, the app trusts the video, notes it, and the clips then agree.
    def test_video_shape_is_trusted_and_said(self):
        # The three clips.
        sources = [self.folder / 'marked43.mkv', self.folder / 'other.mkv']
        # Probe them.
        movies = [worker.join_probe(source) for source in sources]
        # The wrapper's own word first.
        self.assertEqual(movies[0]['streams'][0]['display_aspect_ratio'], '4:3')
        # Trust the video.
        notes = worker.trust_video_own_shapes(sources, movies)
        # One plain note, naming the clip and both shapes.
        self.assertEqual(notes, ['marked43.mkv is marked 4:3 in its file wrapper, but its video says 16:9; treating it as 16:9.'])
        # The clip now carries the video's shape, and the other clip is untouched.
        self.assertEqual(movies[0]['streams'][0]['display_aspect_ratio'], '16:9')
        # The two clips' pictures now compare equal in everything the join compares.
        self.assertEqual(worker.join_track_signature(movies[0]['streams'][0]), worker.join_track_signature(movies[1]['streams'][0]))
        # And the check has nothing to refuse for the video.
        result = worker.check_join_clips(sources, movies, [worker.Fraction(2)] * 2)
        # Ready.
        self.assertTrue(result['ready'])

    # Scenario: the joined MKV, written with the first clip's wrapper contradicting its video, declares the video's shape.
    def test_joined_file_declares_the_video_shape(self):
        # First clip is the contradicting one.
        sources = [self.folder / 'marked43.mkv', self.folder / 'other.mkv']
        # Probe and trust.
        movies = [worker.join_probe(source) for source in sources]
        # Apply the rule.
        worker.trust_video_own_shapes(sources, movies)
        # What run_join_job does next.
        worker.JOIN_OWN_SHAPE['display'] = movies[0]['streams'][0]['own_shape']['video']
        # Always put the switch back.
        self.addCleanup(worker.JOIN_OWN_SHAPE.update, {'display': None})
        # Join with mkvmerge.
        output = self.folder / 'joined.mkv'
        # Append.
        worker.append_join_clips(sources, output, MKVMERGE, movies)
        # What mkvmerge says about the result.
        info = json.loads(subprocess.run([MKVMERGE, '-J', str(output)], check=True, capture_output=True, text=True).stdout)
        # The video track's display size is 16:9 (1024x576 from 720x576).
        self.assertEqual(info['tracks'][0]['properties']['display_dimensions'], '1024x576')

    # Scenario: a clip whose video states no shape is left as its wrapper says.
    def test_unstated_shape_is_left_alone(self):
        # A source whose video says nothing (square pixels written as unstated is not possible, so fake the reading).
        source = self.folder / 'marked43.mkv'
        # Probe.
        movie = worker.join_probe(source)
        # Pretend the video states nothing.
        original = worker.video_own_pixel_shape
        # Restore afterwards.
        self.addCleanup(setattr, worker, 'video_own_pixel_shape', original)
        # The fake.
        worker.video_own_pixel_shape = lambda *_: (True, None)
        # Nothing changes.
        self.assertEqual(worker.trust_video_own_shapes([source], [movie]), [])
        # Still the wrapper's word.
        self.assertEqual(movie['streams'][0]['display_aspect_ratio'], '4:3')


# H.264 whose wrapper was deliberately fixed (D-516): the video says 4:3, the wrapper says 16:9.
@unittest.skipUnless(READY and media.has_encoder('libx264'), 'FFmpeg with libx264 and MKVToolNix are needed')
class WrapperFixedOverH264(unittest.TestCase):
    # Scenario: only MPEG-2 trusts the video over the wrapper; an H.264 clip fixed with mkvmerge keeps the wrapper's word, so a
    # join with a real 4:3 clip is refused as before D-512.
    def test_h264_wrapper_difference_still_refused(self):
        # Temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Cleanup.
        self.addCleanup(folder.cleanup)
        # Its path.
        base = Path(folder.name)
        # A 720x480 H.264 clip whose video says 4:3 (pixel shape 8/9).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=720x480:rate=25', '-t', '2',
                  '-vf', 'format=yuv420p,setsar=8/9', '-c:v', 'libx264', base / 'real43.mkv')
        # The same clip with its wrapper set to 16:9.
        subprocess.run([MKVMERGE, '-o', str(base / 'fixed169.mkv'), '--aspect-ratio', '0:16/9', str(base / 'real43.mkv')],
                       check=True, capture_output=True)
        # The two clips.
        sources = [base / 'fixed169.mkv', base / 'real43.mkv']
        # Probe them.
        movies = [worker.join_probe(source) for source in sources]
        # The rule leaves both alone.
        self.assertEqual(worker.trust_video_own_shapes(sources, movies), [])
        # The wrapper's word stands (mkvmerge stores 16:9 as 853x480 pixels).
        self.assertEqual(movies[0]['streams'][0]['display_aspect_ratio'], '853:480')
        # The join is refused for the picture shape.
        result = worker.check_join_clips(sources, movies, [worker.Fraction(2)] * 2)
        # Not ready.
        self.assertFalse(result['ready'])


if __name__ == '__main__':
    unittest.main()
