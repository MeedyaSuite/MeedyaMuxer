# Carried covers an output cannot hold are converted and listed before the job; FLAC and OGG exports keep the cover (IL6).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. Real FFmpeg and FFprobe; the picture helper converts; Apple's reader checks an MP4."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_pictures
import loss_items
import picture_fixtures as pf
import remux_helper as worker
import test_container_faults as base
from test_cover_limits import apple_covers

NEEDED = unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')


@NEEDED
class Conversions(base.GeneratedFileTests):
    @classmethod
    def setUpClass(cls):
        pf.helper()

    def picture(self, name, size='6000x4000', colour='rgb(200,60,20)'):
        return pf.make(name, size, colour, folder=self.folder)

    def mkv(self, *pictures):
        """An MKV that carries each (file, mimetype, filename) as an attachment."""
        arguments = []
        for number, (path, mime, filename) in enumerate(pictures):
            arguments += ['-attach', path, f'-metadata:s:t:{number}', f'mimetype={mime}',
                          f'-metadata:s:t:{number}', f'filename={filename}']
        return self.make('source.mkv', *base.VIDEO, *base.SOUND, *base.PICTURE, '-c:a', 'aac', *arguments)

    def remux(self, source, extension, approve=True):
        output = self.folder / f'out{extension}'
        output.unlink(missing_ok=True)
        confirm = (lambda names: True) if approve else None
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': confirm, 'predicted': None, 'shown': False,
                                                 'named': False}):
            worker.remux(source, output, lambda _: None)
        return output

    def covers(self, path):
        streams = [s for s in worker.probe(path)['streams'] if s['disposition'].get('attached_pic')]
        return [(s['codec_name'], worker.picture_bytes(path, s['index'])) for s in streams]

    def test_a_gif_cover_is_converted_for_mp4_and_mov_after_approval_and_not_before(self):
        source = self.mkv((self.picture('c.gif'), 'image/gif', 'cover.gif'))
        self.assertEqual([c['codec_name'] for c in worker.probe(source)['streams'] if c['disposition'].get('attached_pic')], ['gif'])
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                with self.assertRaises(worker.UnagreedLosses) as caught:
                    self.remux(source, extension, approve=False)
                self.assertIn('cover picture converted: the cover picture on track 3 is converted from GIF to JPEG',
                              str(caught.exception))
                self.assertFalse((self.folder / f'out{extension}').exists())
                output = self.remux(source, extension)
                (codec, data), = self.covers(output)
                self.assertEqual(codec, 'mjpeg')
                info = chapter_pictures.jpeg_info(data)
                self.assertEqual((info['width'], info['height']), (5000, 3333))

    def test_the_prediction_names_the_same_item_the_job_asks_about(self):
        source = self.mkv((self.picture('c.gif'), 'image/gif', 'cover.gif'))
        predicted = worker.predicted_cover_conversions(source, {'MP4': None, 'MOV': None, 'MKV': None})
        self.assertEqual(sorted(predicted), ['MOV', 'MP4'])
        self.assertIn('(6000 x 4000 to 5000 x 3333)', predicted['MP4'][0])
        item = loss_items.make_item(predicted['MP4'][0], container='MP4')
        self.assertEqual((item['kind'], item['severity'], item['detail']), ('cover-converted', 'cosmetic', 'Cover picture converted'))
        approved = {loss_items.predicted_name(phrase) for phrase in predicted['MP4']}
        output = self.folder / 'approved.mp4'
        with patch.dict(worker.detail_approval, {'accepted': approved, 'confirm': None, 'predicted': None, 'shown': True,
                                                 'named': False}):
            worker.remux(source, output, lambda _: None)
        self.assertTrue(output.is_file())
        # the loss kind of the offered list also reaches the app
        fields = worker.loss_fields(source, {'MP4': None, 'MKV': None})
        self.assertTrue(any(i['kind'] == 'cover-converted' for i in fields['lossItems'].get('MP4', [])))

    def test_a_webp_attachment_is_carried_as_a_converted_cover_to_mp4(self):
        source = self.mkv((self.picture('c.webp', '3000x2000'), 'image/webp', 'cover.webp'))
        self.assertEqual([s['codec_type'] for s in worker.probe(source)['streams']][-1], 'attachment')
        output = self.remux(source, '.mp4')
        (codec, data), = self.covers(output)
        self.assertEqual(codec, 'mjpeg')
        self.assertEqual((chapter_pictures.jpeg_info(data)['width']), 3000)
        self.assertIn((len(data), hashlib.sha256(data).hexdigest()), apple_covers(output))

    def test_covers_already_jpeg_or_png_are_copied_byte_for_byte_with_no_item(self):
        jpeg, png = self.picture('c.jpg', '800x600'), self.picture('c.png', '400x400')
        source = self.mkv((jpeg, 'image/jpeg', 'cover.jpg'), (png, 'image/png', 'small_cover.png'))
        self.assertEqual(worker.predicted_cover_conversions(source, {'MP4': None, 'MOV': None, 'MKV': None}), {})
        output = self.remux(source, '.mp4', approve=False)
        self.assertEqual([data for _, data in self.covers(output)], [jpeg.read_bytes(), png.read_bytes()])

    def test_an_mkv_output_keeps_a_carried_cover_as_it_is(self):
        gif = self.picture('c.gif', '300x200')
        source = self.mkv((gif, 'image/gif', 'cover.gif'))
        output = self.remux(source, '.mkv', approve=False)
        self.assertEqual([codec for codec, _ in self.covers(output)], ['gif'])   # still a GIF; no item, no approval


@NEEDED
class AudioExports(base.GeneratedFileTests):
    @classmethod
    def setUpClass(cls):
        pf.helper()

    def source(self, picture, mime, filename, codec='flac'):
        extra = ['-c:a', codec] + (['-strict', '-2'] if codec == 'flac' else [])
        return self.make('album.mkv', '-f', 'lavfi', '-i', 'sine=d=2:r=48000', *extra, '-attach', picture,
                         '-metadata:s:t:0', f'mimetype={mime}', '-metadata:s:t:0', f'filename={filename}')

    def export(self, source, extension, approve=True):
        output = self.folder / f'album{extension}'
        output.unlink(missing_ok=True)
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': (lambda names: True) if approve else None,
                                                 'predicted': None, 'shown': False, 'named': False}):
            worker.export_audio(source, output, lambda _: None)
        return output

    def pictures(self, path):
        return [(s['codec_name'], worker.picture_bytes(path, s['index'])) for s in worker.probe(path)['streams']
                if s['disposition'].get('attached_pic')]

    def test_flac_keeps_a_jpeg_and_a_png_cover_as_they_are(self):
        for name in ('c.jpg', 'c.png'):
            with self.subTest(name):
                picture = pf.make(name, '600x600', folder=self.folder)
                mime = 'image/jpeg' if name.endswith('jpg') else 'image/png'
                output = self.export(self.source(picture, mime, 'cover' + picture.suffix), '.flac', approve=False)
                (_, data), = self.pictures(output)
                self.assertEqual(data, picture.read_bytes())

    def test_ogg_keeps_the_cover_as_a_comment_that_ffprobe_reads_back_as_a_picture(self):
        picture = pf.make('c.jpg', '700x700', folder=self.folder)
        output = self.export(self.source(picture, 'image/jpeg', 'cover.jpg'), '.ogg', approve=False)
        (codec, data), = self.pictures(output)
        self.assertEqual((codec, data), ('mjpeg', picture.read_bytes()))

    def test_a_gif_cover_is_converted_for_flac_and_ogg_and_needs_approval(self):
        gif = pf.make('c.gif', '900x600', folder=self.folder)
        source = self.source(gif, 'image/gif', 'cover.gif')
        for extension in ('.flac', '.ogg'):
            with self.subTest(extension=extension):
                with self.assertRaises(worker.UnagreedLosses):
                    self.export(source, extension, approve=False)
                self.assertFalse((self.folder / f'album{extension}').exists())
                output = self.export(source, extension)
                (codec, data), = self.pictures(output)
                self.assertEqual((codec, data[:3]), ('mjpeg', b'\xff\xd8\xff'))
                self.assertEqual(chapter_pictures.jpeg_info(data)['width'], 900)

    def test_an_ogg_cover_over_1_mb_is_converted_smaller(self):
        noise = self.folder / 'noise.png'
        subprocess.run(['magick', '-size', '1200x1200', 'xc:gray50', '+noise', 'Random', str(noise)], check=True)
        self.assertGreater(noise.stat().st_size, 1_000_000)
        source = self.source(noise, 'image/png', 'cover.png')
        with self.assertRaises(worker.UnagreedLosses):
            self.export(source, '.ogg', approve=False)
        output = self.export(source, '.ogg')
        (_, data), = self.pictures(output)
        self.assertLessEqual(len(data), 1_000_000)

    def test_the_cover_art_left_out_line_is_gone_for_flac_and_ogg(self):
        picture = pf.make('c.jpg', '300x300', folder=self.folder)
        movie = worker.probe(self.source(picture, 'image/jpeg', 'cover.jpg'))
        for extension in ('.flac', '.ogg'):
            _, left_out = worker.audio_export.plan(movie, extension)
            self.assertNotIn('cover art', left_out)


if __name__ == '__main__':
    unittest.main()
