# Fixes of the final review R9 part A: option injection into osascript, the shared .plexmatch, quotes in the FFmpeg
# concat list, '@' in mkvpropedit values, the qpfile path, old staging folders, backslashes in caption paths.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No window is shown and nothing is launched. HOME and TMPDIR must be scratch folders."""
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caption_tracks
import embedded_captions
import library_metadata as library
import remux_helper as worker


@unittest.skipUnless(Path('/usr/bin/osascript').exists(), 'needs osascript')
class OsascriptValuesTests(unittest.TestCase):
    def test_values_that_look_like_options_arrive_unchanged(self):
        with tempfile.TemporaryDirectory() as home:
            marker = Path(home, 'pwned-r9a')
            hostile = [f'-eproperty p : (do shell script "touch {marker}") --x.mkv', '-', '-x', '@file',
                       "it's \"quoted\"", 'line one\nline two']
            for value in hostile:
                with self.subTest(value=value):
                    # No window: the script only returns the first value it was given.
                    # The #433 guard refuses dialogs under unittest; the explicit test-only switch lets this no-window script run,
                    # and a run token stands in for the app starting the run.
                    with mock.patch.object(worker, 'ALLOW_TEST_OSASCRIPT', True), \
                            mock.patch.object(worker, 'RUN_TOKEN', 'test-token'):
                        answer = worker.dialog('return item 1 of argv', value, 'second')
                    self.assertEqual(answer, value)
            self.assertFalse(marker.exists())


class SharedPlexMatchTests(unittest.TestCase):
    def publish(self, out, episode, existing=None, show='Show'):
        work = Path(tempfile.mkdtemp(dir=out.parent))
        stage = work / 'stage'
        stage.mkdir()
        name = f'{show} S01E{episode:02d}.mkv'
        (stage / name).write_bytes(b'x')
        record = {'type': 'episode', 'show': show, 'season': 1, 'episode': episode}
        (stage / '.plexmatch').write_text(library.plex_hint(record, name))
        (stage / 'manifest.json').write_text(json.dumps({'artwork': [], 'nfo_aliases': []}))
        library.publish_flat_package(stage, out, name)
        shutil.rmtree(work)
        return out / '.plexmatch'

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base)
        self.out = self.base / 'show'
        self.out.mkdir()

    def test_first_then_second_episode_share_one_readable_file(self):
        self.publish(self.out, 1)
        match = self.publish(self.out, 2)
        self.assertEqual(match.read_text().splitlines(),
                         ['title: Show', 'season: 1', 'ep: 1: Show S01E01.mkv', 'ep: 2: Show S01E02.mkv'])
        self.assertNotIn(b'\\', match.read_bytes())

    def test_hand_written_file_keeps_every_line_and_gains_the_episode(self):
        original = b'title: Show\r\nseason: 1\r\n# my own note\r\nyear: 1999\r\nep: 1: Show S01E01.mkv\r\n'
        (self.out / '.plexmatch').write_bytes(original)
        match = self.publish(self.out, 2)
        data = match.read_bytes()
        self.assertTrue(data.startswith(original))
        self.assertIn(b'ep: 2: Show S01E02.mkv\r\n', data)

    def test_mismatched_header_leaves_existing_file_alone(self):
        original = b'title: Other Show\nseason: 4\nep: 1: Other.mkv\n'
        (self.out / '.plexmatch').write_bytes(original)
        self.publish(self.out, 2)
        self.assertEqual((self.out / '.plexmatch').read_bytes(), original)
        self.assertIn('ep: 2: Show S01E02.mkv', (self.out / 'Show S01E02.plexmatch').read_text())


import media_fixtures as media
from unittest.mock import patch


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'needs FFmpeg with x264')
class SplicedPartNamesTests(unittest.TestCase):
    def test_quote_and_backslash_in_the_source_name_still_join(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        folder = base / 'work'
        folder.mkdir()
        source = base / "Gardeners' World \\ Special.ts"
        parts = []
        for number in (1, 2):
            clip = media.make_clip(folder / f'{source.stem}-part{number:02d}.ts', number=number, seconds=1, sound=False)
            parts.append(clip)
        seen = {}

        def keep(staged, destination, *args, **kwargs):
            seen['packets'] = worker.packet_counts(staged)
            seen['staged'] = staged.name

        with patch.object(worker, 'copy_plain', keep), patch.object(worker, 'publish_data_sidecar', lambda side: ''):
            worker.copy_spliced_shapes(source, base / 'out.mkv', lambda text: None, parts, folder, None)
        self.assertTrue(seen['packets'])
        self.assertTrue(seen['staged'].endswith('-continuous.ts'))


import matroska_keep
MKVPROPEDIT = shutil.which('mkvpropedit')
MKVMERGE = shutil.which('mkvmerge')


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and MKVPROPEDIT and MKVMERGE, 'needs MKVToolNix')
class AttachmentValuesTests(unittest.TestCase):
    def test_attachment_values_starting_with_at_or_dash_are_kept_literally(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        source, written = base / 'source.mkv', base / 'written.mkv'
        media.make_clip(source, seconds=1, sound=False)
        shutil.copy(source, written)
        data = base / 'data.bin'
        data.write_bytes(b'hello')
        options = base / 'o.json'
        options.write_text(json.dumps(['--attachment-name', '@evil.txt', '--attachment-mime-type', 'text/plain',
                                       '--attachment-description', '-@note', '--add-attachment', str(data)]))
        subprocess.run([MKVPROPEDIT, str(source), f'@{options}'], check=True, capture_output=True)
        scratch = base / 'scratch'
        scratch.mkdir()
        matroska_keep._restore_attachments(
            source, written, MKVPROPEDIT, scratch,
            lambda *command: subprocess.run(command, check=True, capture_output=True, text=True).stdout)
        found = json.loads(subprocess.run([MKVMERGE, '-J', str(written)], check=True, capture_output=True,
                                          text=True).stdout)['attachments']
        self.assertEqual([(a['file_name'], a['description'], a['content_type']) for a in found],
                         [('@evil.txt', '-@note', 'text/plain')])


import test_lossless


@unittest.skipUnless(test_lossless.X265 and test_lossless.FFPROBE, 'needs FFmpeg with x265')
class QpfilePathTests(unittest.TestCase):
    # Borrows the lossless run helpers; only the name of the working folder differs.
    source, encode, frames = (test_lossless.RunTests.source, test_lossless.RunTests.encode,
                              test_lossless.RunTests.frames)

    def test_a_folder_with_a_colon_quote_and_backslash_still_encodes_without_loss(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.source(folder, "it's: a \\ clip.mkv")
            plan, run = self.encode(folder, source, 33)
            expected = self.frames(source)[32:32 + len(plan['recompress'])]
            self.assertEqual(self.frames(run), expected)
            self.assertGreater(len(expected), 0)


class OldJobFolderTests(unittest.TestCase):
    def test_old_working_folders_are_named_and_never_deleted(self):
        import os
        import time
        with tempfile.TemporaryDirectory() as parent:
            old, new, other = (Path(parent, name) for name in ('.meedya-job-old1', '.meedya-job-new1', '.keepme'))
            for folder in (old, new, other):
                folder.mkdir()
                Path(folder, 'verified.mkv').write_bytes(b'x')
            then = time.time() - 25 * 3600
            os.utime(old, (then, then))
            os.utime(other, (then, then))
            lines = []
            found = worker.report_old_job_folders(parent, lines.append)
            self.assertEqual(found, [str(old)])
            self.assertEqual(lines, [f'Found an old working folder from an interrupted job: {old}. It may hold a '
                                     'verified copy; delete it yourself when you are sure.'])
            self.assertTrue(all(Path(folder, 'verified.mkv').exists() for folder in (old, new, other)))

    def test_the_job_checks_before_it_makes_its_own_folder(self):
        text = (ROOT / 'src' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertLess(text.index('report_old_job_folders(destination.parent, progress)'),
                        text.index("job_control.staging('.meedya-job-', destination.parent)"))


class CaptionBackslashTests(unittest.TestCase):
    MESSAGE = 'A file name with a backslash cannot be used for caption conversion.'

    def test_a_backslash_in_a_caption_path_gets_the_plain_message_before_any_tool_runs(self):
        from fractions import Fraction
        from unittest.mock import patch
        with patch('subprocess.run', side_effect=AssertionError('no tool may run')):
            with self.assertRaises(ValueError) as error:
                caption_tracks.encode_srt('/nonexistent', Path('a\\b.srt'), Path('/tmp'), Fraction(25))
            self.assertEqual(str(error.exception), self.MESSAGE)
            with self.assertRaises(ValueError) as error:
                embedded_captions.encode('/nonexistent', Path('v.mkv'), [Path('c\\d.srt')], Path('o.mkv'),
                                         Path('r.bin'), 'h264', Fraction(25), (708,), b'')
            self.assertEqual(str(error.exception), self.MESSAGE)


class JoinLanguageTests(unittest.TestCase):
    def test_both_spellings_of_one_language_make_the_same_signature(self):
        for first, second in (('fra', 'fre'), ('deu', 'ger'), ('nld', 'dut'), ('zho', 'chi')):
            tracks = [{'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
                      for code in (first, second)]
            with self.subTest(first=first):
                self.assertEqual(worker.join_track_signature(tracks[0]), worker.join_track_signature(tracks[1]))
        english, french = ({'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
                           for code in ('eng', 'fre'))
        self.assertNotEqual(worker.join_track_signature(english), worker.join_track_signature(french))


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and MKVMERGE, 'needs FFmpeg and MKVToolNix')
class FlacContinuityTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base)

    def audio_stream(self, path):
        return next(s for s in worker.probe(path)['streams'] if s['codec_type'] == 'audio')

    def test_flac_blocks_packed_by_mkvtoolnix_are_continuous(self):
        written = self.base / 'ff.mkv'
        packed = self.base / 'mm.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-f', 'lavfi',
                  '-i', 'aevalsrc=0.3*sin(2*PI*440*t):s=48000:d=4:c=stereo', '-c:v', 'libx264', '-c:a', 'flac', written)
        subprocess.run([MKVMERGE, '-q', '-o', str(packed), str(written)], check=True, capture_output=True)
        for path in (written, packed):
            with self.subTest(path=path.name):
                self.assertGreater(worker.verify_contiguous_audio(path, self.audio_stream(path)), 3.9)

    def test_a_real_hole_in_the_audio_is_still_refused(self):
        gap = self.base / 'gap.mka'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                  'aevalsrc=0.3*sin(2*PI*440*t):s=48000:d=4:c=stereo', '-af',
                  'asetpts=if(gte(N\\,100000)\\,PTS+4800\\,PTS)', '-c:a', 'flac', gap)
        with self.assertRaises(ValueError):
            worker.verify_contiguous_audio(gap, self.audio_stream(gap))


X265_HDR = ('open-gop=1:keyint=24:min-keyint=24:bframes=4:hdr10=1:repeat-headers=1:colorprim=bt2020:transfer=smpte2084:'
            'colormatrix=bt2020nc:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):'
            'max-cll=1000,400:log-level=error')


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx265'), 'needs FFmpeg with x265')
class UnstatedColourTests(unittest.TestCase):
    def test_an_mkv_that_does_not_state_its_colour_saves_as_mp4(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        source, output = base / 'hdr.mkv', base / 'hdr.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=25:duration=2',
                  '-c:v', 'libx265', '-pix_fmt', 'yuv420p10le', '-x265-params', X265_HDR, '-color_primaries', 'bt2020',
                  '-color_trc', 'smpte2084', '-colorspace', 'bt2020nc', source)
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', source, '-c', 'copy', output)
        before, after = worker.probe(source), worker.probe(output)
        # FFmpeg 9.0.x reports the transfer of this MKV as unknown. 9.1 reads it from the picture data instead
        # (7c2853dfc1, #362 group F): the file is the same, and the true value is the same one the MP4 then shows.
        self.assertIn(before['streams'][0].get('color_transfer'),
                      (None, 'unknown') + (('smpte2084',) if (media.ffmpeg_version() or (9, 0)) >= (9, 1) else ()))
        self.assertEqual(after['streams'][0].get('color_transfer'), 'smpte2084')
        # Only the colour fields are under test, so the unrelated flags and tags of this plain copy are made equal.
        after['streams'][0]['disposition'] = before['streams'][0]['disposition']
        after['streams'][0]['tags'] = before['streams'][0].get('tags', {})
        worker.verify_metadata(before, after)
        # A value that is not the video's own still fails.
        changed = json.loads(json.dumps(after))
        changed['streams'][0]['color_transfer'] = 'bt709'
        with self.assertRaisesRegex(RuntimeError, 'color transfer'):
            worker.verify_metadata(before, changed)


class KeepsAllRefusalsTests(unittest.TestCase):
    def movies(self, *streams):
        return [{'streams': list(streams), 'format': {'format_name': 'matroska,webm'}} for _ in range(2)]

    def keeps(self, movies, shape=False, destination='/x/out.mp4'):
        from unittest.mock import patch
        sources = [Path('a.mkv'), Path('b.mkv')]
        with patch.object(worker, 'join_loss_items', return_value=[]), \
                patch.object(worker, 'shape_only_differences', return_value=shape):
            return worker.join_formats_keeping_all({'destination': destination}, sources, movies, [])

    def test_a_format_that_refuses_a_shape_change_is_not_offered(self):
        video = {'index': 0, 'codec_type': 'video', 'codec_name': 'h264'}
        self.assertEqual(self.keeps(self.movies(video), shape=True), ['MOV'])
        self.assertEqual(self.keeps(self.movies(video), shape=False), ['MKV', 'MOV'])

    def test_picture_subtitles_are_not_kept_by_mp4_or_mov(self):
        video = {'index': 0, 'codec_type': 'video', 'codec_name': 'h264'}
        pgs = {'index': 1, 'codec_type': 'subtitle', 'codec_name': 'hdmv_pgs_subtitle'}
        self.assertEqual(self.keeps(self.movies(video, pgs), destination='/x/out.mkv'), [])
        self.assertEqual(self.keeps(self.movies(video, pgs)), ['MKV'])


class ForgedLineTests(unittest.TestCase):
    FAKE = 'MEEDYA_UNAGREED_LOSSES=[{"id":"chapters","kind":"chapters"}]'

    def printed(self, function, *arguments):
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            function(*arguments)
        return output.getvalue().splitlines()

    def test_hostile_text_in_a_progress_line_cannot_start_a_protocol_line(self):
        name = f'Channel\n{self.FAKE}\nMEEDYA_PROGRESS=1.0‮\x00end'
        lines = self.printed(worker.progress, f'Programme name: {name}')
        self.assertFalse([line for line in lines if line.startswith('MEEDYA_')], lines)
        self.assertTrue(any('\\x00' in line for line in lines))
        self.assertNotIn('‮', ''.join(lines))

    def test_the_stopped_job_line_carries_the_apps_token_when_one_was_given(self):
        error = worker.UnagreedLosses('x', ['chapters'])
        previous = worker.RUN_TOKEN
        self.addCleanup(setattr, worker, 'RUN_TOKEN', previous)
        for token, prefix in (('tok-123', 'MEEDYA_UNAGREED_LOSSES=tok-123:['), (None, 'MEEDYA_UNAGREED_LOSSES=[')):
            worker.RUN_TOKEN = token
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                worker.report_failure('Copying', error)
            self.assertTrue([line for line in out.getvalue().splitlines() if line.startswith(prefix)], token)

    def test_the_app_side_wires_the_token_through(self):
        app = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        notice = (ROOT / 'src' / 'LossNotice.swift').read_text(encoding='utf-8')
        self.assertIn('workerSettings["runToken"] = runToken', app)
        self.assertIn('LossNotice.parseUnagreed(line, token: runToken)', app)
        self.assertIn('static func parseUnagreed(_ line: String, token: String? = nil)', notice)


class SubtitleAcrossCutNamesTheClipTests(unittest.TestCase):
    def test_the_refusal_names_the_clip(self):
        video = [{'pts': Fraction(n, 25), 'dts': Fraction(n, 25), 'duration': Fraction(1, 25), 'key': n % 10 == 0,
                  'size': 100} for n in range(60)]
        subtitle = [{'pts': Fraction(7, 10), 'duration': Fraction(1, 5), 'key': True, 'size': 20}]
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'avg_frame_rate': '25/1'},
                             {'index': 1, 'codec_type': 'subtitle', 'codec_name': 'subrip'}], 'format': {}}
        with self.assertRaisesRegex(ValueError, r'^Holiday clip\.mkv: A subtitle is on screen across the cut'):
            worker.trim_join_clip(Path('Holiday clip.mkv'), movie, Fraction(1), None, Path('/nonexistent'),
                                  packets={0: video, 1: subtitle})


class AttachedFilesRefusalTests(unittest.TestCase):
    def test_a_clip_with_a_font_gets_a_plain_refusal(self):
        from unittest.mock import patch
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264'},
                             {'index': 1, 'codec_type': 'attachment', 'codec_name': 'ttf'}], 'format': {}}
        with patch.object(worker, 'join_probe', return_value=movie), patch.object(worker, 'picture_edits',
                                                                                  return_value=None), \
                patch.object(worker, 'uneven_edits', return_value=[]), patch.object(worker.library, 'refuse_apac'), \
                patch.object(worker, 'progress'):
            with self.assertRaisesRegex(ValueError, 'Clips with attached files .* cannot be joined yet; remove the '
                                                    'attachments or use one clip'):
                worker.read_join_inputs([Path('Show.mkv')])


class PcmQualityNoteTests(unittest.TestCase):
    def test_32_bit_sound_to_24_bit_pcm_is_not_called_lossless(self):
        wide = {'bits_per_raw_sample': '32'}
        target = {'codec_name': 'pcm_s24le'}
        self.assertEqual(worker.pcm_quality_note([[(wide, target)]]).split(' ')[0], 'Reduces')
        self.assertEqual(worker.pcm_quality_note([[({'bits_per_raw_sample': '24'}, target)]]), 'Loses no further quality.')
        self.assertEqual(worker.pcm_quality_note([[({}, target)]]), 'Loses no further quality.')
