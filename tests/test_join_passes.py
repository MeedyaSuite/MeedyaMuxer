# A join reads its files fewer times (#519) and still checks every packet of the joined file.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: these tests cover the work of #519, which removes repeated reads of large files from a join without
# loosening any check, and the optional quick check of D-330. They run the real worker on small generated clips. The
# clips are made by FFmpeg test sources, never a recording of the owner's.
"""Fewer passes over the data in a join, with the same checks. Generated clips only."""
# hashlib is not needed here; io and contextlib capture what a join prints.
import contextlib
from fractions import Fraction
import inspect
import io
import re
import subprocess
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import matroska_fixtures as matroska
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


def mkvmerge_clip(folder, number, video, sound, subtitles=(), chapters=False, open_gop=False):
    """A clip as MKVToolNix writes it, not FFmpeg, so the join did not make it itself."""
    made = folder / f'made{number}.mkv'
    if video == 'libx264':
        coding = ['-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-g', '25', '-keyint_min', '25',
                  '-sc_threshold', '0', '-bf', '3', '-x264-params', f'open-gop={int(open_gop)}']
    else:
        coding = ['-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-x265-params',
                  f'keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop={int(open_gop)}:log-level=error']
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s=320x180:r=25:d=4,hue=h={number * 67 % 360}', '-f', 'lavfi', '-i',
               f'anoisesrc=r=48000:a=0.3:seed={number + 3}:d=4', '-map', '0:v', '-map', '1:a', *coding, '-c:a', sound,
               '-ac', '2', '-strict', '-2', made]
    media.run(*command)
    merge = ['mkvmerge', '-q', '-o', folder / f'clip{number}.mkv', made]
    for order, subtitle in enumerate(subtitles):
        if subtitle == 'vobsub':
            # Disc picture subtitles, made from the same small picture stream.
            disc = folder / f'{number}-{order}-disc.mkv'
            # -fix_sub_duration gives each subtitle its length, as a disc's have.
            media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-fix_sub_duration', '-i',
                      matroska.pgs_stream(folder / f'{number}-{order}-disc.sup'),
                      '-c:s', 'dvdsub', disc)
            merge.append(disc)
        elif subtitle == 'pgs':
            merge.append(matroska.pgs_stream(folder / f'{number}.sup'))
        else:
            text = folder / f'{number}.srt'
            text.write_text('1\n00:00:00,500 --> 00:00:01,500\nOne\n\n2\n00:00:02,500 --> 00:00:03,500\nTwo\n')
            merge.append(text)
    if chapters:
        listing = folder / f'{number}.txt'
        listing.write_text(f'CHAPTER01=00:00:00.000\nCHAPTER01NAME=a{number}\nCHAPTER02=00:00:02.000\n'
                           f'CHAPTER02NAME=b{number}\n')
        merge[4:4] = ['--chapters', listing]
    media.run(*merge)
    return folder / f'clip{number}.mkv'


def joined_packets(path):
    """Every packet of a file as FFmpeg reads it (track, times, length, size, flags and a checksum), and its tracks."""
    ffprobe = worker.tool('ffprobe')
    packets = media.run(ffprobe, '-v', 'error', '-show_packets', '-show_data_hash', 'CRC32', '-show_entries',
                        'packet=stream_index,pts,dts,duration,size,flags,data_hash', '-of', 'csv', path)
    tracks = media.run(ffprobe, '-v', 'error', '-show_entries',
                       'stream=index,codec_name,start_time,extradata_size:stream_disposition:stream_tags=language,title',
                       '-of', 'compact', path)
    return packets, tracks


def decoded(path):
    """A checksum of every decoded picture, in order."""
    text = worker.run(FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v:0', '-f', 'framemd5', '-')
    return [line.rsplit(',', 1)[1].strip() for line in text.splitlines() if line and not line.startswith('#')]


def video_bytes(path):
    """A checksum of every video packet, in the order stored."""
    text = worker.run(worker.tool('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_data_hash', 'CRC32',
                      '-show_entries', 'packet=size,data_hash', '-of', 'csv=p=0', str(path))
    return text.split()


# A copy of a clip whose picture setup data is stated once more before one picture that is not a keyframe, which is
# where it stays in force into whatever clip follows (#808). bframes=0 keeps the pictures' order and stored order one.
def with_setup_part_way(clip, folder):
    folder.mkdir()
    raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', '-i', str(clip), '-map', '0:0', '-c', 'copy', '-bsf:v',
                          'hevc_mp4toannexb', '-f', 'hevc', 'pipe:1'], check=True, capture_output=True).stdout
    units = [unit for unit in re.split(b'\0\0\0?\x01', raw) if unit]
    kind = lambda unit: (unit[0] >> 1) & 0x3f
    picture = next(unit for unit in units if kind(unit) == 34)
    later = [place for place, unit in enumerate(units) if kind(unit) in (0, 1)][5]
    # One byte longer than the keyframes' own (decoders ignore it), so that theirs can be told apart below.
    units.insert(later, picture + b'\x80')
    stream = folder / 'part-way.hevc'
    stream.write_bytes(b''.join(b'\0\0\0\x01' + unit for unit in units))
    out = folder / clip.name
    media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-r', '25', '-i', stream, '-c', 'copy', '-bsf:v',
              'setts=ts=N/25/TB', out)
    # The keyframes' own setup units are turned into filler, in the pictures only (the file header writes their lengths
    # another way), so the one before the later picture is the only setup data left inside the video.
    data = out.read_bytes()
    for unit in {unit for unit in units if kind(unit) in (32, 33, 34) and not unit.endswith(b'\x80')}:
        length = len(unit).to_bytes(4, 'big')
        data = data.replace(length + unit, length + bytes([38 << 1, unit[1]]) + unit[2:])
    out.write_bytes(data)
    return out


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class SetupPartWayTests(unittest.TestCase):
    """Setup data before a picture that is not a keyframe would carry into the next clip, where no check decodes it."""

    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name).resolve()
        self.plain = [make_hevc(self.folder / f'{n}.mkv', n, sound=False, extra=':bframes=0') for n in range(2)]
        self.part_way = with_setup_part_way(self.plain[0], self.folder / 'mixed')

    def movies(self, clips):
        return [worker.join_probe(clip) for clip in clips]

    def mixes(self, clips):
        return worker.ffmpeg_would_mix_setup(clips, self.movies(clips))

    def test_such_a_clip_is_never_appended_as_it_is(self):
        mkvmerge = worker.mkv_tool_path('mkvmerge')
        self.assertTrue(worker.plain_setup_join(self.plain, self.movies(self.plain), mkvmerge, []))
        # The same clip twice, so that both state one setup: only the pictures tell them apart. No keyframe carries any.
        pair = [self.part_way, self.part_way]
        self.assertFalse(worker.keyframes_lack_setup(self.part_way, {'index': 0, 'codec_name': 'hevc'}) is False)
        self.assertEqual(worker.setup_coverage(self.part_way, 0)['pps'], 0)
        self.assertFalse(worker.plain_setup_join(pair, self.movies(pair), mkvmerge, []))

    def test_ffmpegs_append_is_refused_only_where_the_setup_would_carry_on(self):
        self.assertTrue(self.mixes([self.part_way, self.plain[1]]))
        # Nothing follows it, or what follows states its own setup in every keyframe.
        self.assertFalse(self.mixes([self.plain[1], self.part_way]))
        # A later clip whose keyframes do not state theirs is still at risk.
        self.assertTrue(self.mixes([self.part_way, self.part_way]))
        self.assertFalse(self.mixes(self.plain))

    def test_the_join_refuses_ffmpeg_and_publishes_nothing(self):
        out, printed = self.folder / 'out.mkv', io.StringIO()
        with ffmpeg_route(), patch.object(worker, 'ffmpeg_would_mix_setup', lambda *arguments: True), \
                contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed), self.assertRaises(SystemExit):
            worker.run_join_job({'sources': [str(path) for path in self.plain], 'destination': str(out)})
        self.assertIn('FFmpeg cannot join these clips safely', printed.getvalue())
        self.assertFalse(out.exists())


class RoomDecisionTests(unittest.TestCase):
    # A join inside another job works on pieces already staged, so its figure is not rounded up (D-637).
    def test_a_nested_join_is_not_rounded_up(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            clips = [make_hevc(folder / f'{n}.mkv', n, seconds=2, sound=False) for n in range(2)]
            asked = []
            with patch.object(worker.join_space, 'rounded_need', lambda size: asked.append(size) or size), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                worker.run_join_job({'sources': [str(path) for path in clips], 'destination': str(folder / 'o.mkv')},
                                    nested=True)
            self.assertEqual(asked, [])

    def test_rewriting_chapters_asks_for_room_first(self):
        source = inspect.getsource(worker.verify_join_output)
        self.assertLess(source.index("'writing the chapters'"), source.index('restore_join_chapters(output, expected)'))

    def test_a_figure_for_a_file_already_cut_is_not_rounded_up(self):
        with tempfile.TemporaryDirectory() as held:
            source = Path(held) / 'a'
            with source.open('wb') as stream:
                stream.truncate(2_100_000_000)
            self.assertEqual(worker.hdr_room_need(source, 1, True), 6_300_000_000)
            self.assertEqual(worker.hdr_room_need(source, 1), 10_000_000_000)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class PlainSetupTests(unittest.TestCase):
    """HEVC clips stating one setup are appended by MKVToolNix as they are, with no prepared copies (#808)."""

    def join(self, inside=None, patches=(), sound=False):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        folder = Path(held.name).resolve()
        clips = [make_hevc(folder / f'{n}.mkv', n, sound=sound) for n in range(2)]
        if inside is not None:
            # That clip carries its setup data in its keyframes too.
            clips[inside] = worker.add_inband_setup(clips[inside], folder / 'inside', 0)
        titled = folder / 'titled.mkv'
        media.run(FFMPEG, '-v', 'error', '-nostdin', '-i', clips[0], '-map', '0', '-c', 'copy', '-metadata',
                  'title=The first clip', titled)
        clips[0] = titled
        out, printed = folder / 'out.mkv', io.StringIO()
        with contextlib.ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                worker.run_join_job({'sources': [str(path) for path in clips], 'destination': str(out)})
        self.assertTrue(out.exists(), printed.getvalue())
        self.assertEqual(decoded(out), [picture for clip in clips for picture in decoded(clip)])
        return clips, out, printed.getvalue()

    def title(self, path):
        return worker.join_probe(path)['format'].get('tags', {})

    def test_one_setup_needs_no_prepared_copy(self):
        clips, out, printed = self.join()
        self.assertNotIn('now carry their setup data', printed)
        self.assertNotIn('Appending with FFmpeg', printed)
        self.assertEqual(video_bytes(out), [packet for clip in clips for packet in video_bytes(clip)])
        self.assertEqual(self.title(out).get('title'), 'The first clip')

    def test_ffmpegs_append_keeps_the_title(self):
        clips, out, printed = self.join(patches=[ffmpeg_route()])
        tags = self.title(out)
        self.assertEqual(tags.get('title'), 'The first clip')
        self.assertEqual([key for key in tags if key.upper().startswith(('_STATISTICS', 'NUMBER_OF', 'BPS'))], [])

    def test_clips_stating_different_setups_never_count_as_one(self):
        movies = [{'streams': [{'codec_type': 'video', 'codec_name': 'hevc', 'extradata_hash': value}]}
                  for value in ('CRC32:1', 'CRC32:1', 'CRC32:2')]
        self.assertEqual(worker.one_setup(movies[:2]), 'CRC32:1')
        self.assertIsNone(worker.one_setup(movies))

    def test_the_ten_second_look_tells_the_two_kinds_apart(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            clip = make_hevc(folder / 'a.mkv', 0, sound=False)
            inside = worker.add_inband_setup(clip, folder / 'inside', 0)
            video = {'index': 0}
            self.assertFalse(worker.keyframes_carry_setup(clip, video))
            self.assertTrue(worker.keyframes_carry_setup(inside, video))

    def test_setup_inside_one_clip_still_gets_copies(self):
        _, _, printed = self.join(inside=1)
        self.assertIn('now carry their setup data', printed)

    def test_an_mkvtoolnix_without_the_switch_still_gets_copies(self):
        _, _, printed = self.join(patches=[patch.object(worker, 'keeps_setup_as_is', lambda *a: False)])
        self.assertIn('now carry their setup data', printed)

    # The case-by-case way back: whatever fails without prepared copies is next made the earlier way.
    def failing_append(self, both=False, seen=None):
        real = worker.append_join_clips

        def append(parts, output, mkvmerge, *arguments, **named):
            if mkvmerge and (both or named.get('keep_setup')):
                # Unfinished files, as a try that stops halfway leaves them.
                Path(output).write_bytes(b'half')
                (Path(output).parent / 'half-made').mkdir(exist_ok=True)
                (Path(output).parent / 'half-made' / 'piece').write_bytes(b'half')
                raise RuntimeError('made to fail')
            if seen is not None:
                seen.append(sorted(path.name for path in Path(output).parent.iterdir()))
            return real(parts, output, mkvmerge, *arguments, **named)

        return patch.object(worker, 'append_join_clips', append)

    def test_a_failure_without_copies_is_made_again_with_them(self):
        seen = []
        _, _, printed = self.join(patches=[self.failing_append(seen=seen)])
        self.assertIn('could not make the join straight from the clips: made to fail', printed)
        self.assertIn('now carry their setup data', printed)
        self.assertIn('Joined by MKVToolNix from prepared copies.', printed)
        self.assertNotIn('Appending with FFmpeg', printed)
        self.assertNotIn('half-made', seen[0])
        self.assertNotIn('joined.mkv', seen[0])

    def test_with_no_room_for_copies_ffmpeg_joins(self):
        real = worker.require_room

        def room(folder, more, doing):
            if doing == 'joining from prepared copies':
                raise worker.NoRoom('Not enough room.')
            return real(folder, more, doing)

        _, _, printed = self.join(patches=[self.failing_append(), patch.object(worker, 'require_room', room)])
        self.assertIn('the earlier way with MKVToolNix is left out', printed)
        self.assertNotIn('now carry their setup data', printed)
        self.assertIn('Joined by FFmpeg stream copy.', printed)

    def test_no_room_for_mkvtoolnix_copies_still_joins_by_ffmpeg(self):
        real = worker.require_room

        def room(folder, more, doing, *arguments, **named):
            if doing.startswith('preparing section'):
                error = worker.NoRoom('Not enough room.')
                error.preparing = True
                raise error
            return real(folder, more, doing, *arguments, **named)

        _, _, printed = self.join(patches=[patch.object(worker, 'keeps_setup_as_is', lambda *a: False),
                                           patch.object(worker, 'require_room', room)])
        self.assertIn('MKVToolNix is left out, and FFmpeg stream copy is tried.', printed)
        self.assertNotIn('The join stopped', printed)
        self.assertIn('Appending with FFmpeg stream copy', printed)

    def test_when_both_mkvtoolnix_ways_fail_ffmpeg_joins(self):
        _, _, printed = self.join(patches=[self.failing_append(both=True)])
        self.assertIn('It is tried again the earlier way, with prepared copies.', printed)
        self.assertIn('MKVToolNix join could not be verified: made to fail', printed)
        self.assertIn('Joined by FFmpeg stream copy.', printed)

    # Fails the packet check of the try without prepared copies, on one kind of track (D-640).
    def failing_check(self, slot):
        real, plain = worker.verify_join_output, []
        append = worker.append_join_clips

        def noted(*arguments, **named):
            plain[:] = [named.get('keep_setup', False)]
            return append(*arguments, **named)

        def verify(*arguments, **named):
            if plain == [True]:
                raise worker.PacketsChanged('made to change', 0, slot)
            return real(*arguments, **named)

        return [patch.object(worker, 'append_join_clips', noted), patch.object(worker, 'verify_join_output', verify)]

    def test_a_sound_only_failure_goes_straight_to_ffmpeg(self):
        _, _, printed = self.join(sound=True, patches=self.failing_check(1))
        self.assertIn('Only the sound check failed', printed)
        self.assertNotIn('now carry their setup data', printed)
        self.assertNotIn('It is tried again the earlier way', printed)
        self.assertIn('Joined by FFmpeg stream copy.', printed)

    # The failure seen for real: MKVToolNix repacks FFmpeg's AC-3 priming, with or without prepared copies.
    def test_ffmpeg_written_ac3_goes_straight_to_ffmpeg(self):
        _, _, printed = self.join(sound=True)
        self.assertIn('Only the sound check failed', printed)
        self.assertNotIn('now carry their setup data', printed)
        self.assertIn('Joined by FFmpeg stream copy.', printed)

    def test_a_video_failure_is_still_made_again_with_copies(self):
        _, _, printed = self.join(sound=True, patches=self.failing_check(0))
        self.assertNotIn('Only the sound check failed', printed)
        self.assertIn('It is tried again the earlier way, with prepared copies.', printed)
        self.assertIn('now carry their setup data', printed)

    def test_a_later_check_failing_makes_the_join_again_with_copies(self):
        real, calls = worker.restore_regional_languages, []

        def restore(*arguments):
            calls.append(1)
            if len(calls) == 1:
                raise ValueError('made to fail later')
            return real(*arguments)

        _, _, printed = self.join(patches=[patch.object(worker, 'restore_regional_languages', restore)])
        self.assertIn('did not pass: made to fail later', printed)
        self.assertIn('now carry their setup data', printed)

    def test_a_trial_failing_without_copies_is_run_again_with_them(self):
        real = worker.trial_append_failure

        def trial(*arguments, **named):
            return 'made to fail' if named.get('plain') else real(*arguments, **named)

        _, _, printed = self.join(patches=[patch.object(worker, 'TRIAL_APPEND_FROM', 0),
                                           patch.object(worker, 'trial_append_failure', trial)])
        self.assertIn('did not pass at a join point without prepared copies (made to fail)', printed)
        self.assertIn('now carry their setup data', printed)
        self.assertNotIn('Appending with FFmpeg', printed)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class PlainSetupShapesTests(unittest.TestCase):
    """Clips appended as they are show the same pictures as clips appended from prepared copies (#808)."""

    def test_the_same_pictures_either_way(self):
        shapes = {'open groups and B-frames': (':bframes=3:open-gop=1', '.mkv', '.mkv', {}),
                  'sections cut at keyframes': ('', '.mkv', '.mkv', {'trims': DirectConcatTests.TRIMS}),
                  'MP4 clips in': ('', '.mp4', '.mkv', {}),
                  'MP4 out': ('', '.mkv', '.mp4', {})}
        for name, (extra, kind, output, more) in shapes.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as held:
                folder = Path(held).resolve()
                clips = [make_hevc(folder / f'{n}.mkv', n, sound=False, extra=extra) for n in range(2)]
                if kind == '.mp4':
                    for number, clip in enumerate(clips):
                        clips[number] = clip.with_suffix('.mp4')
                        media.run(FFMPEG, '-v', 'error', '-nostdin', '-i', clip, '-c', 'copy', '-tag:v', 'hvc1',
                                  clips[number])
                found, used = [], []
                for label, patches in (('plain', []),
                                       ('copied', [patch.object(worker, 'keeps_setup_as_is', lambda *a: False)])):
                    out, printed = folder / f'{label}{output}', io.StringIO()
                    with contextlib.ExitStack() as stack:
                        for item in patches:
                            stack.enter_context(item)
                        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                            worker.run_join_job({'sources': [str(path) for path in clips], 'destination': str(out),
                                                 **more})
                    self.assertTrue(out.exists(), printed.getvalue())
                    used.append('now carry their setup data' in printed.getvalue())
                    found.append(decoded(out))
                self.assertEqual(used, [False, True])
                self.assertEqual(found[0], found[1])

    def test_a_long_film_is_not_copied_when_only_the_short_clips_change(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            film = mkvmerge_clip(folder, 2, video='libx265', sound='dca', subtitles=('vobsub', 'vobsub'))
            clips = [mkvmerge_clip(folder, n, video='libx265', sound='dca') for n in (0, 1)] + [film]
            layout = [{'type': 'audio', 'template': [2, 1], 'cells': [1, 1, 1]},
                      {'type': 'subtitle', 'template': [2, 2], 'cells': [None, None, 2]},
                      {'type': 'subtitle', 'template': [2, 3], 'cells': [None, None, 3]}]
            found = []
            for label, patches in (('direct', []),
                                   ('copied', [patch.object(worker, 'DIRECT_READ_CODECS', frozenset())])):
                out, printed = folder / f'{label}.mkv', io.StringIO()
                with contextlib.ExitStack() as stack:
                    for item in [ffmpeg_route(), *patches]:
                        stack.enter_context(item)
                    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                        worker.run_join_job({'sources': [str(path) for path in clips], 'destination': str(out),
                                             'layout': layout})
                self.assertTrue(out.exists(), printed.getvalue())
                self.assertEqual('Preparing clip 3' in printed.getvalue(), label == 'copied', printed.getvalue())
                found.append(joined_packets(out))
            self.assertEqual(found[0], found[1])


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class DirectReadSourcesTests(unittest.TestCase):
    """A chosen MKV read as it is gives the same packets as one read from a prepared copy (#808)."""

    CASES = {'h264 aac': dict(video='libx264', sound='aac'),
             'h264 open groups, ac3, text subtitles': dict(video='libx264', sound='ac3', open_gop=True,
                                                           subtitles=('srt',)),
             'hevc open groups, truehd': dict(video='libx265', sound='truehd', open_gop=True),
             'h264 dts': dict(video='libx264', sound='dca'),
             'h264 ac3, disc picture subtitles': dict(video='libx264', sound='ac3', subtitles=('vobsub',)),
             'hevc eac3, picture subtitles': dict(video='libx265', sound='eac3', subtitles=('pgs',)),
             'h264 ac3 with chapters': dict(video='libx264', sound='ac3', chapters=True)}

    def test_the_same_packets_either_way(self):
        for name, case in self.CASES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as held:
                folder = Path(held).resolve()
                clips = [mkvmerge_clip(folder, number, **case) for number in range(2)]
                found = []
                for label, patches in (('direct', []),
                                       ('copied', [patch.object(worker, 'DIRECT_READ_CODECS', frozenset())])):
                    out = folder / f'{label}.mkv'
                    printed = io.StringIO()
                    with contextlib.ExitStack() as stack:
                        for item in [ffmpeg_route(), *patches]:
                            stack.enter_context(item)
                        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                            worker.run_join_job({'sources': [str(path) for path in clips], 'destination': str(out),
                                                 'allowPlainChapters': True})
                    text = printed.getvalue()
                    self.assertTrue(out.exists(), text)
                    self.assertEqual('Preparing clip' in text, label == 'copied', text)
                    self.assertNotIn('made again from prepared copies', text)
                    found.append(joined_packets(out))
                self.assertEqual(found[0], found[1])


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class DirectConcatTests(JoinCase):
    """Item 6: parts FFmpeg wrote are appended as they are, and the result is checked as always."""

    TRIMS = [{'unit': 'frames', 'start': '25', 'end': ''}, {'unit': 'frames', 'start': '25', 'end': ''}]

    def test_cut_sections_are_not_copied_again(self):
        out, printed, worked = self.join('direct.mkv', [ffmpeg_route()], trims=self.TRIMS)
        self.assertTrue(worked, printed)
        self.assertNotIn('Preparing clip', printed)
        self.assertNotIn('made again from prepared copies', printed)

    def test_uncut_sources_are_read_as_they_are(self):
        out, printed, worked = self.join('uncut.mkv', [ffmpeg_route()])
        self.assertTrue(worked, printed)
        self.assertNotIn('Preparing clip', printed)

    def test_uncut_sources_of_an_unmeasured_codec_are_copied_first(self):
        out, printed, worked = self.join('copied.mkv', [ffmpeg_route(),
                                                        patch.object(worker, 'DIRECT_READ_CODECS', frozenset())])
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
        # The way without prepared copies has its trial, then the earlier way has its own (D-638); no full preparation.
        self.assertEqual(full, [True, True])
        self.assertEqual([title for title, _ in chapters_of(out)], [title for title, _ in EXPECTED])

    def test_mkvtoolnix_is_still_tried_in_full_when_ffmpeg_then_fails(self):
        real = worker.append_join_clips

        def append(sources, output, mkvmerge, movies, *rest, **named):
            if not mkvmerge:
                raise RuntimeError('FFmpeg is made to fail by this test.')
            return real(sources, output, mkvmerge, movies, *rest, **named)

        out, printed, worked = self.join('back.mkv', [
            patch.object(worker, 'TRIAL_APPEND_FROM', 0), patch.object(worker, 'append_join_clips', append),
            patch.object(worker, 'trial_append_failure', lambda *a, **k: 'a false alarm')])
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
            patch.object(worker, 'trial_append_failure', lambda *a, **k: 'a false alarm')])
        # MKVToolNix needs less than FFmpeg would have: it is tried on the whole sections. It cannot make these clips,
        # so the lack of room is what is reported.
        self.assertFalse(worked)
        self.assertIn('Appending with MKVToolNix', printed)
        self.assertIn('NoRoom: No room, made so by this test.', printed)
        self.assertNotIn('could not be verified either', printed)

    def test_small_joins_are_not_tried(self):
        out, printed, worked = self.join('small.mkv')
        self.assertTrue(worked, printed)
        self.assertNotIn('Trying MKVToolNix on a few seconds', printed)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class NoRoomAfterTrialTests(JoinCase):
    """A join MKVToolNix can make is made, although a failed trial sent it to FFmpeg first and FFmpeg has no room."""

    SOUND = False

    def test_mkvtoolnix_makes_the_join(self):
        real = worker.require_room

        def require(folder, more, doing, **named):
            if doing == 'appending the sections with FFmpeg':
                raise worker.NoRoom('No room, made so by this test.')
            return real(folder, more, doing, **named)

        out, printed, worked = self.join('room.mkv', [
            patch.object(worker, 'TRIAL_APPEND_FROM', 0), patch.object(worker, 'require_room', require),
            patch.object(worker, 'trial_append_failure', lambda *a, **k: 'a false alarm')])
        self.assertTrue(worked, printed)
        self.assertTrue(out.exists(), printed)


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
        real_places = worker.setup_places

        def step(key, *args, **named):
            order.append(key)
            return real_step(key, *args, **named)

        def look(*args):
            order.append('read')
            return real_look(*args)

        # The read of the way without prepared copies (#808).
        def places(*args):
            order.append('read')
            return real_places(*args)

        out, printed, worked = self.join('words.mkv', [
            patch.object(worker, 'setup_places', places),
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
