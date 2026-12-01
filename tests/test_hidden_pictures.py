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


if __name__ == '__main__':
    unittest.main()
