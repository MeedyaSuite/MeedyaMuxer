# A join's staging space: intermediate files are released once checked (#188, D-141), and the need is estimated stage
# by stage (#308, D-142).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix on generated clips. Nothing here reads a recording of the owner's.
HOME and TMPDIR must be scratch folders when this runs."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_sections
import join_space
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import READY, copy, make, run, sections_joined


class Guard(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name).resolve()
        self.staging = self.folder / '.meedya-join-x'
        (self.staging / 'cut-0').mkdir(parents=True)
        self.source = self.folder / 'source.mkv'
        self.source.write_bytes(b'the only good copy')

    def test_a_staging_file_is_released(self):
        part = self.staging / 'cut-0' / 'part.mkv'
        part.write_bytes(b'part')
        self.assertTrue(join_space.release_staged(part, self.staging, [self.source]))
        self.assertFalse(part.exists())

    def test_a_source_is_never_removed(self):
        # A whole clip used from its start is staged as the source itself.
        self.assertFalse(join_space.release_staged(self.source, self.staging, [self.source]))
        self.assertFalse(join_space.release_staged(self.source, self.staging))
        # Not through a link, another name for it inside the staging folder, or a path that climbs out.
        link = self.staging / 'link.mkv'
        link.symlink_to(self.source)
        hard = self.staging / 'hard.mkv'
        os.link(self.source, hard)
        climbing = self.staging / 'cut-0' / '..' / '..' / 'source.mkv'
        for path in (link, hard, climbing):
            self.assertFalse(join_space.release_staged(path, self.staging, [self.source]), path)
        # A source that happens to lie inside the staging folder is kept as well.
        inside = self.staging / 'inside.mkv'
        inside.write_bytes(b'kept')
        self.assertFalse(join_space.release_staged(inside, self.staging, [inside]))
        self.assertEqual(self.source.read_bytes(), b'the only good copy')
        self.assertTrue(hard.exists() and link.is_symlink() and inside.exists())

    def test_nothing_but_a_file_is_removed(self):
        self.assertFalse(join_space.release_staged(self.staging / 'cut-0', self.staging))
        self.assertFalse(join_space.release_staged(self.staging / 'missing', self.staging))
        self.assertTrue((self.staging / 'cut-0').is_dir())


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def with_chapters(clip, path):
    listing = path.with_suffix('.ffmeta')
    listing.write_text(';FFMETADATA1\n' + ''.join(
        f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={start + 2000}\ntitle={name}\n'
        for start, name in ((0, 'First'), (2000, 'Second'))), encoding='utf-8')
    run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-f', 'ffmetadata', '-i', listing, '-map', '0',
        '-map_chapters', '1', '-c', 'copy', '-fflags', '+bitexact', path)
    return path


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Releases(unittest.TestCase):
    def test_intermediates_go_once_checked_and_sources_stay(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            first, second = (with_chapters(make(folder / f'{n}.mp4', n), folder / f'{n}.mkv') for n in (0, 1))
            before = {path: digest(path) for path in (first, second)}
            seen = []
            real_run, real_verify = worker.run, exact_sections.verify_section

            def noted(*args):
                last = Path(str(args[-1]))
                if any(str(a).endswith('parts/video.mkv') for a in args[:-1]) and last.parent.name.startswith('cut-'):
                    parts = last.parent / 'parts'
                    seen.append(('writing', (parts / 'tail.mkv').exists(), (parts / 'tail-setup' / 'tail.mkv').exists()))
                if str(args[-1]).endswith('with-chapters.mkv'):
                    seen.append(('rewrite', Path(str(args[-1])).parent.name))
                if '-f' in args and 'concat' in args:
                    seen.append(('concat',))
                return real_run(*args)

            def verified(host, source, movie, packets, planned, made):
                parts = made['parts']
                seen.append(('check', (parts / 'video.mkv').exists(), (parts / 'tail.mkv').exists(),
                             (parts / 'tail-setup' / 'tail.mkv').exists()))
                return real_verify(host, source, movie, packets, planned, made)

            appended = []
            real_append = worker.append_join_clips

            def appending(sources, output, *args, **kwargs):
                attempt = Path(output).parent
                appended.append(sorted(str(p.relative_to(attempt)) for p in attempt.glob('cut-*/*.mkv')))
                return real_append(sources, output, *args, **kwargs)

            with patch.object(worker, 'run', noted), patch.object(exact_sections, 'verify_section', verified), \
                    patch.object(worker, 'append_join_clips', appending):
                text = sections_joined([(first, None, None), (second, 33, None), (first, 1, 60)],
                                       folder / 'joined.mkv')
            self.assertIn('re-compressed pictures match', text)
            # The section was written with neither tail beside it, and checked without the joined video.
            self.assertIn(('writing', False, False), seen)
            self.assertIn(('check', False, False, False), seen)
            # No section was written a second time to give it its chapters.
            self.assertEqual([entry for entry in seen if entry[0] == 'rewrite' and entry[1].startswith('cut-')], [])
            # A cut section that was copied for MKVToolNix was gone before the append; the re-compressed one is there.
            self.assertEqual(appended[0], ['cut-1/1.mkv'])
            names = [chapter['tags']['title'] for chapter in worker.probe(folder / 'joined.mkv')['chapters']]
            self.assertEqual(names, ['First', 'Second'] * 3)
            self.assertEqual({path: digest(path) for path in before}, before)
            self.assertEqual(sorted(p.name for p in folder.glob('.meedya-*')), [])

    def test_ffmpeg_append_releases_its_own_copies_and_the_setup_copies(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            first, second = (make(folder / f'{n}.mp4', n) for n in (0, 1))
            before = {path: digest(path) for path in (first, second)}
            real_append, real_verify = worker.append_join_clips, worker.verify_join_output
            held_files = []

            def append(sources, output, mkvmerge, *args, **kwargs):
                if mkvmerge:
                    raise RuntimeError('forced')
                return real_append(sources, output, mkvmerge, *args, **kwargs)

            def verify(sources, output, *args, **kwargs):
                attempt = Path(output).parent
                held_files.append(sorted(str(p.relative_to(attempt)) for p in attempt.rglob('*.mkv')))
                return real_verify(sources, output, *args, **kwargs)

            with patch.object(worker, 'append_join_clips', append), patch.object(worker, 'verify_join_output', verify):
                sections_joined([(first, None, None), (second, 26, None)], folder / 'joined.mkv')
            # Verification compares the joined file with the sections; no other copy is left beside them.
            self.assertEqual(held_files[0], ['cut-1/1.mkv', 'joined.mkv'])
            self.assertEqual({path: digest(path) for path in before}, before)

GB = 1000 ** 3


def section(size, method='keyframe', cut=True, needs_copy=True, **more):
    return join_space.Section(size=size * GB, cut=cut, method=method, needs_copy=needs_copy, **more)


def busiest(sections, quicktime=False, mkvtoolnix=True, opus=False):
    needed, stage, finished = join_space.estimate([sections], quicktime, mkvtoolnix, opus)
    return round((needed - join_space.PAD) / GB, 1), stage, round(finished / GB, 1)


class Estimator(unittest.TestCase):
    """Sizes in GB. Copies and the joined file are counted two per cent larger."""

    def near(self, value, wanted):
        self.assertTrue(wanted <= value <= wanted * 1.025, (value, wanted))

    def test_a_whole_clip_mkv_join(self):
        # With setup data to add: the copies and the joined file; FFmpeg's append needs the same.
        size, stage, finished = busiest([section(10, 'copy', cut=False)] * 3)
        self.near(size, 60)
        self.assertEqual(finished, 30)
        # Nothing to add: FFmpeg's append (its clip copies and the joined file) is the larger stage.
        size, stage, _ = busiest([section(10, 'copy', cut=False, needs_copy=False)] * 3)
        self.near(size, 60)
        self.assertIn('FFmpeg', stage)

    def test_keyframe_cuts_keep_the_sections_while_ffmpeg_can_still_be_needed(self):
        size, stage, _ = busiest([section(10)] * 3)
        self.near(size, 90)

    def test_recompressed_starts_release_the_cuts_and_cannot_fall_back(self):
        parts = [section(10, 'keyframe'), section(10, 'recompress', extra=GB), section(10, 'recompress', extra=GB)]
        size, stage, _ = busiest(parts)
        self.near(size, 60)
        self.assertEqual(stage, 'appending the sections')
        # One section is much the largest: building it is the busiest stage, not four times every one of them.
        size, stage, _ = busiest([section(1, 'recompress'), section(40, 'recompress'), section(1, 'recompress')])
        self.near(size, 84)
        self.assertEqual(busiest([section(40, 'recompress', extra=GB)])[:2], (81.0, 'cutting section 1 of 1'))

    def test_without_mkvtoolnix_or_with_reordered_tracks(self):
        size, stage, _ = busiest([section(10, needs_copy=False)] * 3, mkvtoolnix=False)
        self.near(size, 90)

    def test_opus_cuts_do_not_count_ffmpegs_append(self):
        size, stage, _ = busiest([section(10, needs_copy=False, rewrite=True)] * 3, opus=True)
        self.near(size, 60)

    def test_converted_sound_and_paired_tracks_add_their_copies(self):
        size, _, finished = busiest([section(10, needs_copy=False, layers=(10 * GB, 12 * GB))] * 2)
        self.assertEqual(finished, 24)
        self.assertGreater(size, 20 + 20 + 24 + 24)

    def test_mp4(self):
        size, stage, _ = busiest([section(10, 'lead_in')] * 3, quicktime=True)
        self.near(size, 120)
        self.assertIn('MP4', stage)

    def test_the_need_is_the_largest_stage_of_any_attempt_never_their_sum(self):
        first = [section(10, 'recompress')] * 2
        second = [section(10)] * 2
        needed, stage, finished = join_space.estimate([first, second], False, True, False)
        alone = [join_space.estimate([attempt], False, True, False)[0] for attempt in (first, second)]
        self.assertEqual(needed, max(alone))
        self.assertIn('made again', stage)

    def test_the_job_that_was_refused(self):
        """About 36 GB kept, three sections, two re-compressed starts, MKV: refused as needing 322 GB (#308)."""
        recompressed = [section(14, 'keyframe'), section(12, 'recompress', extra=GB), section(10, 'recompress', extra=GB)]
        keyframes = [section(14), section(12), section(10)]
        needed = join_space.estimate([recompressed, keyframes], False, True, False)[0]
        self.assertTrue(100 * GB < needed < 130 * GB, needed / GB)

    def test_the_words_before_a_join(self):
        enough = join_space.report(100 * GB, 'appending the sections', 36 * GB, 500 * GB, '/')
        self.assertIn('Space for this join: about 100 GB', enough)
        self.assertIn("this Mac's own drive", enough)
        self.assertIn('The finished file will be about 36 GB', enough)
        short = join_space.report(100 * GB, 'appending the sections', 36 * GB, 50 * GB, '/', 80 * GB)
        for words in ('Not enough free space', '50 GB is free', 'while appending the sections', 'Save to',
                      'keyframe', 'about 80 GB'):
            self.assertIn(words, short)
        self.assertNotIn('keyframe', join_space.report(100 * GB, 'x', GB, GB, '/', 100 * GB))


def allocated(folder):
    total, seen = 0, set()
    for where, _, files in os.walk(folder):
        for name in files:
            try:
                found = os.lstat(os.path.join(where, name))
            except OSError:
                continue
            if found.st_ino not in seen:
                seen.add(found.st_ino)
                total += found.st_blocks * 512
    return total


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Measured(unittest.TestCase):
    """The estimate against the peak of real joins of generated clips (about 40 MB each)."""

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.folder = Path(held.name).resolve()
        clips = []
        for seed in (0, 1):
            path = cls.folder / f'{seed}.mkv'
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=20',
                '-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={seed + 3}:d=20', '-vf',
                'noise=alls=40:allf=t,format=yuv420p', '-c:v', 'libx265', '-tag:v', 'hvc1', '-preset', 'ultrafast',
                '-b:v', '16M', '-x265-params', 'log-level=none:keyint=50:min-keyint=50:scenecut=0:bframes=3:open-gop=1:'
                'vbv-maxrate=20000:vbv-bufsize=20000', '-c:a', 'ac3', path)
            clips.append(path)
        # A clip whose first half is nearly still and whose second half is busy, so that its average bit rate is far
        # below what a section cut from the busy half needs (review A of 4 December 2026).
        busy = cls.folder / 'busy.mkv'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=640x360:r=25:d=20',
            '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=20', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=9:d=40',
            '-filter_complex', '[1:v]noise=alls=60:allf=t[n];[0:v][n]concat=n=2:v=1:a=0[v]', '-map', '[v]', '-map', '2:a',
            '-vf', 'format=yuv420p', '-c:v', 'libx265', '-tag:v', 'hvc1', '-preset', 'ultrafast', '-b:v', '16M',
            '-x265-params', 'log-level=none:keyint=50:min-keyint=50:scenecut=0:bframes=3:open-gop=1:vbv-maxrate=20000:vbv-bufsize=20000',
            '-c:a', 'ac3', busy) if False else None
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=640x360:r=25:d=20',
            '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=20', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=9:d=40',
            '-filter_complex', '[1:v]noise=alls=60:allf=t,format=yuv420p[n];[0:v]format=yuv420p[g];[g][n]concat=n=2:v=1:a=0[v]',
            '-map', '[v]', '-map', '2:a', '-c:v', 'libx265', '-tag:v', 'hvc1', '-preset', 'ultrafast', '-b:v', '16M',
            '-x265-params', 'log-level=none:keyint=50:min-keyint=50:scenecut=0:bframes=3:open-gop=1:vbv-maxrate=20000:vbv-bufsize=20000',
            '-c:a', 'ac3', busy)
        cls.busy = busy
        cls.mkv = clips
        cls.mp4 = [copy(path, path.with_suffix('.mp4'), '-tag:v', 'hvc1') for path in clips]

    def join(self, name, clips, trims, extension='.mkv', patches=()):
        """Run a join, measuring the most the staging folder held. Returns (peak, attempts, needed, printed)."""
        out = self.folder / name
        out.mkdir()
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        peak, done, seen = [0], threading.Event(), {}

        def sample():
            peak[0] = max(peak[0], allocated(out))

        def poll():
            while not done.is_set():
                sample()
                time.sleep(0.01)

        real_run, real_release, real_estimate = worker.run, join_space.release_staged, join_space.estimate

        def measured_run(*args):
            try:
                return real_run(*args)
            finally:
                sample()

        def measured_release(*args, **kwargs):
            sample()
            return real_release(*args, **kwargs)

        def noted(attempts, *args):
            result = real_estimate(attempts, *args)
            seen.setdefault('first', (attempts, args, result[0]))
            return result

        thread = threading.Thread(target=poll)
        thread.start()
        try:
            with patch.object(worker, 'run', measured_run), patch.object(join_space, 'release_staged', measured_release), \
                    patch.object(join_space, 'estimate', noted):
                for item in patches:
                    item.start()
                try:
                    text = sections_joined([(clip, *trim) for clip, trim in zip(clips, trims)],
                                           out / ('joined' + extension))
                finally:
                    for item in patches:
                        item.stop()
        finally:
            done.set()
            thread.join()
        return (peak[0], *seen['first'], text)

    def bounded(self, peak, estimate):
        said = f'measured {peak / 1e6:.0f} MB, estimated {estimate / 1e6:.0f} MB'
        print(said, file=sys.stderr)
        self.assertLessEqual(peak, estimate, said)
        self.assertLessEqual(estimate, 1.3 * peak + join_space.PAD + 16e6, said)

    def clips_for(self, pair):
        return [pair[0], pair[1], pair[0]]

    KEYFRAMES = ((1, 250), (51, 450), (251, None))
    BETWEEN = ((1, 250), (73, 450), (262, None))
    WHOLE = ((None, None),) * 3

    def test_mkv_whole_clips(self):
        peak, _, _, needed, _ = self.join('whole', self.clips_for(self.mkv), self.WHOLE)
        self.bounded(peak, needed)

    def test_mkv_keyframe_cuts(self):
        peak, _, _, needed, _ = self.join('keys', self.clips_for(self.mkv), self.KEYFRAMES)
        self.bounded(peak, needed)

    def test_mkv_recompressed_starts(self):
        peak, attempts, args, needed, text = self.join('exact', self.clips_for(self.mkv), self.BETWEEN)
        self.assertEqual(text.count('re-compressed pictures match'), 2)
        # The join succeeded the first time; its own stages are compared, and the whole need covers them.
        self.bounded(peak, join_space.estimate(attempts[:1], *args)[0])
        self.assertLessEqual(peak, needed)

    def test_mkv_made_again_with_ffmpeg(self):
        real_append = worker.append_join_clips

        def append(sources, output, mkvmerge, *args, **kwargs):
            if mkvmerge:
                raise RuntimeError('forced')
            return real_append(sources, output, mkvmerge, *args, **kwargs)

        peak, _, _, needed, text = self.join('again', self.clips_for(self.mkv), self.BETWEEN,
                                             patches=[patch.object(worker, 'append_join_clips', append)])
        self.assertIn('Joining again', text)
        self.assertIn('FFmpeg stream copy', text)
        self.bounded(peak, needed)

    def test_mp4_whole_clips(self):
        peak, _, _, needed, _ = self.join('mp4-whole', self.clips_for(self.mp4), self.WHOLE, '.mp4')
        self.bounded(peak, needed)

    def test_mp4_cuts(self):
        peak, _, _, needed, _ = self.join('mp4-cuts', self.clips_for(self.mp4), self.BETWEEN, '.mp4')
        self.bounded(peak, needed)

    BUSY = ((501, 900), (601, 950), (551, None))

    def test_sections_from_a_busy_stretch_are_not_under_estimated(self):
        """Review A: the average bit rate of this clip is far below that of its second half, which the sections come from."""
        for extension, clips in (('.mkv', [self.busy, self.mkv[0], self.busy]),):
            for name, trims in (('keyframes', ((501, 900), (51, 450), (751, None))), ('exact', ((513, 900), (73, 450), (762, None)))):
                with self.subTest(extension=extension, trims=name):
                    peak, attempts, args, needed, _ = self.join(f'busy-{name}', clips, trims, extension)
                    self.bounded(peak, join_space.estimate(attempts[:1], *args)[0])
                    self.assertLessEqual(peak, needed)

    def test_a_join_that_fits_is_not_refused(self):
        """Free space of four times the clips, all told, is plenty for this job; the old check asked far more."""
        final = sum(path.stat().st_size for path in self.mkv)
        usage = shutil.disk_usage(self.folder)

        def limited(folder):
            return usage._replace(free=max(4 * final + join_space.PAD - allocated(self.folder / 'fits'), 0))

        self.join('fits', self.clips_for(self.mkv), self.BETWEEN,
                  patches=[patch.object(worker.shutil, 'disk_usage', limited)])


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class LowSpace(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name).resolve()
        self.clips = [make(self.folder / f'{n}.mp4', n) for n in (0, 1)]
        self.before = [digest(path) for path in self.clips]
        self.output = self.folder / 'joined.mkv'

    def stopped(self, free_after, trims, patches=()):
        """Run a join whose drive has room until free_after(command) is true of a tool that was run."""
        usage, full = shutil.disk_usage(self.folder), []
        real = worker.run

        def watching(*args):
            result = real(*args)
            if free_after is not None and free_after(list(map(str, args))):
                full.append(True)
            return result

        def disk(folder):
            return usage._replace(free=1000 if full or free_after is None else 10 ** 12)

        printed = io.StringIO()
        job = {'sources': list(map(str, self.clips)), 'destination': str(self.output), 'trims': trims}
        started = [patch.object(worker, 'run', watching), patch.object(worker.shutil, 'disk_usage', disk),
                   patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'),
                   patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')),
                   patch('sys.stdout', printed), *patches]
        for item in started:
            item.start()
        try:
            with self.assertRaises(SystemExit):
                worker.run_join_job(job)
        finally:
            for item in reversed(started):
                item.stop()
        self.assertFalse(self.output.exists())
        self.assertEqual(sorted(p.name for p in self.folder.iterdir() if p.name.startswith('.')), [])
        self.assertEqual([digest(path) for path in self.clips], self.before)
        return printed.getvalue()

    def test_it_is_said_before_anything_is_written(self):
        text = self.stopped(None, [{}, {'start': '33', 'unit': 'frames'}])
        for words in ('Not enough free space beside the destination', 'busiest point', 'The finished file', 'What helps',
                      'keyframe', 'Save to'):
            self.assertIn(words, text)
        self.assertNotIn('using 0:', text)

    def test_space_that_goes_while_cutting_stops_before_the_append(self):
        text = self.stopped(lambda args: args[-1].endswith('cut-1/1.mkv'), [{}, {'start': '26', 'unit': 'frames'}])
        self.assertIn('Not enough free space left', text)
        self.assertIn('Your files are unchanged', text)
        self.assertNotIn('Appending with', text)
        self.assertNotIn('Joining again', text)

    def test_space_that_goes_during_an_exact_start_is_not_tried_again(self):
        text = self.stopped(lambda args: args[-1].endswith('cut-1/1.mkv'), [{}, {'start': '33', 'unit': 'frames'}])
        self.assertIn('Not enough free space left', text)
        self.assertNotIn('Joining again', text)

    def test_space_that_goes_before_ffmpegs_append(self):
        full = []

        def append(sources, output, mkvmerge, *args, **kwargs):
            if mkvmerge:
                full.append(True)
                raise RuntimeError('forced')
            self.fail('FFmpeg\'s append was started without room')

        usage = shutil.disk_usage(self.folder)
        text = self.stopped(lambda args: False, [{}, {'start': '26', 'unit': 'frames'}], patches=[
            patch.object(worker, 'append_join_clips', append),
            patch.object(worker.shutil, 'disk_usage', lambda folder: usage._replace(free=1000 if full else 10 ** 12))])
        self.assertIn('appending the sections with FFmpeg', text)


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Check(unittest.TestCase):
    def test_the_join_check_says_what_is_needed(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            clips = [make(folder / f'{n}.mp4', n) for n in (0, 1)]
            job = {'sources': list(map(str, clips)), 'destination': str(folder / 'joined.mkv'),
                   'trims': [{}, {'start': '33', 'unit': 'frames'}]}
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                worker.run_join_check(job)
            line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
            space = json.loads(line.split('=', 1)[1])['space']
            self.assertTrue(space['enough'])
            self.assertGreater(space['needed'], space['finished'])
            self.assertGreater(space['finished'], 0)
            self.assertIn('Space for this join', space['message'])
            self.assertIn(space['stage'], space['message'])
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ['0.mp4', '1.mp4'])


if __name__ == '__main__':
    unittest.main()
