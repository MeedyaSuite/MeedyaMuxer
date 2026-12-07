# Check that files which hide pictures are kept, refused or left alone as they should be.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""docs/plans/hidden-pictures.md, package P09b (#151, D-067, D-068). All media is generated; nothing is played.

"Shown" pictures are those a decoder presents: FFmpeg's, and AVFoundation's where swiftc is there.
"""
import contextlib
from fractions import Fraction
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import apple_check
import library_metadata as library
import media_fixtures as media
import mp4_edits
import remux_helper as worker

# A passthrough export of one stretch, which is what QuickTime Player's and Photos' Trim write.
TRIM = '''import AVFoundation
@main struct Trim { static func main() async {
    let a = CommandLine.arguments
    let asset = AVURLAsset(url: URL(fileURLWithPath: a[1]))
    guard let session = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetPassthrough) else { exit(1) }
    if a.count > 3 {
        session.timeRange = CMTimeRange(start: CMTime(seconds: Double(a[3])!, preferredTimescale: 600),
                                        end: CMTime(seconds: Double(a[4])!, preferredTimescale: 600))
    }
    do { try await session.export(to: URL(fileURLWithPath: a[2]), as: a[2].hasSuffix("mov") ? .mov : .mp4) }
    catch { exit(1) }
} }
'''


def quietly(function, *arguments, **named):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*arguments, **named)


def video(path):
    """(hidden, stretches) of the first video track."""
    track = mp4_edits.hidden_pictures(path)[0]
    return track['hidden'], track['stretches']


def shown(path):
    """The pictures FFmpeg presents, with their times."""
    text = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:v:0', '-fps_mode', 'passthrough',
                     '-f', 'framemd5', '-').decode()
    return [(line.split(',')[2].strip(), line.split(',')[-1].strip()) for line in text.splitlines()
            if line and not line.startswith('#')]


def heard(path):
    return media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-f', 'md5', '-')


@unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
class HiddenPictureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = folder = Path(folder.name).resolve()
        source = folder / 'Trim.swift'
        source.write_text(TRIM)
        cls.trim = folder / 'trim'
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(folder / 'cache'), str(source), '-o', str(cls.trim)), check=True, capture_output=True)
        # A and Ah: the app's own joins with a hidden lead-in in the second and third sections.
        cls.hiding, cls.plain = {}, {}
        for kind, extension, name in ((media.H264, '.mp4', 'A'), (media.HEVC, '.mov', 'Ah')):
            clips = [media.make_clip(folder / f'{name}-{n}.mp4', kind, n, bursts=True, b_frames=0) for n in range(3)]
            rate = media.KINDS[kind][0]
            start = str(float(Fraction(round(rate) + 11) / rate))
            cls.hiding[name] = folder / f'{name}{extension}'
            text = cls.join(clips, cls.hiding[name], [{}] + [{'start': start, 'end': '3'}] * 2)[0]
            cls.said = text
        no_b = media.make_clip(folder / 'nob.mp4', media.H264, 3, bursts=True, b_frames=0)
        with_b = media.make_clip(folder / 'withb.mp4', media.H264, 4, bursts=True)
        hevc_b = media.make_clip(folder / 'hevcb.mov', media.HEVC, 5, bursts=True)
        cls.ordinary = [no_b, with_b, hevc_b]
        # B: trimmed with FFmpeg. C: trimmed as QuickTime Player does. D: both again from video with B-frames.
        for name, clip in (('B', no_b), ('Db', with_b), ('Dh', hevc_b)):
            cls.hiding[name] = cls.ffmpeg(f'{name}{clip.suffix}', '-ss', '1.4', '-i', clip, '-c', 'copy')
        for name, clip, extension in (('C', no_b, '.mov'), ('Cm', no_b, '.mp4'), ('Dc', with_b, '.mov'),
                                      ('Dm', hevc_b, '.mp4')):
            cls.hiding[name] = folder / f'{name}{extension}'
            subprocess.run((str(cls.trim), str(clip), str(cls.hiding[name]), '1.4', '3.6'), check=True, timeout=120)
        cls.ordinary_more = cls.make_ordinary(with_b)
        cls.apple_copy = folder / 'AppleAudioCopy'
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(folder / 'cache'), str(Path(worker.__file__).with_name('AppleAudioCopy.swift')),
                        '-o', str(cls.apple_copy)), check=True, capture_output=True)

    @classmethod
    def ffmpeg(cls, name, *arguments):
        output = cls.folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *arguments, '-fflags', '+bitexact', output)
        return output

    @classmethod
    def make_ordinary(cls, clip):
        """Files whose edit lists only start or delay their tracks, as ordinary writers leave them."""
        made = [cls.ffmpeg(f'ordinary-{name}', *before, '-i', clip, *after) for name, before, after in (
            ('negative.mp4', (), ('-c', 'copy', '-movflags', 'negative_cts_offsets')),
            ('scale600.mov', (), ('-c', 'copy', '-movie_timescale', '600')),
            ('later.mov', (), ('-c', 'copy', '-output_ts_offset', '2')),
            ('shorter.mp4', (), ('-c', 'copy', '-t', '2.5')),
            ('keyframe.mp4', ('-ss', '1'), ('-c', 'copy')),
            ('fragments.mp4', (), ('-c', 'copy', '-movflags', 'frag_keyframe+empty_moov')),
            ('delayed.mp4', (), ('-c', 'copy', '-movflags', 'frag_keyframe+empty_moov+delay_moov')),
            ('phone.3gp', (), ('-c', 'copy')),
            ('plain.m4v', (), ('-c', 'copy', '-f', 'mp4')))]
        for name, delayed in (('sound-late.mp4', 1), ('video-late.mp4', 0)):
            inputs = [('-i', clip), ('-i', clip)]
            inputs[delayed] = ('-itsoffset', '0.5', '-i', clip)
            made.append(cls.ffmpeg(f'ordinary-{name}', *inputs[0], *inputs[1], '-map', '0:v', '-map', '1:a',
                                   '-c', 'copy'))
        for source in (clip, made[-1]):
            whole = cls.folder / f'apple-{source.stem}.mov'
            subprocess.run((str(cls.trim), str(source), str(whole)), check=True, timeout=120)
            made.append(whole)
        return made

    @classmethod
    def join(cls, clips, output, trims=None, fails=False):
        """Run a join. Returns what was printed and why it failed."""
        job = {'sources': list(map(str, clips)), 'destination': str(output), 'acceptDetailLoss': True}
        if trims:
            job['trims'] = trims
        with patch.object(worker, 'start_run_log', return_value=(cls.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure') as failed, \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                if not fails:
                    raise AssertionError(printed.getvalue()[-3000:] + str(failed.call_args))
        assert output.exists() != fails, printed.getvalue()[-3000:]
        return printed.getvalue(), str(failed.call_args.args[1]) if failed.call_args else None

    def remux(self, source, name, **options):
        output = self.folder / name
        quietly(worker.remux, source, output, lambda _: None, **options)
        return output

    def refused(self, source, name, words, copy=False, **options):
        with self.assertRaises(RuntimeError) as caught:
            quietly(worker.copy_plain if copy else worker.remux, source, self.folder / name, lambda _: None, **options)
        for word in (source.name, *words):
            self.assertIn(word, str(caught.exception))
        self.assertFalse((self.folder / name).exists())
        self.assertEqual(list(self.folder.glob('.meedya-*')), [])

    def same_to_players(self, source, output, apple=True):
        self.assertEqual(shown(output), shown(source))
        self.assertEqual(heard(output), heard(source))
        if apple:
            before, after = (apple_check.decode(path)[0] for path in (source, output))
            self.assertEqual([picture[1] for picture in after], [picture[1] for picture in before])
            for old, new in zip(before, after):
                self.assertAlmostEqual(old[0], new[0], delta=0.0005)

    def test_what_hides_pictures_is_counted(self):
        for name, expected in (('A', (22, 3)), ('Ah', (22, 3)), ('B', (12, 1)), ('C', (12, 1)), ('Cm', (12, 1))):
            with self.subTest(name):
                self.assertEqual(video(self.hiding[name]), expected)
        for path in self.hiding.values():
            self.assertTrue(any(map(mp4_edits.hides, mp4_edits.hidden_pictures(path))), path.name)

    def test_ordinary_edit_lists_hide_nothing(self):
        for path in self.ordinary + self.ordinary_more:
            with self.subTest(path.name):
                tracks = mp4_edits.hidden_pictures(path)
                self.assertEqual(len(tracks), 1)
                self.assertFalse(mp4_edits.hides(tracks[0]), tracks)
        self.assertEqual(mp4_edits.hidden_pictures(media.add_text(self.ordinary[0], self.folder / 'text.mkv')), [])

    def test_a_trimmed_fragmented_file_counts_as_hiding(self):
        trimmed = self.ffmpeg('trimmed-fragments.mp4', '-ss', '1.4', '-i', self.ordinary[0], '-c', 'copy',
                              '-movflags', 'frag_keyframe+empty_moov+delay_moov')
        track = mp4_edits.hidden_pictures(trimmed)[0]
        self.assertTrue(track['unknown'] and mp4_edits.hides(track))
        self.refused(trimmed, 'fragments-out.mov', ('fragments',))

    def edited(self, source, name, change):
        """A copy whose video edit list is replaced by change(its entries, movie clock, media clock)."""
        output = self.folder / name
        shutil.copyfile(source, output)
        with open(output, 'r+b') as file:
            offset, at_end, movie = library.mp4_movie_index(file)
            self.assertTrue(at_end)
            scale = mp4_edits._timed(dict(movie)[b'mvhd'])[0]
            position, boxes, media_scale = mp4_edits._video(movie)
            entries = change(mp4_edits.edit_entries(boxes), scale, media_scale)
            movie[position] = b'trak', b''.join(
                mp4_edits._full_edit_box(entries) if kind == b'edts' else library.box(kind, value)
                for kind, value in library.atoms(movie[position][1]))
            file.seek(offset)
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            file.truncate()
        return output

    def test_another_speed_is_noticed_and_refused(self):
        slow = self.edited(self.ordinary[0], 'slow.mp4',
                           lambda entries, *_: [(duration, start, 0x8000) for duration, start, _ in entries])
        self.assertTrue(mp4_edits.hidden_pictures(slow)[0]['speed_change'])
        self.refused(slow, 'slow-out.mov', ('another speed',))
        self.refused(slow, 'slow-out.mkv', ('another speed',))

    def test_two_edits_that_carry_straight_on_are_kept_exactly(self):
        # FFmpeg's own copy of such a file adds pictures, so it counts as hiding although every picture is shown.
        def split(entries, scale, media_scale):
            duration, start, rate = entries[-1]
            first = round(Fraction(3, 2) * scale)
            return [(first, start, rate), (duration - first, start + first * media_scale // scale, rate)]

        source = self.edited(self.ordinary[1], 'split.mp4', split)
        self.assertEqual(video(source), (0, 2))
        output = self.remux(source, 'split-out.mov')
        self.same_to_players(source, output, apple=False)
        self.assertEqual(len(shown(output)), 120)

    def test_mp4_and_mov_keep_hidden_pictures_hidden(self):
        for name, source in self.hiding.items():
            for extension in ('.mov', '.mp4'):
                with self.subTest(source=name, output=extension):
                    output = self.remux(source, f'kept-{name}{extension}')
                    # Apple's reader stalls on some decodes where B-frames are hidden (E17 h).
                    self.same_to_players(source, output, apple=not name.startswith('D'))
                    self.assertEqual(video(output), video(source))

    def test_the_apps_own_lead_in_join_shows_218_pictures_after_a_remux(self):
        output = self.remux(self.hiding['A'], 'regression.mov')
        self.assertEqual(len(apple_check.decode(output)[0]), 218)

    def test_replacing_the_original_keeps_them_hidden(self):
        for name in ('A', 'C'):
            with self.subTest(name):
                source = self.folder / f'replace-{name}{self.hiding[name].suffix}'
                original = self.folder / f'replace-{name}-original{source.suffix}'
                shutil.copyfile(self.hiding[name], source)
                shutil.copyfile(self.hiding[name], original)
                quietly(worker.remux, source, source, lambda _: None, replace_revision=worker.file_revision(source))
                self.same_to_players(original, source)

    def test_subtitles_and_chapters_stay_where_they_were(self):
        listed = media.add_text(self.ordinary[0], self.folder / 'listed.mkv', cues=((1500, 2000, 'one'),),
                                chapters=((0, 2000, 'first'), (2000, 4000, 'second')))
        whole = self.ffmpeg('listed.mp4', '-i', listed, '-map', '0', '-c', 'copy', '-c:s', 'mov_text')
        source = self.ffmpeg('listed-trim.mp4', '-ss', '1.4', '-i', whole, '-map', '0:v', '-map', '0:a', '-map', '0:s',
                             '-c', 'copy')
        output = self.remux(source, 'listed-out.mov')
        self.same_to_players(source, output)
        self.assertEqual(apple_check.chapters(output), apple_check.chapters(source))
        self.assertEqual(worker.subtitle_cues(output, 2), worker.subtitle_cues(source, 2))

    def test_matroska_is_refused(self):
        for name in ('A', 'B', 'C'):
            with self.subTest(name):
                self.refused(self.hiding[name], f'no-{name}.mkv', ('hidden', 'Choose MP4 or MOV'))

    def test_trimmed_uncompressed_sound_is_compared_byte_for_byte(self):
        """#163: FFmpeg groups PCM into packets as it likes, so QuickTime Player's trims of it were refused."""
        for b_frames in (0, 3):
            clip = media.make_clip(self.folder / f'pcm{b_frames}.mov', media.H264, 7, codec='pcm', bursts=True,
                                   b_frames=b_frames)
            source = self.folder / f'pcm{b_frames}-trim.mov'
            subprocess.run((str(self.trim), str(clip), str(source), '1.4', '3.6'), check=True, timeout=120)
            for extension in ('.mov', '.mp4'):
                with self.subTest(b_frames=b_frames, output=extension):
                    output = self.remux(source, f'pcm{b_frames}-kept{extension}')
                    self.same_to_players(source, output, apple=not b_frames)
                    self.assertEqual(video(output), video(source))
        # The bytes are really compared: another clip's sound does not pass.
        other = media.make_clip(self.folder / 'pcm-other.mov', media.H264, 9, codec='pcm', b_frames=0)
        self.assertNotEqual(mp4_edits._track_bytes(media.FFMPEG, clip, 1),
                            mp4_edits._track_bytes(media.FFMPEG, other, 1))

    def test_a_conversion_that_would_change_the_pictures_says_what_to_do(self):
        """#163: QuickTime Player's trim of video with B-frames, which FFmpeg's own copy does not keep."""
        clip = media.make_clip(self.folder / 'advice.mp4', media.H264, 6, codec='ac3')
        source = self.folder / 'advice-trim.mp4'
        subprocess.run((str(self.trim), str(clip), str(source), '1.4', '3.6'), check=True, timeout=120)
        self.refused(source, 'advice-out.mp4', ('remux it without adding or converting any track',),
                     aac_actions={1: 'add'})
        self.same_to_players(source, self.remux(source, 'advice-plain.mp4'), apple=False)

    def test_a_zero_clock_is_handled_as_before(self):
        """#163: it used to stop the worker."""
        source = self.folder / 'zero-clock.mp4'
        shutil.copyfile(self.ordinary[0], source)
        with open(source, 'r+b') as file:
            offset, at_end, movie = library.mp4_movie_index(file)
            self.assertTrue(at_end)
            index = next(number for number, (kind, _) in enumerate(movie) if kind == b'mvhd')
            header = movie[index][1]
            movie[index] = b'mvhd', header[:12] + bytes(4) + header[16:]
            file.seek(offset)
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            file.truncate()
        with self.assertRaisesRegex(ValueError, 'clock'):
            mp4_edits.hidden_pictures(source)
        with self.assertLogs(worker.LOG, 'WARNING'):
            self.assertIsNone(worker.picture_edits(source))

    def test_conversions_depend_on_what_the_file_plays(self):
        ac3 = media.make_clip(self.folder / 'ac3.mp4', media.H264, 6, codec='ac3')
        trimmed = self.ffmpeg('ac3-trim.mp4', '-ss', '1.4', '-i', ac3, '-c', 'copy')
        # One stretch at normal speed: converted as before, with the pictures still hidden.
        output = self.remux(trimmed, 'ac3-aac.mp4', aac_actions={1: 'add'})
        self.assertEqual(shown(output), shown(trimmed))
        self.assertEqual(video(output), video(trimmed))
        self.refused(self.hiding['A'], 'added-no.mp4', ('hidden', 'adding subtitles or lyrics'),
                     lyrics=(self.folder / 'none.lrc', 'eng'))

    def test_a_copy_that_lost_its_edit_lists_is_caught(self):
        with patch.object(worker.mp4_edits, 'carry_edits'):
            for name in ('A', 'C'):
                with self.subTest(name):
                    self.refused_by_check(self.hiding[name], f'lost-{name}.mov')

    def refused_by_check(self, source, name):
        with self.assertRaises((RuntimeError, ValueError)) as caught:
            quietly(worker.remux, source, self.folder / name, lambda _: None)
        self.assertFalse((self.folder / name).exists(), caught.exception)

    def test_the_last_check_reads_the_written_index(self):
        source = mp4_edits.hidden_pictures(self.hiding['A'])
        # What FFmpeg's own copy of a several-stretch file wrote before this package.
        copied = self.ffmpeg('ffmpeg-copy.mov', '-copyts', '-i', self.hiding['A'], '-map', '0', '-c', 'copy',
                             '-avoid_negative_ts', 'disabled')
        with self.assertRaisesRegex(RuntimeError, 'would not show the same pictures'):
            worker.check_hidden_output(source, copied, [0])
        with self.assertRaisesRegex(RuntimeError, 'would hide pictures'):
            worker.check_hidden_output([], self.hiding['B'], [0])

    def test_joins_are_refused_by_the_check_and_by_the_job(self):
        clip = self.ordinary[0]
        trim = {'start': '1', 'end': '2'}
        for name in ('A', 'Ah', 'B', 'C'):
            hiding = self.hiding[name]
            for position, clips in enumerate(([hiding, clip], [clip, hiding]), 1):
                for extension, trims in (('.mp4', None), ('.mov', [trim, trim]), ('.mkv', None), ('.mkv', [trim, trim])):
                    with self.subTest(source=name, position=position, output=extension, trimmed=bool(trims)):
                        output = self.folder / f'join-no{extension}'
                        _, why = self.join(clips, output, trims, fails=True)
                        self.assertIn(f'Clip {position} ({hiding.name})', why)
                        self.assertIn('Join the original clips instead', why)
            with self.subTest(source=name, job='check'), \
                    patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure') as failed:
                with contextlib.suppress(SystemExit):
                    quietly(worker.run_join_check, {'sources': [str(clip), str(hiding)]})
                self.assertIn(f'Clip 2 ({hiding.name})', str(failed.call_args.args[1]))
        self.assertEqual(list(self.folder.glob('.meedya-*')), [])

    def test_a_join_with_hidden_lead_ins_says_so(self):
        self.assertIn('This file hides 22 lead-in pictures', self.said)
        self.assertIn('cannot yet use this file in another join or remux it to MKV', self.said)
        output = self.folder / 'ordinary-join.mp4'
        other = self.folder / 'ordinary-copy.mp4'
        shutil.copyfile(self.ordinary[0], other)
        text, _ = self.join([self.ordinary[0], other], output)
        self.assertNotIn('This file hides', text)
        self.assertFalse(mp4_edits.hides(mp4_edits.hidden_pictures(output)[0]))
        # What an ordinary join made can be joined and remuxed again.
        self.join([output, self.ordinary[0]], self.folder / 'again.mp4')
        self.remux(output, 'ordinary-join.mkv')

    def test_ordinary_files_still_remux(self):
        for path in self.ordinary_more:
            if path.suffix == '.3gp':
                continue
            for extension in ('.mp4', '.mov', '.mkv'):
                with self.subTest(source=path.name, output=extension):
                    self.remux(path, f'still-{path.stem}-{path.suffix[1:]}{extension}')

    def test_other_inputs_copied_as_they_are(self):
        source = self.ffmpeg('trimmed.3gp', '-ss', '1.4', '-i', self.ordinary[0], '-c', 'copy')
        self.assertEqual(video(source)[0], 12)
        self.refused(source, 'gp.mkv', ('hidden',), copy=True)
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension):
                output = self.folder / f'gp{extension}'
                quietly(worker.copy_plain, source, output, lambda _: None)
                self.same_to_players(source, output)
                self.assertEqual(video(output), video(source))
        ordinary = next(path for path in self.ordinary_more if path.suffix == '.3gp')
        for extension in ('.mp4', '.mov', '.mkv'):
            with self.subTest(ordinary=extension):
                quietly(worker.copy_plain, ordinary, self.folder / f'gp-ordinary{extension}', lambda _: None)

    def test_the_copy_made_by_macos_is_checked(self):
        for name, source in (('ordinary', self.ordinary[0]), ('trimmed', self.hiding['C']),
                             ('several', self.hiding['A'])):
            with self.subTest(name):
                output = self.folder / f'apple-copy-{name}.mp4'
                try:
                    with patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(self.apple_copy)}):
                        quietly(worker.copy_spatial_movie, source, output, lambda _: None)
                except RuntimeError as error:
                    self.assertNotEqual(name, 'ordinary', error)
                    self.assertFalse(output.exists())
                else:
                    self.assertEqual([picture for _, picture in shown(output)],
                                     [picture for _, picture in shown(source)])

    def test_tag_writes_leave_hidden_pictures_hidden(self):
        copied = self.folder / 'tagged.mp4'
        shutil.copyfile(self.hiding['A'], copied)
        library.write_mp4_title(copied, 'A new title')
        library.write_mp4_track_dates(copied, {1: 3_000_000_000})
        self.assertEqual(video(copied), (22, 3))
        self.same_to_players(self.hiding['A'], copied)


class SampleTableTests(unittest.TestCase):
    """#163: counts are checked before any table is expanded. No media is needed."""

    def track(self, timed, listed, uniform=1, offsets=None):
        def table(*numbers):
            return bytes(4) + struct.pack(f'>{len(numbers)}I', *numbers)

        boxes = library.box(b'stts', table(1, timed, 1)) + library.box(b'stsz', table(uniform, listed))
        if offsets:
            boxes += library.box(b'ctts', table(1, offsets, 0))
        return {b'mdia': library.box(b'minf', library.box(b'stbl', boxes))}

    def test_a_table_claiming_billions_of_samples_is_not_expanded(self):
        for track in (self.track(2_000_000_000, 3), self.track(3, 3, offsets=2_000_000_000),
                      self.track(2_000_000_000, 2_000_000_000, uniform=0)):
            with self.assertRaises(ValueError):
                mp4_edits.sample_times(track)
        self.assertEqual(mp4_edits.sample_times(self.track(3, 3)), [(0, 1), (1, 1), (2, 1)])

    @unittest.skipUnless(media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
    def test_a_file_too_small_for_its_samples_is_refused_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            source = media.make_clip(Path(folder, 'huge.mp4'), b_frames=0, sound=False, seconds=1)
            with open(source, 'r+b') as file:
                offset, _, movie = library.mp4_movie_index(file)

                def claim(payload):
                    result = b''
                    for kind, value in library.atoms(payload):
                        if kind in {b'trak', b'mdia', b'minf', b'stbl'}:
                            value = claim(value)
                        elif kind == b'stts':
                            value = bytes(4) + struct.pack('>III', 1, 2_000_000_000, 1)
                        elif kind == b'stsz':
                            value = bytes(4) + struct.pack('>II', 100, 2_000_000_000)
                        elif kind == b'ctts':
                            continue
                        result += library.box(kind, value)
                    return result

                changed = [(kind, claim(value) if kind == b'trak' else value) for kind, value in movie]
                file.seek(offset)
                file.write(library.box(b'moov', library.encode_boxes(changed)))
                file.truncate()
            with self.assertRaisesRegex(ValueError, 'cannot hold'):
                mp4_edits.hidden_pictures(source)


@unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
class UnevenSoundTests(unittest.TestCase):
    """#160: sound that plays several stretches, as in the app's own join of AAC beside AC-3 (notice J)."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = folder = Path(folder.name).resolve()
        cls.clips = []
        for number in range(3):
            # The AC-3 track is made shorter than the AAC track on purpose: FFmpeg 9.0.x did it by losing the end of the
            # AC-3 sound, 9.1 does not (#362, group B), and these tests need two tracks of different lengths.
            aac, ac3 = (media.make_clip(folder / f'{codec}{number}.mp4', media.H264, number, codec=codec,
                                        bursts=True, b_frames=0,
                                        sound_seconds=media.SHORT_AC3_SECONDS if codec == 'ac3' else None)
                        for codec in ('aac', 'ac3'))
            cls.clips.append(media.add_sound(aac, ac3, folder / f'two{number}.mp4'))
        cls.joined = {}
        for extension in ('.mp4', '.mov'):
            cls.joined[extension] = folder / f'joined{extension}'
            cls.said = HiddenPictureTests.join.__func__(cls, cls.clips, cls.joined[extension])[0]

    def same(self, source, output, ffmpeg_tracks=(0, 1)):
        self.assertEqual(shown(output), shown(source))
        for number in range(2):
            heard_by = [media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', f'0:a:{number}',
                                  '-f', 'md5', '-') for path in (source, output)]
            if number in ffmpeg_tracks:
                self.assertEqual(heard_by[1], heard_by[0], f'FFmpeg, sound track {number + 1}')
            before, after = (apple_check.decode(path, 48000, number)[1] for path in (source, output))
            self.assertTrue(before)
            self.assertEqual(after, before, f'AVFoundation, sound track {number + 1}')
        self.assertEqual([track['edits'] for track in mp4_edits.uneven_tracks(output)],
                         [track['edits'] for track in mp4_edits.uneven_tracks(source)])

    def test_the_join_has_several_sound_edits_and_one_video_edit_and_says_what_that_means(self):
        for source in self.joined.values():
            (track,) = mp4_edits.uneven_tracks(source)
            self.assertEqual((track['track'], track['kind'], track['stretches']), (1, 'sound', 3))
            self.assertFalse(mp4_edits.hides(mp4_edits.hidden_pictures(source)[0]))
        self.assertIn('cannot yet use this file in another join or remux it to MKV', self.said)

    def test_remuxes_play_the_same_sound(self):
        for kind, source in self.joined.items():
            for extension in ('.mp4', '.mov'):
                with self.subTest(source=kind, output=extension):
                    output = self.folder / f'from-{kind[1:]}{extension}'
                    quietly(worker.remux, source, output, lambda _: None)
                    self.same(source, output)

    def test_replacing_the_original_plays_the_same_sound(self):
        for extension, source in self.joined.items():
            with self.subTest(extension):
                replaced, original = (self.folder / f'{name}{extension}' for name in ('replaced', 'original'))
                shutil.copyfile(source, replaced)
                shutil.copyfile(source, original)
                quietly(worker.remux, replaced, replaced, lambda _: None,
                        replace_revision=worker.file_revision(replaced))
                self.same(original, replaced)

    def test_the_copy_made_by_macos_keeps_the_sound_or_is_refused(self):
        binary = self.folder / 'AppleAudioCopy'
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(self.folder / 'cache'), str(Path(worker.__file__).with_name('AppleAudioCopy.swift')),
                        '-o', str(binary)), check=True, capture_output=True)
        output = self.folder / 'apple.mp4'
        try:
            with patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(binary)}):
                quietly(worker.copy_spatial_movie, self.joined['.mp4'], output, lambda _: None)
        except RuntimeError:
            self.assertFalse(output.exists())
        else:
            # The macOS copy changes how FFmpeg decodes the one-edit AC-3 track of any such file (#163).
            self.same(self.joined['.mp4'], output, ffmpeg_tracks=(0,))

    def refused(self, call, *words):
        with self.assertRaises(RuntimeError) as caught:
            quietly(call)
        for word in words:
            self.assertIn(word, str(caught.exception))
        self.assertEqual(list(self.folder.glob('.meedya-*')), [])
        return str(caught.exception)

    def test_matroska_and_conversions_are_refused(self):
        source = self.joined['.mp4']
        output = self.folder / 'no.mkv'
        text = self.refused(lambda: worker.remux(source, output, lambda _: None), source.name,
                            'plays its sound in several separate stretches', 'Choose MP4 or MOV')
        self.assertNotIn('picture', text)
        self.assertFalse(output.exists())
        output = self.folder / 'no-aac.mp4'
        self.refused(lambda: worker.remux(source, output, lambda _: None, aac_actions={2: 'add'}),
                     'converting or adding sound')
        self.assertFalse(output.exists())

    def test_joins_give_the_true_reason(self):
        source = self.joined['.mp4']
        for extension in ('.mp4', '.mkv'):
            with self.subTest(extension):
                output = self.folder / f'again{extension}'
                _, why = HiddenPictureTests.join.__func__(type(self), [self.clips[0], source], output, fails=True)
                self.assertIn(f'Clip 2 ({source.name}) plays its sound in several separate stretches', why)
                self.assertIn('Join the original clips instead', why)
                self.assertIn('remux it to MP4 or MOV', why)
                self.assertNotIn('skip', why)

    def split_sound(self, source, name, change):
        """A copy whose first sound track's edit list is replaced by change(duration, media time, ticks to media)."""
        output = self.folder / name
        shutil.copyfile(source, output)
        with open(output, 'r+b') as file:
            offset, at_end, movie = library.mp4_movie_index(file)
            self.assertTrue(at_end)
            scale = mp4_edits._timed(dict(movie)[b'mvhd'])[0]
            position, _, boxes = next(entry for entry in mp4_edits._tracks(movie) if entry[1] == b'soun')
            media_scale = mp4_edits._timed(mp4_edits._children(boxes[b'mdia'])[b'mdhd'])[0]
            duration, start, rate = mp4_edits.edit_entries(boxes)[-1]
            entries = change(duration, start, rate, Fraction(media_scale, scale))
            movie[position] = b'trak', b''.join(
                mp4_edits._full_edit_box(entries) if kind == b'edts' else library.box(kind, value)
                for kind, value in library.atoms(movie[position][1]))
            file.seek(offset)
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            file.truncate()
        return output

    def test_a_plain_copy_keeps_them_too(self):
        clip = self.folder / 'plain.3gp'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.folder / 'aac0.mp4', '-c', 'copy', clip)

        def halves(duration, start, rate, ticks):
            first = duration // 2
            return [(first, start, rate), (duration - first, start + int(first * ticks), rate)]

        source = self.split_sound(clip, 'split.3gp', halves)
        self.refused(lambda: worker.copy_plain(source, self.folder / 'gp.mkv', lambda _: None), 'sound', 'MKV')
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension):
                output = self.folder / f'split-gp{extension}'
                quietly(worker.copy_plain, source, output, lambda _: None)
                self.assertEqual(heard(output), heard(source))
                self.assertEqual(mp4_edits.uneven_tracks(output)[0]['edits'],
                                 mp4_edits.uneven_tracks(source)[0]['edits'])

    def test_sound_at_another_speed_is_carried(self):
        source = self.split_sound(self.folder / 'aac1.mp4', 'slow-sound.mp4',
                                  lambda duration, start, rate, ticks: [(duration, start, 0x8000)])
        self.assertTrue(mp4_edits.uneven_tracks(source)[0]['speed_change'])
        output = self.folder / 'slow-sound-out.mov'
        quietly(worker.remux, source, output, lambda _: None)
        self.assertEqual(mp4_edits.uneven_tracks(output)[0]['edits'], mp4_edits.uneven_tracks(source)[0]['edits'])
        self.refused(lambda: worker.remux(source, self.folder / 'slow-sound.mkv', lambda _: None), 'another speed')


@unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
class OpenGopTests(unittest.TestCase):
    """#162: pictures that nothing can decode, left before the first keyframe of a cut, are not hidden pictures."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = folder = Path(folder.name).resolve()
        cls.whole = {kind: {extension: media.make_clip(folder / f'{kind}{extension}', kind, 1, open_gop=True)
                            for extension in ('.mkv', '.mp4')} for kind in (media.H264, media.HEVC)}

    def ffmpeg(self, name, *arguments):
        output = self.folder / name
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *arguments, '-fflags', '+bitexact', output)
        return output

    def same_pictures(self, source, output):
        self.assertEqual([picture for _, picture in shown(output)], [picture for _, picture in shown(source)])

    def test_matroska_and_transport_stream_cuts_go_to_mp4_and_mov(self):
        sources = []
        for kind, whole in self.whole.items():
            sources.append(self.ffmpeg(f'cut-{kind}.mkv', '-ss', '1.5', '-i', whole['.mkv'], '-c', 'copy'))
        # Without sound: a split file with AAC is refused for its sound's start, before and after this change.
        subprocess.run((shutil.which('mkvmerge'), '-q', '-o', str(self.folder / 'split.mkv'), '--split',
                        'duration:1500ms', '--no-audio', str(self.whole[media.HEVC]['.mkv'])), check=True,
                       timeout=120)
        sources.append(self.folder / 'split-002.mkv')
        sources.append(self.ffmpeg('cut.ts', '-ss', '1.5', '-i', self.whole[media.HEVC]['.mkv'], '-c', 'copy'))
        for source in sources:
            for extension in ('.mp4', '.mov'):
                with self.subTest(source=source.name, output=extension):
                    output = self.folder / f'{source.stem}-{source.suffix[1:]}{extension}'
                    copy = worker.copy_plain if source.suffix == '.ts' else worker.remux
                    quietly(copy, source, output, lambda _: None)
                    self.same_pictures(source, output)

    def test_an_mp4_cut_on_a_keyframe_goes_to_matroska(self):
        left_out = 0
        for kind, at in ((media.H264, '1'), (media.H264, '2'), (media.HEVC, '1.001'), (media.HEVC, '2.002')):
            source = self.ffmpeg(f'key-{kind}-{at}.mp4', '-ss', at, '-i', self.whole[kind]['.mp4'], '-c', 'copy')
            track = mp4_edits.hidden_pictures(source)[0]
            with self.subTest(kind=kind, at=at):
                self.assertFalse(mp4_edits.hides(track), track)
                left_out += track['pictures'] - len(shown(source))
                output = self.folder / f'{source.stem}.mkv'
                quietly(worker.remux, source, output, lambda _: None)
                self.same_pictures(source, output)
        # Without pictures that cannot be decoded, this test would prove nothing.
        self.assertGreater(left_out, 0)

    def test_keyframe_cuts_of_mpeg_video_go_to_matroska(self):
        for codec in ('mpeg2video', 'mpeg4'):
            whole = self.ffmpeg(f'{codec}.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=4', '-pix_fmt',
                                'yuv420p', '-c:v', codec, '-g', '24', '-bf', '2', '-b:v', '1M')
            source = self.ffmpeg(f'key-{codec}.mp4', '-ss', '2', '-i', whole, '-c', 'copy')
            with self.subTest(codec):
                track = mp4_edits.hidden_pictures(source)[0]
                self.assertFalse(mp4_edits.hides(track), track)
                output = self.folder / f'key-{codec}.mkv'
                quietly(worker.remux, source, output, lambda _: None)
                self.same_pictures(source, output)

    def test_a_real_lead_in_on_open_gop_video_is_still_hidden(self):
        trim = self.folder / 'Trim.swift'
        trim.write_text(TRIM)
        binary = self.folder / 'trim'
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(self.folder / 'cache'), str(trim), '-o', str(binary)), check=True, capture_output=True)
        for kind, whole in self.whole.items():
            cut = self.ffmpeg(f'lead-{kind}.mp4', '-ss', '1.5', '-i', whole['.mp4'], '-c', 'copy')
            trimmed = self.folder / f'apple-{kind}.mp4'
            subprocess.run((str(binary), str(whole['.mp4']), str(trimmed), '1.4', '3.6'), check=True, timeout=120)
            for source in (cut, trimmed):
                with self.subTest(source.name):
                    self.assertGreater(mp4_edits.hidden_pictures(source)[0]['hidden'], 0)
                    with self.assertRaisesRegex(RuntimeError, 'hidden'):
                        quietly(worker.remux, source, self.folder / f'{source.stem}.mkv', lambda _: None)
                    output = self.folder / f'{source.stem}-kept.mov'
                    quietly(worker.remux, source, output, lambda _: None)
                    self.same_pictures(source, output)

    def test_leading_pictures_that_can_be_decoded_still_count(self):
        """HEVC may store pictures before a keyframe that need nothing earlier (RADL). A cut that hides them would
        have them shown in MKV."""
        whole = self.ffmpeg('radl.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24000/1001:d=4', '-pix_fmt',
                            'yuv420p', '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                            'log-level=none:keyint=24:min-keyint=24:scenecut=0:bframes=3:open-gop=0:radl=3')
        source = self.ffmpeg('radl-cut.mp4', '-ss', '1.001', '-i', whole, '-c', 'copy')
        self.assertEqual(mp4_edits.hidden_pictures(source)[0]['hidden'], 3)
        with self.assertRaisesRegex(RuntimeError, 'keeps 3 pictures hidden'):
            quietly(worker.remux, source, self.folder / 'radl.mkv', lambda _: None)


if __name__ == '__main__':
    unittest.main()
