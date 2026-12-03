# Review fixes for the picture rules: MKV and posters, carried covers that cannot be read, M4A covers, and the small items.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. Every test here failed on the code as it was before these fixes (measured against a scratch copy of
the old source) and passes now. Real FFmpeg and FFprobe; the picture helper is built from src/image_prepare.swift into a scratch
folder. No app is launched."""
import base64
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_export
import chapter_files
import image_rules as rules
import picture_fixtures as pf
import remux_helper as worker
import test_container_faults as base
from test_svg_security_review import grey_png

NEEDED = unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
SRC = Path(__file__).resolve().parents[1] / 'src'
APPROVE = {'accepted': set(), 'confirm': lambda names: True, 'predicted': None, 'shown': False, 'named': False}
REFUSE = dict(APPROVE, confirm=None)


@NEEDED
class Posters(base.GeneratedFileTests):
    """A poster beside an MKV is a sidecar file: it is never embedded, so it is neither read as a cover nor judged as one."""

    @classmethod
    def setUpClass(cls):
        pf.helper()

    def package(self, extension, poster_name, poster_bytes):
        folder = self.folder / extension[1:]
        (folder / 'in').mkdir(parents=True)
        source = folder / 'in' / f'Movie (2020){extension}'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-f', 'lavfi', '-i', 'testsrc=s=160x90:d=2:r=24', '-f', 'lavfi',
                        '-i', 'sine=d=2', '-c:v', 'libx264', '-c:a', 'aac', '-shortest', str(source)], check=True)
        (source.parent / poster_name).write_bytes(poster_bytes)
        out = folder / 'out'
        out.mkdir()
        job = {'source': str(source), 'destination': str(out / source.name), 'subtitles': False, 'aac': False,
               'audio_changes': False, 'titles': [], 'package': True}
        with patch('sys.stdout', new_callable=io.StringIO) as printed, \
                patch.dict(os.environ, {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                patch.object(worker, 'check_dependencies', return_value=True):
            worker.run_native_job(job, batch=True)
        return out, printed.getvalue()

    def test_an_mkv_beside_a_poster_that_is_really_a_tiff_is_packaged_and_the_poster_is_copied_as_it_is(self):
        tiff = pf.make('poster.tiff', '64x48', 'rgb(10,20,200)', folder=self.folder).read_bytes()
        out, printed = self.package('.mkv', 'poster.jpg', tiff)
        self.assertTrue((out / 'Movie (2020).mkv').is_file())
        self.assertEqual((out / 'Movie (2020)-poster.jpg').read_bytes(), tiff)
        self.assertNotIn('Cover picture:', printed)

    def test_an_mkv_beside_a_big_png_poster_prints_no_cover_conversion_and_copies_it_as_it_is(self):
        big = pf.make('big.png', '6000x4000', 'rgb(10,200,20)', folder=self.folder).read_bytes()
        out, printed = self.package('.mkv', 'poster.png', big)
        self.assertEqual((out / 'Movie (2020)-poster.png').read_bytes(), big)
        self.assertNotIn('Cover picture:', printed)

    def test_an_mp4_beside_a_big_png_poster_still_converts_the_cover_and_says_so(self):
        big = pf.make('big.png', '6000x4000', 'rgb(10,200,20)', folder=self.folder).read_bytes()
        out, printed = self.package('.mp4', 'poster.png', big)
        self.assertIn('Cover picture: Converted', printed)
        self.assertEqual((out / 'Movie (2020)-poster.png').read_bytes(), big)


class QueueInspectLaunch(unittest.TestCase):
    def test_the_queue_inspection_worker_receives_the_picture_settings(self):
        text = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        launch = text[text.index('"--queue-inspect"'):]
        launch = launch[:launch.index('worker.environment = environment')]
        self.assertIn('pictureEnvironment', launch)
        self.assertIn('PictureSettings.environment', text[text.rindex('Task {', 0, text.index('"--queue-inspect"')):])


@NEEDED
class AudioCovers(base.GeneratedFileTests):
    @classmethod
    def setUpClass(cls):
        pf.helper()
        cls.gif = pf.make('real.gif', '300x200', 'rgb(1,2,3)').read_bytes()

    def source(self, picture_bytes, mime, filename, codec='flac'):
        picture = self.folder / 'attached.bin'
        picture.write_bytes(picture_bytes)
        extra = ['-c:a', codec] + (['-strict', '-2'] if codec == 'flac' else [])
        return self.make('album.mkv', '-f', 'lavfi', '-i', 'sine=d=2:r=48000', *extra, '-attach', picture,
                         '-metadata:s:t:0', f'mimetype={mime}', '-metadata:s:t:0', f'filename={filename}')

    def export(self, source, extension, approve=True, lines=None):
        output = self.folder / f'album{extension}'
        output.unlink(missing_ok=True)
        lines = [] if lines is None else lines
        with patch.dict(worker.detail_approval, APPROVE if approve else REFUSE):
            worker.export_audio(source, output, lines.append)
        return output

    def pictures(self, path):
        return [(s['codec_name'], worker.picture_bytes(path, s['index'])) for s in worker.probe(path)['streams']
                if s['disposition'].get('attached_pic')]

    # ---- 7. a carried cover that cannot be read is left out and listed; it does not stop the export
    def test_an_unreadable_carried_cover_is_left_out_of_a_flac_ogg_or_m4a_export_and_listed(self):
        for extension, codec in (('.flac', 'flac'), ('.ogg', 'flac'), ('.m4a', 'aac')):
            with self.subTest(extension=extension):
                for kind, junk in (('empty frame', b'GIF89a' + bytes(30)), ('cut short', self.gif[:60])):
                    with self.subTest(kind=kind):
                        source = self.source(junk, 'image/gif', 'cover.gif', codec)
                        self.assertEqual(len([s for s in worker.probe(source)['streams'] if s['disposition'].get('attached_pic')]), 1)
                        lines = []
                        output = self.export(source, extension, approve=False, lines=lines)
                        self.assertEqual(self.pictures(output), [])
                        said = ' '.join(lines)
                        self.assertIn('the cover picture on track 2 (it could not be read)', said)
                        self.assertNotIn('choose it again', said.lower())

    def test_the_lists_before_the_job_say_the_same(self):
        source = self.source(self.gif[:60], 'image/gif', 'cover.gif', 'flac')
        movie = worker.probe(source)
        errors, left_out = worker.audio_format_choices(movie, source)
        for container in ('FLAC', 'OGG'):
            self.assertIn('the cover picture on track 2 (it could not be read)', left_out[container])
        self.assertEqual(worker.predicted_cover_conversions(source, {'FLAC': {}, 'OGG': {}, 'M4A': {}}), {})

    def test_a_readable_cover_is_not_listed_as_unreadable(self):
        gif = pf.make('c.gif', '200x100', folder=self.folder).read_bytes()
        source = self.source(gif, 'image/gif', 'cover.gif', 'flac')
        _, left_out = worker.audio_format_choices(worker.probe(source), source)
        self.assertEqual([x for x in left_out['FLAC'] if 'could not be read' in x], [])

    # ---- 8. an M4A export with a GIF cover is converted after approval, never a raw FFmpeg error
    def test_a_gif_cover_is_converted_for_m4a_after_approval_and_the_prediction_names_the_same_item(self):
        gif = pf.make('c.gif', '300x200', folder=self.folder).read_bytes()
        source = self.source(gif, 'image/gif', 'cover.gif', 'aac')
        predicted = worker.predicted_cover_conversions(source, {'M4A': {}})
        self.assertIn('converted from GIF to JPEG, because M4A files hold JPEG, PNG and BMP cover pictures', predicted['M4A'][0])
        with self.assertRaises(worker.UnagreedLosses) as caught:
            self.export(source, '.m4a', approve=False)
        self.assertIn(predicted['M4A'][0].split(' (')[0], str(caught.exception))
        self.assertFalse((self.folder / 'album.m4a').exists())
        output = self.export(source, '.m4a')
        (codec, data), = self.pictures(output)
        self.assertEqual((codec, data[:3]), ('mjpeg', b'\xff\xd8\xff'))

    def test_a_png_and_a_jpeg_cover_stay_as_they_are_in_m4a(self):
        for name in ('c.png', 'c.jpg'):
            with self.subTest(name):
                picture = pf.make(name, '300x200', folder=self.folder)
                mime = 'image/png' if name.endswith('png') else 'image/jpeg'
                source = self.source(picture.read_bytes(), mime, 'cover' + picture.suffix, 'aac')
                self.assertEqual(worker.predicted_cover_conversions(source, {'M4A': {}}), {})
                output = self.export(source, '.m4a', approve=False)
                (_, data), = self.pictures(output)
                self.assertEqual(data, picture.read_bytes())

    # ---- 9. small items
    def test_an_ogg_cover_over_the_limit_says_an_ogg_file(self):
        noise = self.folder / 'noise.png'
        subprocess.run(['magick', '-size', '1200x1200', 'xc:gray50', '+noise', 'Random', str(noise)], check=True)
        source = self.source(noise.read_bytes(), 'image/png', 'cover.png', 'flac')
        predicted = worker.predicted_cover_conversions(source, {'OGG': {}})
        self.assertIn('because an OGG file holds a cover picture of at most 1 MB', predicted['OGG'][0])
        self.assertNotIn('a OGG', predicted['OGG'][0])

    def test_an_ogg_cover_keeps_the_picture_type_the_source_gave_it(self):
        picture = pf.make('back.jpg', '200x200', folder=self.folder)
        tone = self.make('tone.flac', '-f', 'lavfi', '-i', 'sine=d=2:r=48000', '-c:a', 'flac')
        flac = self.make('back.flac', '-i', tone, '-i', picture, '-map', '0', '-map', '1', '-c', 'copy', '-disposition:v',
                         'attached_pic', '-metadata:s:v', 'comment=Cover (back)')
        original = [s for s in worker.probe(flac)['streams'] if s['disposition'].get('attached_pic')][0]
        self.assertEqual(audio_export.picture_type(original), 4)
        output = self.export(flac, '.ogg', approve=False)
        written = [s for s in worker.probe(output)['streams'] if s['disposition'].get('attached_pic')][0]
        self.assertEqual(written['tags'].get('comment'), 'Cover (back)')

    def test_the_picture_block_names_its_type(self):
        block = audio_export.flac_picture_block(b'x', 1, 1, 'image/jpeg', 6)
        self.assertEqual(int.from_bytes(block[:4], 'big'), 6)
        self.assertEqual(int.from_bytes(audio_export.flac_picture_block(b'x', 1, 1, 'image/jpeg')[:4], 'big'), 3)
        self.assertEqual(audio_export.picture_type({'tags': {'comment': 'Media (e.g. label side of CD)'}}), 6)
        self.assertEqual(audio_export.picture_type({'tags': {}}), 3)
        self.assertEqual(audio_export.picture_type({'tags': {'comment': 'something else'}}), 3)


class SmallItems(unittest.TestCase):
    def test_the_size_the_helper_reports_must_match_the_file_it_wrote(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'p.png'
        path.write_bytes(grey_png(10))

        def helper(request):
            if request['command'] == 'formats':
                return {'read': ['public.png', 'public.jpeg'], 'svg': True}
            if request['command'] == 'inspect':
                return {'type': 'public.png', 'width': 10, 'height': 10, 'frames': 1}
            Path(request['out']).write_bytes(b'\xff\xd8\xff\xd9')
            return {'width': 10, 'height': 10, 'sha256': '0' * 64}
        with patch.object(rules, '_call', side_effect=helper), patch.object(rules, '_FORMATS', {}):
            with self.assertRaises(rules.PictureRefused):
                rules.prepare(path, 'chapter')

            def honest(request):
                reply = helper(request)
                if request['command'] == 'prepare':
                    import hashlib
                    reply['sha256'] = hashlib.sha256(Path(request['out']).read_bytes()).hexdigest()
                return reply
            with patch.object(rules, '_call', side_effect=honest):
                self.assertEqual(rules.prepare(path, 'chapter')['data'], b'\xff\xd8\xff\xd9')

    def test_an_empty_file_is_a_damaged_picture_not_an_unknown_kind(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'empty.png'
        path.write_bytes(b'')
        for call in (lambda: rules.sniff(path), lambda: rules.read_header(path)):
            with self.assertRaises(rules.PictureRefused) as caught:
                call()
            self.assertEqual(str(caught.exception), rules.DAMAGED)

    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    def test_bytes_after_the_end_of_a_jpeg_cover_are_not_kept(self):
        jpeg = pf.make('c.jpg', '200x100').read_bytes()
        end = rules.jpeg_end(jpeg)
        self.assertEqual(end, len(jpeg))
        kept, lines = rules.front_cover(jpeg + b'HIDDEN-TRAILING-DATA' * 50)
        self.assertEqual(kept, jpeg)
        self.assertIn('Bytes stored after the end of the picture were not kept.', lines)
        clean, lines = rules.front_cover(jpeg)
        self.assertEqual(clean, jpeg)
        self.assertEqual(lines, [])

    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    def test_the_end_is_found_by_reading_the_parts_not_by_searching_for_the_marker(self):
        jpeg = pf.make('p.jpg', '300x300', 'rgb(200,30,30)', '+noise', 'Random', '-interlace', 'Plane').read_bytes()
        self.assertEqual(rules.jpeg_end(jpeg + b'\xff\xd9\xff\xd9'), len(jpeg))
        self.assertIsNone(rules.jpeg_end(jpeg[:-2]))

    def test_chapter_pictures_that_cannot_be_read_from_the_source_are_reported_as_not_carried(self):
        lines = []
        with patch.object(chapter_files, 'read_mp4', side_effect=ValueError('damaged')):
            worker._carry_chapter_pictures(Path('/nonexistent.m4a'), Path('/nonexistent-out.m4a'), lines.append, '/nonexistent')
        self.assertEqual(len(lines), 1)
        self.assertIn('could not be read', lines[0])
        self.assertIn('not carried', lines[0])

    def test_the_check_says_when_it_does_not_try_every_frame(self):
        count = chapter_files.PREDICT_LIMIT + 1
        document = {'editions': [{'uid': 1, 'names': [], 'extra': [], 'chapters': [
            {'start': n * 1_000_000_000, 'names': [{'name': f'C{n}', 'language': 'eng'}], 'children': [], 'extra': [],
             'enabled': True, 'hidden': False, 'uid': n + 1, 'end': None} for n in range(count)]}]}
        job = {'automaticPictures': True, 'source': '/nonexistent.mp4', 'pictureFolder': ''}
        with patch('chapter_pictures.automatic_unavailable', return_value=''):
            _, notes = chapter_files._picture_checks(job, document, 'mp4', {'hasVideo': True}, [], [], None)
        self.assertTrue(any('does not try every frame' in note for note in notes), notes)
        fewer = {'editions': [{**document['editions'][0], 'chapters': document['editions'][0]['chapters'][:3]}]}
        with patch('chapter_pictures.automatic_unavailable', return_value=''), \
                patch.object(chapter_files, '_predict_automatic', return_value=[]):
            _, notes = chapter_files._picture_checks(job, fewer, 'mp4', {'hasVideo': True}, [], [], None)
        self.assertFalse(any('does not try every frame' in note for note in notes), notes)


if __name__ == '__main__':
    unittest.main()
