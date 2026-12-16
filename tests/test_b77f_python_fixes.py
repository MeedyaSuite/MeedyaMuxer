# Build 77 package F: stop wording after the completion dialog (#475 a), refusal wording (#475 e), clip_track_ends (#475 b), Generate Sub-chapters edge cases (#474).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network. The packager, the dialog and ffprobe are stood in for; the chapter tests use plain numbers."""
# sys sets the import path; tempfile makes scratch folders; unittest is the framework; Path builds paths.
import sys
import tempfile
import unittest
from pathlib import Path
# patch replaces functions for one test.
from unittest.mock import patch

# Put src/ and tests/ on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files  # noqa: E402
import chapters  # noqa: E402
import job_control  # noqa: E402
import remux_helper as worker  # noqa: E402
import test_metadata_editor as editor  # noqa: E402

# Nanoseconds per second.
NS = chapters.NS


# Protects #475 (a): a Stop pressed while the completion dialog waits must not say nothing was saved.
class StopAfterPackageTests(editor.MetadataEditorTests):
    # Scenario: the package is written, then the dialog is stopped. Failure means 'Nothing was saved' with a package on disk.
    def test_stop_during_the_completion_dialog_names_the_package(self):
        # Start clean.
        job_control.reset()
        self.addCleanup(job_control.reset)

        # The packager puts the folder in place and returns normally.
        def package(source, output, *args, **kwargs):
            # The folder.
            Path(output).mkdir()
            # What the dialog shows.
            return {'quality': 'Q', 'width': 1, 'height': 1}

        # The dialog is where the stop is carried out.
        def dialog(*args, **kwargs):
            # Stop.
            raise job_control.Cancelled()
        # Run the real save.
        with patch.object(worker.library, 'package', side_effect=package), patch.object(worker, 'confirm_completion', side_effect=dialog):
            # The stop comes out.
            with self.assertRaises(job_control.Cancelled):
                worker.save_metadata_editor(self.source, self.record, self.document, dict(self.edits, tracks={'0': 'New'}), None, ('mkv',))
        # The package is recorded and the message does not deny it.
        self.assertTrue(job_control.saved_path().endswith(' - library package'))
        self.assertNotIn('Nothing was saved', worker.stopped_message())


# Protects #475 (e): the refusal for a file copied track for track reads correctly for every extension, and with none.
class RefusalWordingTests(unittest.TestCase):
    # Scenario: extensions starting with a vowel sound and a consonant, and none. Failure means 'A .avi' or 'A this kind of'.
    def test_wording(self):
        # Each file name.
        for name, start in (('x.avi', '.avi files are'), ('x.ts', '.ts files are'), ('x', 'Files of this kind are')):
            # Name the case.
            with self.subTest(name=name):
                # The reason for a non-Auto choice.
                reason = worker.stereo_choice_reason({'streams': [], 'format': {}}, Path(name), '.mkv', 'left_right')
                # It starts with the plural form and has no article trouble.
                self.assertTrue(reason.startswith(start + ' copied track for track'), reason)
                # Nothing was saved is still said.
                self.assertTrue(reason.endswith('Nothing was saved.'))


# Protects #475 (b): packet lengths worked out when missing, and long subtitle cues counted.
class ClipTrackEndsTests(unittest.TestCase):
    # Run clip_track_ends with ffprobe answers by call, in order.
    def ends(self, answers, streams, duration='10'):
        # The stand-in for run(): next answer each call; the arguments are kept.
        calls = []
        # Replacement.
        def fake(*arguments):
            # Record.
            calls.append(arguments)
            # Next text.
            return answers[len(calls) - 1]
        # The probe result clip_track_ends reads.
        movie = {'streams': streams, 'format': {'duration': duration}}
        # Run with tool and run stood in for.
        with patch.object(worker, 'run', side_effect=fake), patch.object(worker, 'tool', return_value='ffprobe'):
            # The pair.
            return worker.clip_track_ends('x.mkv', movie), calls

    # Scenario: Opus packets without a length. The end is the last start plus the gap, not the last start.
    def test_missing_length_is_worked_out_from_the_next_packet(self):
        # Three packets 20 ms apart, no lengths.
        text = '\n'.join(f'stream_index=0|pts_time={9.0 + n * 0.02}|duration_time=N/A' for n in range(3))
        # Run.
        (sound, other), _ = self.ends([text], [{'index': 0, 'codec_name': 'opus', 'codec_type': 'audio'}])
        # Last start 9040 ms plus 20 ms.
        self.assertAlmostEqual(sound, 9060, places=3)
        # No other track.
        self.assertIsNone(other)

    # Scenario: a stated length wins over the gap.
    def test_stated_length_is_kept(self):
        # One packet with a length.
        text = 'stream_index=1|pts_time=9.000|duration_time=0.032'
        # Run.
        (sound, other), _ = self.ends([text], [{'index': 1, 'codec_name': 'aac', 'codec_type': 'audio'}])
        # Counted as stated.
        self.assertAlmostEqual(other, 9032, places=3)

    # Scenario: a subtitle cue that starts before the last 3 s and runs past the end. Failure means the cue is missed.
    def test_a_long_subtitle_cue_is_counted(self):
        # Audio in the short window; the cue only shows in the wide read.
        short = 'stream_index=0|pts_time=9.900|duration_time=0.020'
        wide = 'stream_index=2|pts_time=4.000|duration_time=6.500'
        # Run: audio, then subtitle.
        (sound, other), calls = self.ends([short, wide], [{'index': 0, 'codec_name': 'aac', 'codec_type': 'audio'},
                                                          {'index': 2, 'codec_name': 'subrip', 'codec_type': 'subtitle'}])
        # The cue ends at 10.5 s.
        self.assertAlmostEqual(other, 10500, places=3)
        # The second read looked at subtitles only.
        self.assertIn('-select_streams', calls[1])

    # Scenario: a subtitle with no length is not stretched to the next cue.
    def test_a_subtitle_without_length_counts_as_zero(self):
        # Two cues, no lengths.
        wide = 'stream_index=2|pts_time=5.000|duration_time=N/A\nstream_index=2|pts_time=9.000|duration_time=N/A'
        # Run.
        (_, other), _ = self.ends(['', wide], [{'index': 2, 'codec_name': 'subrip', 'codec_type': 'subtitle'}])
        # Ends at the last cue's start.
        self.assertAlmostEqual(other, 9000, places=3)


# One chapter with a name, at a start in nanoseconds.
def chapter(start, end):
    # The model's own constructor.
    return chapters.new_chapter(start, [{'name': 'P', 'language': 'und'}], 0, end)


# Protects #474: Generate Sub-chapters edge cases.
class SubChapterEdgeTests(unittest.TestCase):
    # 25 fps pictures for 10 s.
    grid = [round(n * NS / 25) for n in range(250)]

    # Scenario: the parent starts at 1.010 s, between pictures. Failure means the first child starts at 1.000 s, before its parent.
    def test_first_child_never_starts_before_its_parent(self):
        # The parent.
        parent = chapter(1_010_000_000, 5 * NS)
        # Four parts.
        chapters.generate_sub_chapters(parent, parts=4, frame_times_ns=self.grid)
        # First child on the first picture after the parent's start (1.040 s).
        self.assertEqual(parent['children'][0]['start'], 1_040_000_000)
        # Every child is inside the parent.
        for child in parent['children']:
            self.assertGreaterEqual(child['start'], parent['start'])
            self.assertLessEqual(child['end'], parent['end'])

    # Scenario: a step shorter than a picture. Failure means repeated starts instead of a plain refusal.
    def test_a_step_shorter_than_a_picture_is_refused(self):
        # The parent.
        parent = chapter(0, 5 * NS)
        # 10 ms against 40 ms pictures.
        with self.assertRaises(ValueError) as caught:
            chapters.generate_sub_chapters(parent, step=10_000_000, frame_times_ns=self.grid)
        # Plain words with the picture length.
        self.assertIn('shorter than one picture (40 ms)', str(caught.exception))
        # Nothing was added.
        self.assertEqual(parent['children'], [])

    # Scenario: a step of exactly one picture is fine.
    def test_a_one_picture_step_is_allowed(self):
        # The parent.
        parent = chapter(0, NS)
        # 40 ms.
        chapters.generate_sub_chapters(parent, step=40_000_000, frame_times_ns=self.grid)
        # 25 children, all different starts.
        self.assertEqual(len({c['start'] for c in parent['children']}), 25)

    # Scenario: ffprobe fails when a source is given. Failure means Generate fails or says nothing.
    def test_failing_ffprobe_falls_back_to_rounded_times(self):
        # A real file so the source check passes.
        with tempfile.TemporaryDirectory() as folder:
            # Any file.
            clip = Path(folder) / 'c.mp4'
            clip.write_bytes(b'not a video')
            # The job.
            parent = chapter(0, 4 * NS)
            job = {'document': {'editions': [chapters.new_edition([parent])]}, 'action': 'generate', 'edition': 0, 'path': [0],
                   'parts': 4, 'source': str(clip), 'tools': {'ffmpeg': 'ffmpeg', 'ffprobe': 'ffprobe'}}
            # ffprobe fails.
            with patch.object(chapter_files, 'probe_summary', side_effect=ValueError('ffprobe failed')):
                # Run.
                result = chapter_files.modify_job(job)
        # Four rounded children were still made.
        children = result['document']['editions'][0]['chapters'][0]['children']
        self.assertEqual([c['start'] for c in children], [0, NS, 2 * NS, 3 * NS])
        # The answer says so.
        self.assertIn('rounded', result['notice'])


if __name__ == '__main__':
    unittest.main()
