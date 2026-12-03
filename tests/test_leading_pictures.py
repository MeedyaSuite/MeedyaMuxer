# Joins of files cut at the keyframe of an open group of pictures (#166, #167).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A cut made with stream copy at such a keyframe leaves pictures that need the pictures before the cut. After another
clip they would be decoded against that clip and shown mixed with it. Tests use generated clips; skipped without
FFmpeg with x264 and x265 and MKVToolNix.
"""
import io
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import library_metadata as library
import media_fixtures as media
import mp4_edits
import remux_helper as worker
from test_exact_sections import make, pictures, run, sections_joined

READY = media.has_encoder('libx265') and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))


def open_gop_clip(path, codec, seed):
    """Six seconds at 30 a second with an open group of pictures and a keyframe each second."""
    if codec == 'h264':
        return media.make_clip(path, media.H264, seed, seconds=6, open_gop=True, picture_rate=30)
    return media.make_clip(path, media.HEVC, seed, seconds=6, open_gop=True, picture_rate=30)


@unittest.skipUnless(READY, 'needs FFmpeg with x264 and x265, and MKVToolNix')
class LeadingPictureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {}
        for codec in ('h264', 'hevc'):
            whole = open_gop_clip(cls.folder / f'{codec}.mp4', codec, 0)
            plain = open_gop_clip(cls.folder / f'{codec}-other.mp4', codec, 1)
            cut = cls.folder / f'{codec}-cut.mp4'
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', 2, '-i', whole, '-c', 'copy', cut)
            as_mkv = cls.folder / f'{codec}-cut.mkv'
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', 2, '-i', whole, '-c', 'copy', as_mkv)
            full = cls.folder / f'{codec}-full.mkv'
            run('mkvmerge', '-q', '-o', full, whole)
            split = cls.folder / f'{codec}-split.mkv'
            run('mkvmerge', '-q', '-o', split, '--split', 'parts:00:00:02-00:00:06', full)
            cls.clips[codec] = {'plain': plain, 'cut-mp4': cut, 'cut-mkv': as_mkv, 'split': split, 'whole': whole,
                                'other': plain}

    def refused(self, clips, name):
        output = self.folder / name
        with self.assertRaises(AssertionError) as caught:
            sections_joined(clips, output)
        self.assertFalse(output.exists())
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])
        return str(caught.exception)

    def test_a_cut_clip_used_after_another_is_refused_with_the_reason(self):
        for codec in ('h264', 'hevc'):
            for kind in ('cut-mp4', 'split'):
                for extension in ('mkv', 'mp4'):
                    with self.subTest(codec=codec, kind=kind, output=extension):
                        clips = self.clips[codec]
                        text = self.refused([(clips['plain'], None, None), (clips[kind], None, None)],
                                            f'out-{codec}-{kind}.{extension}')
                        self.assertIn(f'Clip 2 ({clips[kind].name}) begins with', text)
                        self.assertIn('Put this clip first, start it at a later keyframe', text)
                        self.assertNotIn('status 234', text)

    def test_a_cut_with_pictures_that_have_no_time_is_refused_after_another_clip(self):
        # FFmpeg writes a picture before a cut keyframe to MKV with a time that cannot be used.
        for codec in ('h264', 'hevc'):
            with self.subTest(codec=codec):
                clips = self.clips[codec]
                text = self.refused([(clips['plain'], None, None), (clips['cut-mkv'], None, None)],
                                    f'out-{codec}-untimed.mkv')
                self.assertIn(f'Clip 2 ({clips["cut-mkv"].name}) ', text)
                self.assertRegex(text, 'begins with|without a time')
                self.assertNotIn('status 234', text)

    def test_a_first_clip_joins_exactly_or_says_why_not(self):
        for codec in ('h264', 'hevc'):
            for kind in ('cut-mp4', 'split'):
                with self.subTest(codec=codec, kind=kind):
                    clips = self.clips[codec]
                    output = self.folder / f'out-{codec}-{kind}-first.mkv'
                    try:
                        sections_joined([(clips[kind], None, None), (clips['plain'], None, None)], output)
                    except AssertionError as error:
                        self.assertIn('Join the file it was cut from instead. Nothing was saved.', str(error))
                        self.assertFalse(output.exists())
                        continue
                    wanted = pictures(clips[kind], 'yuv420p') + pictures(clips['plain'], 'yuv420p')
                    self.assertEqual([h for _, h in pictures(output, 'yuv420p')], [h for _, h in wanted])

    def test_a_cut_clip_started_at_a_keyframe_of_its_own_joins_exactly(self):
        for codec in ('h264', 'hevc'):
            for kind in ('cut-mp4', 'split'):
                with self.subTest(codec=codec, kind=kind):
                    clips = self.clips[codec]
                    later = self.folder / f'out-{codec}-{kind}-later.mkv'
                    sections_joined([(clips['plain'], None, None), (clips[kind], '2.05', None)], later, times=True)
                    shown = [h for _, h in pictures(later, 'yuv420p')]
                    own = [h for _, h in pictures(clips[kind], 'yuv420p')]
                    used = len(shown) - 180
                    # The section is the end of the clip from a keyframe: nothing before it, no leading picture.
                    self.assertTrue(0 < used < len(own), used)
                    plain = [h for _, h in pictures(clips['plain'], 'yuv420p')]
                    # HEVC from the middle of a clip can show the pictures at the join in another order (#72), so
                    # all pictures are compared as a set there, and exactly for H.264.
                    self.assertEqual(sorted(shown), sorted(plain + own[len(own) - used:]))
                    if codec == 'h264':
                        self.assertEqual(shown, plain + own[len(own) - used:])

    def test_the_join_check_says_so_too(self):
        clips = self.clips['h264']
        job = {'sources': [str(clips['plain']), str(clips['cut-mp4'])], 'destination': str(self.folder / 'x.mkv'),
               'trims': [{}, {}]}
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure') as failed, \
                patch('sys.stdout', new_callable=io.StringIO), self.assertRaises(SystemExit):
            worker.run_join_check(job)
        self.assertIn('begins with', str(failed.call_args[0][1]))

    def test_a_remux_of_such_a_clip_is_as_before(self):
        for kind in ('cut-mp4', 'split'):
            clips = self.clips['h264']
            output = self.folder / f'remux-{kind}.mp4'
            with patch('sys.stdout', new_callable=io.StringIO):
                worker.remux(clips[kind], output, lambda _: None)
            self.assertEqual(len(pictures(output, 'yuv420p')), len(pictures(clips[kind], 'yuv420p')))

    def test_a_section_from_the_middle_of_a_clip_leaves_no_leading_pictures_or_wrong_order(self):
        # Keyframe starts, whole or after another clip, in MKV and MP4. H.264 must match the source exactly;
        # HEVC after another clip shows the pictures around the join in another order in FFmpeg (#72), so its
        # pictures are compared as a set.
        for codec in ('h264', 'hevc'):
            clips = self.clips[codec]
            for extension in ('mkv', 'mp4'):
                with self.subTest(codec=codec, output=extension):
                    output = self.folder / f'{codec}-middle.{extension}'
                    sections_joined([(clips['plain'], None, None), (clips['whole'], 61, None)], output)
                    got = [h for _, h in pictures(output, 'yuv420p')]
                    wanted = [h for _, h in pictures(clips['plain'], 'yuv420p')
                              + pictures(clips['whole'], 'yuv420p')[60:]]
                    self.assertEqual(len(got), len(wanted))
                    self.assertEqual(sorted(got), sorted(wanted))
                    if codec == 'h264':
                        self.assertEqual(got, wanted)


@unittest.skipUnless(media.has_encoder('libx264'), 'needs FFmpeg with x264')
class PcmStretchTests(unittest.TestCase):
    """#167: PCM sound that plays several stretches with gaps. Neither MKV nor MP4 and MOV take it, and the messages
    must not send the user from one to the other.
    """

    def test_no_message_points_to_the_other_container(self):
        with tempfile.TemporaryDirectory() as held:
            source = Path(held) / 'stretched.mov'
            media.make_clip(source, media.H264, 0, codec='pcm', b_frames=0)
            data = source.read_bytes()
            at = data.rfind(b'moov') - 4
            self.assertEqual(at + struct.unpack_from('>I', data, at)[0], len(data))

            def rebuilt(payload):
                result = b''
                for kind, body in library.atoms(payload):
                    if kind == b'trak' and b'soun' in body:
                        edits = mp4_edits._edit_box([(1000, 0), (1000, 96000), (1000, 144000)])
                        body = b''.join(library.box(name, part) + (edits if name == b'tkhd' else b'')
                                        for name, part in library.atoms(body) if name != b'edts')
                    result += library.box(kind, body)
                return result

            source.write_bytes(data[:at] + library.box(b'moov', rebuilt(data[at + 8:])))
            self.assertEqual([track['stretches'] for track in mp4_edits.uneven_tracks(source)], [3])
            for extension, words in (('.mov', 'cannot yet copy into MP4, MOV or MKV'),
                                     ('.mkv', 'into MP4 or MOV either')):
                with self.subTest(extension), self.assertRaises((RuntimeError, ValueError)) as caught:
                    with patch('sys.stdout', new_callable=io.StringIO):
                        worker.remux(source, Path(held) / f'out{extension}', lambda _: None)
                self.assertIn(words, str(caught.exception))
                self.assertNotIn('Choose MKV output', str(caught.exception))
                self.assertNotIn('Choose MP4 or MOV', str(caught.exception))


if __name__ == '__main__':
    unittest.main()


class ExplanationTests(unittest.TestCase):
    """Which failures are put down to clip 1's left-over pictures (#169 point 1). No media is needed."""

    def failing(self, error, leaving, methods):
        with worker.explained_by_leading(leaving, methods):
            raise error

    def test_a_failure_is_explained_when_exact_starts_are_not_in_use(self):
        with self.assertRaises(worker.CannotJoin) as caught:
            self.failing(RuntimeError('boom'), [Path('one.mkv')], ['keyframe', 'keyframe'])
        self.assertIn('Clip 1 (one.mkv) begins with pictures that a cut left behind', str(caught.exception))

    def test_a_failure_with_exact_starts_in_use_reaches_the_retry_unchanged(self):
        for method in worker.EXACT_METHODS:
            with self.subTest(method=method):
                error = RuntimeError('boom')
                with self.assertRaises(RuntimeError) as caught:
                    self.failing(error, [Path('one.mkv')], ['keyframe', method])
                self.assertIs(caught.exception, error)

    def test_a_failed_exact_join_is_never_reworded(self):
        error = worker.ExactJoinFailed('check failed')
        with self.assertRaises(worker.ExactJoinFailed):
            self.failing(error, [Path('one.mkv')], ['keyframe'])

    def test_nothing_is_blamed_when_no_picture_was_left_behind(self):
        with self.assertRaises(RuntimeError) as caught:
            self.failing(RuntimeError('boom'), [], ['keyframe'])
        self.assertNotIsInstance(caught.exception, worker.CannotJoin)
