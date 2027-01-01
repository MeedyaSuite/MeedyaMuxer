# A join reads its files fewer times (#519) and still checks every packet of the joined file.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: these tests cover the work of #519, which removes repeated reads of large files from a join without
# loosening any check, and the optional quick check of D-330. They run the real worker on small generated clips. The
# clips are made by FFmpeg test sources, never a recording of the owner's.
"""Fewer passes over the data in a join, with the same checks. Generated clips only."""
# hashlib is not needed here; io and contextlib capture what a join prints.
import contextlib
from fractions import Fraction
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker

FFMPEG = media.FFMPEG
HEVC_READY = bool(FFMPEG) and media.has_encoder('libx265')


def make_hevc(path, number=0, seconds=4, sound=True, extra=''):
    """A small HEVC clip with a keyframe each second whose setup data is only in the file header."""
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s=320x180:r=25:d={seconds},hue=h={number * 67 % 360}']
    if sound:
        command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={number + 3}:d={seconds}']
    command += ['-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-x265-params',
                'keyint=25:min-keyint=25:scenecut=0:log-level=error' + extra]
    if sound:
        command += ['-c:a', 'ac3', '-b:a', '96k']
    media.run(*command, path)
    return path


def single_view(path, filters, muxer, keyframes=True):
    """The reference: one view read on its own, as it was before the views were joined into one read."""
    chain = ','.join(part for part in ('noise=drop=not(key)' if keyframes else '', filters) if part)
    return media.run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:0', '-c', 'copy',
                     *(('-bsf:v', chain) if chain else ()), *muxer, '-')


@unittest.skipUnless(HEVC_READY, 'needs FFmpeg with x265')
class ViewTests(unittest.TestCase):
    """Item 1: several views of a file from one read are the same as one read each."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        cls.clip = make_hevc(cls.folder / 'a.mkv', sound=False)
        cls.complete = worker.add_inband_setup(cls.clip, cls.folder / 'inband', 0)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def test_each_view_equals_its_own_read(self):
        asked = [(True, '', worker.FRAMEHASH), (True, 'filter_units=pass_types=33', worker.FRAMEHASH),
                 (True, 'filter_units=remove_types=32|33|34', worker.FRAMEHASH),
                 (True, 'filter_units=pass_types=39', worker.RAW_VIDEO),
                 (False, 'filter_units=pass_types=39', worker.FRAMEHASH)]
        for path in (self.clip, self.complete):
            together = worker.filtered_views(path, 0, asked)
            for (keyframes, filters, muxer), found in zip(asked, together):
                alone = single_view(path, filters, muxer, keyframes)
                if muxer == worker.RAW_VIDEO:
                    self.assertEqual(found, alone)
                else:
                    self.assertEqual(worker.framehash_column(found.decode()), worker.framehash_column(alone.decode()))

    def test_coverage_is_one_read_and_still_tells_complete_from_incomplete(self):
        calls = []
        real = worker.run
        with patch.object(worker, 'run', side_effect=lambda *a: calls.append(a) or real(*a)):
            before = worker.setup_coverage(self.clip, 0)
        self.assertEqual(sum(str(call[0]).endswith('ffmpeg') for call in calls), 1)
        self.assertFalse(worker.setup_is_complete(before))
        self.assertTrue(worker.setup_is_complete(worker.setup_coverage(self.complete, 0)))
        coverage, sei = worker.setup_coverage_and_sei(self.complete, 0)
        self.assertEqual(coverage, worker.setup_coverage(self.complete, 0))
        self.assertEqual(sei, worker.sei_packet_count(self.complete, 0))

    def test_a_changed_picture_is_still_refused(self):
        other = worker.add_inband_setup(make_hevc(self.folder / 'b.mkv', 1, sound=False), self.folder / 'other', 0)
        with self.assertRaisesRegex(ValueError, 'changed'):
            worker.verify_inband_setup(self.clip, other, 0)


def add_chapters(source, path, seconds):
    """A copy of a clip with two named chapters."""
    listing = path.with_suffix('.ffmeta')
    half = seconds * 500
    listing.write_text(';FFMETADATA1\n' + ''.join(
        f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={start + half}\ntitle={path.stem} {number}\n'
        for number, start in ((1, 0), (2, half))))
    media.run(FFMPEG, '-v', 'error', '-nostdin', '-i', source, '-f', 'ffmetadata', '-i', listing, '-map', '0',
              '-map_chapters', '1', '-c', 'copy', path)
    return path


class JoinCase(unittest.TestCase):
    """Real joins of two generated HEVC clips, each with two chapters."""

    SOUND = True

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name).resolve()
        cls.clips = [add_chapters(make_hevc(cls.folder / f'plain{n}.mkv', n, sound=cls.SOUND),
                                  cls.folder / f'clip{n}.mkv', 4) for n in range(2)]

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def join(self, name, patches=(), **extra):
        """Run one join. Returns (the output path, what it printed, whether it succeeded)."""
        out = self.folder / name
        job = {'sources': [str(path) for path in self.clips], 'destination': str(out), **extra}
        printed, worked = io.StringIO(), True
        with contextlib.ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                try:
                    worker.run_join_job(job)
                except SystemExit:
                    worked = False
        return out, printed.getvalue(), worked


def ffmpeg_route():
    """Make MKVToolNix's append fail, so that the join takes FFmpeg's."""
    real = worker.append_join_clips

    def append(sources, output, mkvmerge, movies, *rest, **named):
        if mkvmerge:
            raise RuntimeError('MKVToolNix is made to fail by this test.')
        return real(sources, output, mkvmerge, movies, *rest, **named)

    return patch.object(worker, 'append_join_clips', append)


def damaged_append(drop, route=None):
    """After each real append, rewrite the joined file without one video packet (drop=None rewrites it whole)."""
    real = worker.append_join_clips

    def append(sources, output, mkvmerge, movies, *rest, **named):
        if route == 'ffmpeg' and mkvmerge:
            raise RuntimeError('MKVToolNix is made to fail by this test.')
        timed = real(sources, output, mkvmerge, movies, *rest, **named)
        rewritten = output.with_name('rewritten.mkv')
        chain = () if drop is None else ('-bsf:v', f'noise=drop=eq(n\\,{drop})')
        media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-copyts', '-i', output, '-map', '0', '-c', 'copy', *chain,
                  '-avoid_negative_ts', 'disabled', rewritten)
        rewritten.replace(output)
        return timed

    return patch.object(worker, 'append_join_clips', append)


@unittest.skipUnless(HEVC_READY, 'needs FFmpeg with x265')
class MemoryTests(unittest.TestCase):
    """Item 3: what a join remembers of a file is what a fresh read finds, and only while the file is unchanged."""

    def test_remembered_packets_and_a_changed_file(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = make_hevc(Path(folder) / 'a.mkv', seconds=2)
            fresh = worker.read_clip_packets(clip)
            digests = worker.packet_hashes(clip)
            before = worker.packet_memory.begin(folder)
            try:
                self.assertEqual(worker.read_clip_packets(clip, kept=True), fresh)
                with patch.object(worker, 'scan_join_packets', side_effect=AssertionError('read again')):
                    self.assertEqual(worker.read_clip_packets(clip, kept=True), fresh)
                worker.packet_memory.remember_digests(clip, worker.packet_memory.revision(clip), digests)
                self.assertEqual(worker.packet_hashes(clip), digests)
                with clip.open('ab') as file:
                    file.write(b'\0')
                self.assertIsNone(worker.packet_memory.replay(clip))
                self.assertIsNone(worker.packet_memory.digests(clip))
            finally:
                worker.packet_memory.end(before)

    def test_the_checks_digests_are_the_ones_a_fresh_read_gives(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = make_hevc(Path(folder) / 'a.mkv', seconds=2)
            joined = Path(shutil.copy(clip, Path(folder) / 'joined.mkv'))
            fresh = worker.packet_hashes(joined)
            before = worker.packet_memory.begin(folder)
            try:
                worker.verify_join_packets([clip], joined, [worker.join_probe(clip)], Path(folder))
                self.assertEqual(worker.packet_memory.digests(joined), fresh)
            finally:
                worker.packet_memory.end(before)


def chapters_of(path):
    movie = worker.join_probe(path)
    return [(item['tags']['title'], round(float(item['start_time']), 2)) for item in movie['chapters']]


READY = HEVC_READY and bool(shutil.which('mkvmerge')) and bool(shutil.which('mkvpropedit'))
EXPECTED = [('clip0 1', 0.0), ('clip0 2', 2.0), ('clip1 1', 4.0), ('clip1 2', 6.0)]


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class ChapterWritingTests(JoinCase):
    """Item 2: on FFmpeg's route the MKV chapters are written in place, without FFmpeg rewriting the file for them."""

    def test_chapters_are_written_once_and_the_file_is_not_rewritten(self):
        with patch.object(worker, 'restore_join_chapters', side_effect=AssertionError('rewritten')):
            out, printed, worked = self.join('chapters.mkv', [ffmpeg_route()])
        self.assertTrue(worked, printed)
        found = chapters_of(out)
        self.assertEqual([title for title, _ in found], [title for title, _ in EXPECTED])
        for (_, start), (_, wanted) in zip(found, EXPECTED):
            self.assertAlmostEqual(start, wanted, delta=0.1)

    def test_wrong_expected_times_are_corrected_and_checked_again(self):
        def guess(parts, output, movies):
            return ({n: 0 for n in range(len(movies))}, {n: (n, n + 4) for n in range(len(movies))})

        out, printed, worked = self.join('corrected.mkv',
                                         [ffmpeg_route(), patch.object(worker, 'predicted_join_timeline', guess)])
        self.assertTrue(worked, printed)
        self.assertIn('chapter times are corrected', printed)
        self.assertAlmostEqual(chapters_of(out)[2][1], 4.0, delta=0.1)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class RouteChapterTests(JoinCase):
    """Item 4: on MKVToolNix's route the chapters go in first, and one check covers the finished file."""

    SOUND = False

    def test_one_check_of_the_finished_file(self):
        calls = []
        real = worker.verify_join_packets
        with patch.object(worker, 'verify_join_packets', side_effect=lambda *a, **k: calls.append(1) or real(*a, **k)):
            out, printed, worked = self.join('once.mkv')
        self.assertTrue(worked, printed)
        self.assertNotIn('Trying FFmpeg', printed)
        self.assertEqual(len(calls), 1, printed)
        found = chapters_of(out)
        self.assertEqual([title for title, _ in found], [title for title, _ in EXPECTED])
        for (_, start), (_, wanted) in zip(found, EXPECTED):
            self.assertAlmostEqual(start, wanted, delta=0.1)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class DirectConcatTests(JoinCase):
    """Item 6: parts FFmpeg wrote are appended as they are, and the result is checked as always."""

    TRIMS = [{'unit': 'frames', 'start': '25', 'end': ''}, {'unit': 'frames', 'start': '25', 'end': ''}]

    def test_cut_sections_are_not_copied_again(self):
        out, printed, worked = self.join('direct.mkv', [ffmpeg_route()], trims=self.TRIMS)
        self.assertTrue(worked, printed)
        self.assertNotIn('Preparing clip', printed)
        self.assertNotIn('made again from prepared copies', printed)

    def test_uncut_sources_are_copied_as_before(self):
        out, printed, worked = self.join('uncut.mkv', [ffmpeg_route()])
        self.assertTrue(worked, printed)
        self.assertIn('Preparing clip 2', printed)

    def test_a_refused_direct_join_is_made_again_from_copies(self):
        real = worker.verify_join_packets
        calls = []

        def verify(*args, **named):
            calls.append(1)
            if len(calls) == 1:
                raise ValueError('Joining lost source packets.')
            return real(*args, **named)

        out, printed, worked = self.join('again.mkv', [ffmpeg_route(),
                                                       patch.object(worker, 'verify_join_packets', verify)],
                                         trims=self.TRIMS)
        self.assertTrue(worked, printed)
        self.assertIn('made again from prepared copies', printed)
        self.assertIn('Preparing clip 2', printed)

    def test_a_dropped_packet_is_still_refused(self):
        out, printed, worked = self.join('lost.mkv', [damaged_append(37, 'ffmpeg')], trims=self.TRIMS)
        self.assertFalse(worked, printed)
        self.assertFalse(out.exists(), printed)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class EarlyTrackCheckTests(JoinCase):
    """Item 7: a re-compressed section with the wrong tracks is refused before its long verification."""

    def test_wrong_tracks_are_refused_before_the_verification(self):
        real = worker.exact_sections.assemble_section
        verified = []

        def assemble(*args):
            made = real(*args)
            silent = made['output'].with_name('silent.mkv')
            media.run(FFMPEG, '-v', 'error', '-nostdin', '-i', made['output'], '-map', '0:v', '-c', 'copy', silent)
            silent.replace(made['output'])
            return made

        out, printed, worked = self.join(
            'early.mkv', [patch.object(worker.exact_sections, 'assemble_section', assemble),
                          patch.object(worker.exact_sections, 'verify_section',
                                       lambda *a: verified.append(1) or self.fail('verified'))],
            trims=[{'unit': 'frames', 'start': '30', 'end': ''}, {'unit': 'frames', 'start': '30', 'end': ''}],
            exactStarts={'mkv': 'automatic', 'mp4': 'automatic'})
        self.assertIn('different track parameters', printed)
        self.assertEqual(verified, [])


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class TrialAppendTests(JoinCase):
    """Item 5: a short trial of the join points picks the tool, and never decides what is accepted."""

    def test_a_join_mkvtoolnix_cannot_make_skips_its_preparation(self):
        full = []
        real = worker.stage_for_append

        def stage(*args, **named):
            full.append(named.get('quiet', False))
            return real(*args, **named)

        out, printed, worked = self.join('trial.mkv', [patch.object(worker, 'TRIAL_APPEND_FROM', 0),
                                                       patch.object(worker, 'stage_for_append', stage)])
        self.assertTrue(worked, printed)
        self.assertIn('did not pass at a join point', printed)
        self.assertEqual(full, [True])
        self.assertEqual([title for title, _ in chapters_of(out)], [title for title, _ in EXPECTED])

    def test_mkvtoolnix_is_still_tried_in_full_when_ffmpeg_then_fails(self):
        real = worker.append_join_clips

        def append(sources, output, mkvmerge, movies, *rest, **named):
            if not mkvmerge:
                raise RuntimeError('FFmpeg is made to fail by this test.')
            return real(sources, output, mkvmerge, movies, *rest, **named)

        out, printed, worked = self.join('back.mkv', [
            patch.object(worker, 'TRIAL_APPEND_FROM', 0), patch.object(worker, 'append_join_clips', append),
            patch.object(worker, 'trial_append_failure', lambda *a: 'a false alarm')])
        self.assertIn('MKVToolNix is now tried on the whole sections', printed)
        self.assertIn('Appending with MKVToolNix', printed)

    # A full drive at FFmpeg's append, after a failed trial, is not "FFmpeg could not be verified" (#803).
    def test_no_room_is_not_taken_as_a_failed_ffmpeg_check(self):
        real = worker.require_room

        def require(folder, more, doing, **named):
            if doing == 'appending the sections with FFmpeg':
                raise worker.NoRoom('No room, made so by this test.')
            return real(folder, more, doing, **named)

        out, printed, worked = self.join('full.mkv', [
            patch.object(worker, 'TRIAL_APPEND_FROM', 0), patch.object(worker, 'require_room', require),
            patch.object(worker, 'trial_append_failure', lambda *a: 'a false alarm')])
        self.assertFalse(worked)
        self.assertIn('No room, made so by this test.', printed)
        self.assertNotIn('could not be verified either', printed)
        self.assertNotIn('Appending with MKVToolNix', printed)

    def test_small_joins_are_not_tried(self):
        out, printed, worked = self.join('small.mkv')
        self.assertTrue(worked, printed)
        self.assertNotIn('Trying MKVToolNix on a few seconds', printed)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class PassingTrialTests(JoinCase):
    """Item 5: where the trial passes, MKVToolNix is used and the final check still catches a lost packet."""

    SOUND = False

    def test_the_trial_passes_and_the_whole_join_is_checked(self):
        out, printed, worked = self.join('passes.mkv', [patch.object(worker, 'TRIAL_APPEND_FROM', 0)])
        self.assertTrue(worked, printed)
        self.assertIn('Trying MKVToolNix on a few seconds', printed)
        self.assertNotIn('did not pass at a join point', printed)
        self.assertNotIn('Trying FFmpeg', printed)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class ProgressWordsTests(JoinCase):
    """Item 8: the join says how much data is ahead, warns of a backup, and counts its reading to the right step."""

    def test_estimate_warning_and_the_step_before_the_first_read(self):
        order = []
        real_step, real_look = worker.job_progress.step, worker.setup_coverage_and_sei

        def step(key, *args, **named):
            order.append(key)
            return real_step(key, *args, **named)

        def look(*args):
            order.append('read')
            return real_look(*args)

        out, printed, worked = self.join('words.mkv', [
            patch.object(worker, 'time_machine_running', lambda: True),
            patch.object(worker.job_progress, 'step', step),
            patch.object(worker, 'setup_coverage_and_sei', look)])
        self.assertTrue(worked, printed)
        self.assertRegex(printed, r'works through about \d+\.\d GB')
        self.assertIn('A Time Machine backup is running', printed)
        self.assertEqual(order[order.index('read') - 1], ('look', 0), order)

    def test_no_backup_no_warning(self):
        out, printed, worked = self.join('quiet.mkv', [patch.object(worker, 'time_machine_running', lambda: False)])
        self.assertNotIn('Time Machine', printed)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class QuickCheckTests(unittest.TestCase):
    """D-330: the quick check is off unless asked, says so when used, and never refuses what the full check takes."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name).resolve()
        cls.clips = [make_hevc(cls.folder / f'long{n}.mkv', n, seconds=60) for n in range(2)]
        # The same pictures with AAC sound, which MKVToolNix can append.
        cls.aac = []
        for n, clip in enumerate(cls.clips):
            other = cls.folder / f'aac{n}.mkv'
            media.run(FFMPEG, '-v', 'error', '-nostdin', '-i', clip, '-c:v', 'copy', '-c:a', 'aac', other)
            cls.aac.append(other)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    join = JoinCase.join
    SMALL = patch.object(worker.quick_check, 'WINDOW', 4)

    def counted(self, name, patches=(), **extra):
        whole = []
        real = worker.scan_join_packets

        def scan(path, consume, hashed=True, window=None):
            if window is None and hashed and Path(path).name.startswith('joined'):
                whole.append(path)
            return real(path, consume, hashed, window)

        out, printed, worked = self.join(name, [patch.object(worker, 'scan_join_packets', scan), *patches], **extra)
        return out, printed, worked, whole

    def test_off_by_default(self):
        out, printed, worked, whole = self.counted('full.mkv')
        self.assertTrue(worked, printed)
        self.assertTrue(whole)
        self.assertNotIn('PARTLY', printed)

    def test_on_it_reads_only_windows_and_says_so(self):
        for name, route, clips in (('quick-mkvmerge.mkv', [], self.aac),
                                   ('quick-ffmpeg.mkv', [ffmpeg_route()], self.clips)):
            with self.subTest(name):
                out, printed, worked, whole = self.counted(
                    name, [patch.object(worker.quick_check, 'WINDOW', 4), *route], quickCheck=True,
                    sources=[str(path) for path in clips])
                self.assertTrue(worked, printed)
                self.assertNotIn('could not confirm', printed)
                self.assertEqual(whole, [], printed)
                self.assertIn('only PARTLY checked', printed)

    def test_a_packet_lost_at_the_join_is_refused(self):
        out, printed, worked, _ = self.counted(
            'lost-join.mkv', [patch.object(worker.quick_check, 'WINDOW', 4), damaged_append(1510, 'ffmpeg')],
            quickCheck=True)
        self.assertFalse(worked, printed)
        self.assertFalse(out.exists())
        self.assertIn('could not confirm', printed)
        self.assertNotIn('PARTLY', printed)

    def test_a_lost_keyframe_mid_file_is_found_by_the_index(self):
        out, printed, worked, _ = self.counted(
            'lost-key.mkv', [patch.object(worker.quick_check, 'WINDOW', 4), damaged_append(750, 'ffmpeg')],
            quickCheck=True)
        self.assertFalse(worked, printed)
        self.assertFalse(out.exists())

    def test_mp4_output_is_checked_in_full(self):
        out, printed, worked, _ = self.counted('full.mp4', quickCheck=True)
        self.assertIn('every packet of this join is checked', printed)
        self.assertNotIn('PARTLY', printed)


def untimed(path, number=0, seconds=4):
    """HEVC that carries no timing information inside the video (as Topaz and VideoToolbox write it), no sound."""
    media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f'testsrc2=s=320x180:r=25:d={seconds},hue=h={number * 67 % 360}', '-c:v', 'libx265', '-preset',
              'ultrafast', '-pix_fmt', 'yuv420p', '-x265-params',
              'keyint=30:min-keyint=30:scenecut=0:vui-timing-info=0:log-level=error', path)
    return path


def picture_lengths(path):
    return {packet['duration'] for packets in [worker.read_clip_packets(path, hashed=False)[0]] for packet in packets}


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class FrameLengthTests(unittest.TestCase):
    """#520: MKVToolNix keeps every picture's length of HEVC without timing information."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name).resolve()
        cls.clips = [untimed(cls.folder / f'u{n}.mkv', n) for n in range(2)]

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    join = JoinCase.join

    def test_only_video_without_its_own_timing_is_told_its_length(self):
        self.assertFalse(worker.hevc_states_timing(self.clips[0], 0))
        timed = make_hevc(self.folder / 'timed.mkv', seconds=2)
        self.assertTrue(worker.hevc_states_timing(timed, 0))
        movies = [worker.join_probe(timed)]
        worker.JOIN_ORIGINALS.clear()
        self.assertEqual(worker.frame_length_options(shutil.which('mkvmerge'), [timed], movies), [[]])

    def test_even_spacing(self):
        times = [Fraction(round(n * 1001 / 24), 1000) for n in range(500)]
        self.assertEqual(worker.even_frame_length(times), 41708333)
        self.assertEqual(worker.even_frame_length([Fraction(n, 25) for n in range(50)]), 40000000)
        self.assertIsNone(worker.even_frame_length([Fraction(n, 25) for n in (0, 1, 2, 4, 5)]))

    def test_the_join_is_made_by_mkvtoolnix_with_every_length_kept(self):
        out, printed, worked = self.join('kept.mkv')
        self.assertTrue(worked, printed)
        self.assertNotIn('Trying FFmpeg', printed)
        self.assertEqual(picture_lengths(out), {Fraction(1, 25)})

    def test_without_the_frame_length_the_check_refuses_it_and_names_the_clip(self):
        out, printed, worked = self.join('refused.mkv', [patch.object(worker, 'frame_length_options', lambda m, sources, movies: [[] for _ in sources])])
        self.assertRegex(printed, r'changed a packet duration in track 1 \(clip 1, u0.mkv, packet at \d+\.\d{3} s\)')

    def test_a_re_compressed_section_keeps_every_length(self):
        trims = [{'unit': 'frames', 'start': '40', 'end': ''}, {'unit': 'frames', 'start': '40', 'end': ''}]
        out, printed, worked = self.join('exact.mkv', trims=trims,
                                         exactStarts={'mkv': 'automatic', 'mp4': 'automatic'})
        self.assertTrue(worked, printed)
        self.assertIn('re-compressed pictures match', printed)
        self.assertNotIn('FAILED', printed)
        self.assertEqual(picture_lengths(out), {Fraction(1, 25)})

    def test_a_section_with_changed_lengths_is_refused(self):
        trims = [{'unit': 'frames', 'start': '40', 'end': ''}, {'unit': 'frames', 'start': '40', 'end': ''}]
        out, printed, worked = self.join('short.mkv', [patch.object(worker, 'even_frame_length', lambda times: None)],
                                         trims=trims, exactStarts={'mkv': 'automatic', 'mp4': 'automatic'})
        self.assertIn('A copied picture changed its length', printed)
        self.assertTrue(worked, printed)
        self.assertEqual(picture_lengths(out), {Fraction(1, 25)})

    def test_with_aac_sound_mkvtoolnix_is_refused_and_ffmpeg_makes_the_join(self):
        # Told the frame length, MKVToolNix puts a later clip's pictures before their place beside its AAC sound.
        clips = []
        for number, picture in enumerate(self.clips):
            clip = self.folder / f'sound{number}.mkv'
            media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', picture, '-f', 'lavfi', '-i',
                      f'anoisesrc=r=48000:a=0.3:seed={number + 3}:d=4', '-c:v', 'copy', '-c:a', 'aac', clip)
            clips.append(clip)
        with patch.object(type(self), 'clips', clips):
            out, printed, worked = self.join('sound.mkv')
        self.assertTrue(worked, printed)
        self.assertIn('Trying FFmpeg', printed)
        self.assertEqual(picture_lengths(out), {Fraction(1, 25)})

    def test_sound_past_the_last_picture_is_put_right_by_moving_the_next_sound(self):
        # The first clip's sound runs past its pictures and the second's starts a little after its first picture:
        # MKVToolNix, told the frame length, then puts the second clip's pictures early against its sound.
        clips = []
        for number, picture in enumerate(self.clips):
            clip = self.folder / f'late{number}.mkv'
            media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', picture, '-itsoffset', '0.05' if number else '0',
                      '-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={number + 3}:d=4.008', '-c:v', 'copy',
                      '-c:a', 'aac', clip)
            clips.append(clip)
        with patch.object(type(self), 'clips', clips):
            out, printed, worked = self.join('late.mkv')
            self.assertTrue(worked, printed)
            self.assertIn('Correcting where the sound sits against the pictures', printed)
            self.assertNotIn('Trying FFmpeg', printed)
            self.assertEqual(picture_lengths(out), {Fraction(1, 25)})
            _, printed, _ = self.join('late-uncorrected.mkv',
                                      [patch.object(worker, 'correct_join_timing', lambda *a, **k: None)])
            self.assertRegex(printed, r'changed timing or sync in late1.mkv, track 2 \(clip 2')

    def test_a_failure_at_a_clip_without_an_exact_start_is_not_blamed_on_one(self):
        trims = [{'unit': 'frames', 'start': '', 'end': ''}, {'unit': 'frames', 'start': '40', 'end': ''}]
        real = worker.verify_join_packets
        calls = []

        def verify(*args, **named):
            calls.append(1)
            if len(calls) == 1:
                raise worker.JoinMismatch('Joining changed a packet duration in track 1 (clip 1).', 0)
            return real(*args, **named)

        out, printed, worked = self.join('elsewhere.mkv', [patch.object(worker, 'verify_join_packets', verify)],
                                         trims=trims, exactStarts={'mkv': 'automatic', 'mp4': 'automatic'})
        self.assertIn('FAILED at clip 1, which has no exact start', printed)
        self.assertNotIn('an exact start FAILED', printed)

    def test_a_quick_cut_keeps_the_sound_before_time_zero(self):
        self.assertEqual(worker.quick_cut_range((Fraction(0), Fraction(5)), True), ('-t', '6.000000'))
        self.assertEqual(worker.quick_cut_range((Fraction(2), Fraction(5)), True)[:4],
                         ('-seek_timestamp', '1', '-ss', '2.000000'))
        self.assertEqual(worker.quick_cut_range((Fraction(2), Fraction(5)), False), ())


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class DroppedPacketTests(JoinCase):
    """The final check still refuses a joined file that lost one packet in the middle, on both routes."""

    def refused(self, name, route):
        out, printed, worked = self.join(name, [damaged_append(137, route)])
        self.assertFalse(worked, printed)
        self.assertFalse(out.exists(), printed)
        self.assertRegex(printed, 'Joining (lost source packets|changed)')

    def test_mkvtoolnix_route_then_ffmpeg_route(self):
        self.refused('lost-mkvmerge.mkv', None)

    def test_ffmpeg_route(self):
        self.refused('lost-ffmpeg.mkv', 'ffmpeg')

    def test_the_same_rewrite_without_the_drop_passes(self):
        out, printed, worked = self.join('whole.mkv', [damaged_append(None, 'ffmpeg')])
        self.assertTrue(worked, printed)


if __name__ == '__main__':
    unittest.main()
