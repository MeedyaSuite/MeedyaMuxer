# Optional trim in the Remux workflow (plan docs/plans/remux-trim.md, D-154 to D-157).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated clips only; real FFmpeg and MKVToolNix; nothing is played and no owner file is read.

Package T1: a one-clip join, made as a step of a larger job, says where the section really began and ended.
Package T2: a remux job with a trim cuts first and remuxes the cut section, as one job, into a new file only.
"""
import hashlib
import json
import re
import io
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
import remux_trim

READY = bool(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'))


def quietly(function, *arguments, **keywords):
    """Run a worker function with its log and its progress lines out of the way."""
    with patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'remux-trim-test-log', None)), \
            patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            return function(*arguments, **keywords), printed
        except SystemExit:
            raise AssertionError(printed.getvalue()[-3000:])


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class CutFactsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def one_clip(self, extension, name='cut'):
        clip = media.make_clip(self.folder / f'{name}-clip.{extension}', media.H264, 0)
        out = self.folder / f'{name}.{extension}'
        facts, printed = quietly(worker.run_join_job, {'sources': [str(clip)], 'destination': str(out),
                                                       'trims': [{'start': '1.2', 'end': '3'}]}, nested=True, staged=True)
        return out, facts, printed

    def test_a_one_clip_cut_says_where_it_began_and_ended_in_each_container(self):
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension):
                out, facts, printed = self.one_clip(extension)
                self.assertTrue(out.is_file())
                # 1.2 s is between keyframes (one a second), so the section begins at the keyframe before it.
                self.assertEqual(facts['sections'], [{'seen': Fraction(1), 'until': Fraction(3)}])
                self.assertEqual(facts['methods'], ['keyframe'])
                # A step of a larger job never reports the whole job as finished.
                self.assertNotIn('MEEDYA_PROGRESS=1.000', printed.getvalue())

    def test_a_staged_cut_is_not_made_fast_start(self):
        with patch.object(worker, 'optimise_layout') as optimise:
            self.one_clip('mp4', 'plain')
        # The export inside the join lays out its own intermediate file; the finished cut is not laid out again.
        self.assertNotIn('plain.mp4', [call.args[0].name for call in optimise.call_args_list])


def remux_job(source, destination, **more):
    job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': {},
           'titles': False}
    job.update(more)
    return job


def run_job(job):
    """Run a remux job in this process. Returns (printed text, whether it ended in failure)."""
    printed, failures = io.StringIO(), []
    with patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'remux-trim-test-log', None)), \
            patch.object(worker, 'close_run_log'), patch('sys.stdout', printed), \
            patch.object(worker, 'report_failure', lambda stage, error: failures.append(f'{stage}: {error}')):
        try:
            worker.run_native_job(job, batch=True)
            return printed.getvalue(), False
        except SystemExit:
            return printed.getvalue() + '\n'.join(failures), True


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def duration(path):
    return float(media.run(media.shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'format=duration', '-of',
                           'csv=p=0', path).decode())


def leftovers(folder):
    return sorted(entry.name for entry in Path(folder).iterdir() if entry.name.startswith('.meedya'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class TrimmedRemuxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {extension: media.make_clip(cls.folder / f'source.{extension}', media.H264, 0)
                     for extension in ('mkv', 'mp4', 'mov')}
        cls.counter = 0

    def place(self):
        type(self).counter += 1
        folder = self.folder / f'job-{self.counter}'
        folder.mkdir()
        return folder

    def test_a_trim_cuts_first_and_remuxes_the_section_into_a_new_file_in_each_container(self):
        for extension, clip in self.clips.items():
            with self.subTest(extension):
                folder, before = self.place(), sha(clip)
                destination = folder / f'source_trimmed.{extension}'
                printed, failed = run_job(remux_job(clip, destination, trim={'start': '1.2', 'end': '3'}))
                self.assertFalse(failed, printed[-2500:])
                self.assertTrue(destination.is_file())
                self.assertAlmostEqual(duration(destination), 2.0, delta=0.1)
                self.assertEqual(sha(clip), before)
                self.assertEqual(leftovers(folder), [])
                fractions = [float(value) for value in re.findall(r'MEEDYA_PROGRESS=([0-9.]+)', printed)]
                self.assertEqual(fractions, sorted(fractions), 'the percentage went back')
                self.assertEqual(fractions[-1], 1.0)

    def test_a_blank_start_and_end_is_no_trim_and_takes_today_path(self):
        for trim in (None, {'start': '', 'end': ''}, {}):
            with self.subTest(trim=trim):
                folder = self.place()
                destination = folder / 'whole.mkv'
                job = remux_job(self.clips['mkv'], destination)
                if trim is not None:
                    job['trim'] = trim
                with patch.object(worker, 'cut_for_trim', side_effect=AssertionError('cut')) as cut:
                    printed, failed = run_job(job)
                self.assertFalse(failed, printed[-2500:])
                cut.assert_not_called()
                self.assertAlmostEqual(duration(destination), 4.0, delta=0.1)
                self.assertNotIn('Trim:', printed)

    def test_the_job_is_refused_before_anything_is_written(self):
        clip = self.clips['mp4']
        cases = {
            'replace the original': (remux_job(clip, clip, trim={'start': '1', 'end': '2'}, overwrite=True),
                                     'always a new file'),
            'move the original to the Trash': (remux_job(clip, self.place() / 'a.mp4', trim={'start': '1', 'end': '2'},
                                                         trash_source_after_export=True), 'always a new file'),
            'a sound-only output': (remux_job(clip, self.place() / 'a.m4a', trim={'start': '1', 'end': '2'}),
                                    'can be made only into MKV, MP4 or MOV'),
            'WebM': (remux_job(clip, self.place() / 'a.webm', trim={'start': '1', 'end': '2'}),
                     'can be made only into MKV, MP4 or MOV'),
            'a library package': (remux_job(clip, self.place() / 'a.mp4', trim={'start': '1', 'end': '2'}, package=True),
                                  'library package'),
        }
        for name, (job, reason) in cases.items():
            with self.subTest(name):
                destination = Path(job['destination'])
                before = sha(clip)
                printed, failed = run_job(job)
                self.assertTrue(failed)
                self.assertIn(reason, printed)
                self.assertIn('Nothing was changed', printed)
                self.assertEqual(sha(clip), before)
                if destination != clip:
                    self.assertFalse(destination.exists())
                    self.assertEqual(leftovers(destination.parent), [])

    def test_sound_that_cannot_be_cut_safely_is_refused_with_the_reason(self):
        movie = {'streams': [{'codec_type': 'audio', 'index': 1, 'codec_name': 'iamf'},
                             {'codec_type': 'audio', 'index': 2, 'codec_name': 'apac'},
                             {'codec_type': 'audio', 'index': 3, 'codec_name': 'speex'},
                             {'codec_type': 'audio', 'index': 4, 'codec_name': 'pcm_s24le'},
                             {'codec_type': 'audio', 'index': 5, 'codec_name': 'eac3'}]}
        lines = remux_trim.audio_refusals(movie)
        self.assertEqual(len(lines), 3)
        self.assertIn('IAMF', lines[0])
        self.assertIn('Apple spatial audio', lines[1])
        self.assertIn('speex', lines[2])

    def test_a_failure_or_a_stop_in_either_stage_leaves_no_file_and_the_original_untouched(self):
        clip = self.clips['mkv']
        for name, target, error in (('cut', 'run_join_job', SystemExit(1)), ('remux', 'remux', RuntimeError('stopped'))):
            with self.subTest(name):
                folder, before = self.place(), sha(clip)
                destination = folder / 'a.mkv'
                with patch.object(worker, target, side_effect=error):
                    printed, failed = run_job(remux_job(clip, destination, trim={'start': '1', 'end': '3'}))
                self.assertTrue(failed)
                self.assertFalse(destination.exists())
                self.assertEqual(leftovers(folder), [])
                self.assertEqual(sha(clip), before)

    def test_the_trimmed_file_keeps_the_recording_date(self):
        clip = self.folder / 'dated.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', self.clips['mp4'], '-c', 'copy', '-metadata',
                  'creation_time=2024-05-06T07:08:09Z', clip)
        folder = self.place()
        destination = folder / 'dated_trimmed.mp4'
        printed, failed = run_job(remux_job(clip, destination, trim={'start': '1', 'end': '3'}))
        self.assertFalse(failed, printed[-2500:])
        found = json.loads(media.run(media.shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'format_tags',
                                     '-of', 'json', destination))['format']['tags']
        self.assertTrue(found['creation_time'].startswith('2024-05-06T07:08:09'), found)


class RetimeChapterTests(unittest.TestCase):
    def document(self):
        def chapter(start, end, name, children=()):
            return {'start': start * 10 ** 9, 'end': end * 10 ** 9, 'names': [{'text': name}], 'children': list(children)}

        return {'editions': [{'chapters': [chapter(0, 10, 'One'), chapter(10, 20, 'Two', [chapter(12, 15, 'Two-a')]),
                                           chapter(20, 30, 'Three'), chapter(30, 40, 'Four')]}]}

    def names(self, document):
        return [(c['start'] // 10 ** 9, c['names'][0]['text']) for c in document['editions'][0]['chapters']]

    def test_chapters_move_to_the_section_and_the_one_in_force_begins_at_zero(self):
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(14), Fraction(32))
        self.assertEqual(self.names(moved), [(0, 'Two'), (6, 'Three'), (16, 'Four')])
        self.assertEqual(moved['editions'][0]['chapters'][0]['end'], 6 * 10 ** 9)
        self.assertEqual(moved['editions'][0]['chapters'][2]['end'], 18 * 10 ** 9)
        # Two-a (12 to 15) is still on screen at 14, so it begins at zero inside its parent and ends a second later.
        child = moved['editions'][0]['chapters'][0]['children'][0]
        self.assertEqual((child['start'], child['end']), (0, 1 * 10 ** 9))

    def test_a_chapter_exactly_at_the_start_is_the_first_and_chapters_after_the_end_go(self):
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(20), Fraction(25))
        self.assertEqual(self.names(moved), [(0, 'Three')])
        self.assertEqual(moved['editions'][0]['chapters'][0]['end'], 5 * 10 ** 9)

    def test_children_follow_their_parent_and_an_open_end_keeps_the_rest(self):
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(11), None)
        self.assertEqual(self.names(moved), [(0, 'Two'), (9, 'Three'), (19, 'Four')])
        child = moved['editions'][0]['chapters'][0]['children'][0]
        self.assertEqual((child['start'], child['end']), (1 * 10 ** 9, 4 * 10 ** 9))


if __name__ == '__main__':
    unittest.main()
