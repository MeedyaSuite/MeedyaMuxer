# Carried covers an output cannot hold are converted and listed before the job; FLAC and OGG exports keep the cover (IL6).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. Real FFmpeg and FFprobe; the picture helper converts; Apple's reader checks an MP4."""
# hashlib computes SHA-256 so a cover can be compared with what Apple's reader sees.
import hashlib
# Path handles file locations portably.
from pathlib import Path
# subprocess runs ImageMagick to make a large noisy picture.
import subprocess
# sys lets us extend the import path.
import sys
# unittest is the standard test framework.
import unittest
# patch.dict temporarily changes the worker's approval table and restores it afterwards.
from unittest.mock import patch

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the tests folder importable for the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# JPEG header reader used to check the converted cover's width and height.
import chapter_pictures
# Builds the list of quality losses (here 'cover picture converted') the app asks the person to approve.
import loss_items
# Fixtures that make test pictures and compile the picture helper.
import picture_fixtures as pf
# The worker module under test (probing, remuxing, audio export).
import remux_helper as worker
# Shared base class that makes generated media files in a scratch folder, and the FFmpeg presence flag.
import test_container_faults as base
# Reads covers the way Apple's own code sees them, for an independent check.
from test_cover_limits import apple_covers

# Decorator that skips tests unless FFmpeg, ImageMagick and the Swift compiler are all available (each is needed by the fixtures).
NEEDED = unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')


# Protects the rule that a picture cover an MP4 or MOV cannot hold is converted to JPEG, but only after the person approved the loss
# and never silently. A failure means covers could be lost, converted without approval, or altered when they needed no change (IL6).
@NEEDED
class Conversions(base.GeneratedFileTests):
    # Runs once before the tests of this class.
    @classmethod
    def setUpClass(cls):
        # Compile the picture helper once so every test can use it.
        pf.helper()

    # Makes a test picture; size and colour are ImageMagick values. Returns its path.
    def picture(self, name, size='6000x4000', colour='rgb(200,60,20)'):
        # Delegate to the fixture module, writing into this test's scratch folder.
        return pf.make(name, size, colour, folder=self.folder)

    # Builds an MKV carrying each given picture as an attachment, with its MIME type and file name.
    def mkv(self, *pictures):
        """An MKV that carries each (file, mimetype, filename) as an attachment."""
        # Collect the extra FFmpeg arguments.
        arguments = []
        # Number each picture so the metadata applies to the right attachment stream.
        for number, (path, mime, filename) in enumerate(pictures):
            # Attach the file and set its mimetype and filename metadata (what makes it a cover candidate).
            arguments += ['-attach', path, f'-metadata:s:t:{number}', f'mimetype={mime}',
                          f'-metadata:s:t:{number}', f'filename={filename}']
        # Make the source MKV from the shared video, sound and picture streams, with the sound encoded as AAC.
        return self.make('source.mkv', *base.VIDEO, *base.SOUND, *base.PICTURE, '-c:a', 'aac', *arguments)

    # Runs the worker's remux to an output with the given extension. approve=False models a person who has not yet agreed to losses.
    def remux(self, source, extension, approve=True):
        # Output path inside the scratch folder.
        output = self.folder / f'out{extension}'
        # Remove any earlier output so a leftover cannot fake success.
        output.unlink(missing_ok=True)
        # A confirm callback that always agrees, or None when not approved.
        confirm = (lambda names: True) if approve else None
        # Temporarily replace the worker's approval record; the original is restored when the block ends.
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': confirm, 'predicted': None, 'shown': False,
                                                 'named': False}):
            # Run the remux with a do-nothing progress callback.
            worker.remux(source, output, lambda _: None)
        # Return the output path for the caller to inspect.
        return output

    # Returns (codec, picture bytes) for each attached-picture stream of a file.
    def covers(self, path):
        # Keep only streams flagged as attached pictures (covers).
        streams = [s for s in worker.probe(path)['streams'] if s['disposition'].get('attached_pic')]
        # Pair each codec name with the picture's raw bytes.
        return [(s['codec_name'], worker.picture_bytes(path, s['index'])) for s in streams]

    # Scenario: an MKV with a GIF cover is remuxed to MP4 and MOV. Without approval the job must stop with an unagreed-loss error and write nothing;
    # with approval it writes a JPEG cover limited to 5000 pixels on the long side. Failure means silent conversion or no limit.
    def test_a_gif_cover_is_converted_for_mp4_and_mov_after_approval_and_not_before(self):
        # MKV with one GIF cover.
        source = self.mkv((self.picture('c.gif'), 'image/gif', 'cover.gif'))
        # The cover starts as a GIF.
        self.assertEqual([c['codec_name'] for c in worker.probe(source)['streams'] if c['disposition'].get('attached_pic')], ['gif'])
        # Try both containers that cannot hold a GIF cover.
        for extension in ('.mp4', '.mov'):
            # Report which extension failed if a check fails.
            with self.subTest(extension=extension):
                # Without approval the remux must raise UnagreedLosses.
                with self.assertRaises(worker.UnagreedLosses) as caught:
                    # Run the remux with approval withheld.
                    self.remux(source, extension, approve=False)
                # The error must name the conversion, track and formats.
                self.assertIn('cover picture converted: the cover picture on track 3 is converted from GIF to JPEG',
                              str(caught.exception))
                # Nothing may be written when the job is refused.
                self.assertFalse((self.folder / f'out{extension}').exists())
                # Now run with approval.
                output = self.remux(source, extension)
                # Unpack the single cover as (codec, data); fails if there is not exactly one.
                (codec, data), = self.covers(output)
                # The converted cover must be JPEG video, which ffprobe names mjpeg.
                self.assertEqual(codec, 'mjpeg')
                # Read the JPEG's size.
                info = chapter_pictures.jpeg_info(data)
                # 6000 x 4000 becomes 5000 x 3333, keeping the shape.
                self.assertEqual((info['width'], info['height']), (5000, 3333))

    # Scenario: the prediction made before the job names the same item the job later asks about. Failure means approving the list would not match the job, so the job would refuse or ask twice.
    def test_the_prediction_names_the_same_item_the_job_asks_about(self):
        # MKV with a GIF cover.
        source = self.mkv((self.picture('c.gif'), 'image/gif', 'cover.gif'))
        # Ask for predicted conversions for three output formats.
        predicted = worker.predicted_cover_conversions(source, {'MP4': None, 'MOV': None, 'MKV': None})
        # Only MOV and MP4 need conversion; MKV keeps the GIF.
        self.assertEqual(sorted(predicted), ['MOV', 'MP4'])
        # The text states the size change.
        self.assertIn('(6000 x 4000 to at most 5000 x 3333)', predicted['MP4'][0])
        # Turn the sentence into a loss item the app displays.
        item = loss_items.make_item(predicted['MP4'][0], container='MP4')
        # Its kind, severity and label must match what the app shows.
        self.assertEqual((item['kind'], item['severity'], item['detail']), ('cover-converted', 'cosmetic', 'Cover picture converted'))
        # The approved names are the ones the prediction produced.
        approved = {loss_items.predicted_name(phrase) for phrase in predicted['MP4']}
        # Output path for the approved run.
        output = self.folder / 'approved.mp4'
        # Pretend everything predicted was already approved and shown to the person.
        with patch.dict(worker.detail_approval, {'accepted': approved, 'confirm': None, 'predicted': None, 'shown': True,
                                                 'named': False}):
            # Remux; it must not raise because the approval matches.
            worker.remux(source, output, lambda _: None)
        # The output file was written.
        self.assertTrue(output.is_file())
        # the loss kind of the offered list also reaches the app
        # Same loss kind also appears in the list sent to the app.
        fields = worker.loss_fields(source, {'MP4': None, 'MKV': None})
        # Look for a cover-converted item under MP4.
        self.assertTrue(any(i['kind'] == 'cover-converted' for i in fields['lossItems'].get('MP4', [])))

    # Scenario: a WebP picture attachment. Failure means a modern image format would be dropped from MP4 or not readable by Apple's reader.
    def test_a_webp_attachment_is_carried_as_a_converted_cover_to_mp4(self):
        # MKV with a 3000x2000 WebP cover.
        source = self.mkv((self.picture('c.webp', '3000x2000'), 'image/webp', 'cover.webp'))
        # The WebP is stored as an attachment stream, not a picture stream.
        self.assertEqual([s['codec_type'] for s in worker.probe(source)['streams']][-1], 'attachment')
        # Remux to MP4 with approval.
        output = self.remux(source, '.mp4')
        # One cover must exist in the output.
        (codec, data), = self.covers(output)
        # It is JPEG.
        self.assertEqual(codec, 'mjpeg')
        # It keeps its width (3000), so it was not shrunk needlessly.
        self.assertEqual((chapter_pictures.jpeg_info(data)['width']), 3000)
        # Apple's reader must see the same bytes (same length and SHA-256).
        self.assertIn((len(data), hashlib.sha256(data).hexdigest()), apple_covers(output))

    # Scenario: JPEG and PNG covers are already supported by MP4. Failure means they are re-encoded (quality loss) or an approval is asked needlessly.
    def test_covers_already_jpeg_or_png_are_copied_byte_for_byte_with_no_item(self):
        # Make a JPEG and a PNG picture.
        jpeg, png = self.picture('c.jpg', '800x600'), self.picture('c.png', '400x400')
        # MKV carrying both.
        source = self.mkv((jpeg, 'image/jpeg', 'cover.jpg'), (png, 'image/png', 'small_cover.png'))
        # No conversion is predicted.
        self.assertEqual(worker.predicted_cover_conversions(source, {'MP4': None, 'MOV': None, 'MKV': None}), {})
        # Remux without approval; it must succeed because no loss exists.
        output = self.remux(source, '.mp4', approve=False)
        # The output covers are identical to the input files.
        self.assertEqual([data for _, data in self.covers(output)], [jpeg.read_bytes(), png.read_bytes()])

    # Scenario: MKV can hold any picture, so a GIF stays a GIF. Failure means a lossless carry-over was converted.
    def test_an_mkv_output_keeps_a_carried_cover_as_it_is(self):
        # A small GIF.
        gif = self.picture('c.gif', '300x200')
        # MKV with that cover.
        source = self.mkv((gif, 'image/gif', 'cover.gif'))
        # Remux to MKV without approval; no item is needed.
        output = self.remux(source, '.mkv', approve=False)
        # The cover is still a GIF.
        self.assertEqual([codec for codec, _ in self.covers(output)], ['gif'])   # still a GIF; no item, no approval


# Protects audio-only exports (FLAC and OGG): covers are kept, GIFs are converted with approval and an OGG cover is kept under 1 MB.
# Failure means album art could be lost or oversized.
@NEEDED
class AudioExports(base.GeneratedFileTests):
    # Runs once before the tests of this class.
    @classmethod
    def setUpClass(cls):
        # Compile the picture helper once.
        pf.helper()

    # Makes an MKV audio source with one attached picture. codec is the audio codec.
    def source(self, picture, mime, filename, codec='flac'):
        # Audio options; for FLAC the test also passes '-strict -2' (reason not recorded).
        extra = ['-c:a', codec] + (['-strict', '-2'] if codec == 'flac' else [])
        # Generate two seconds of a sine tone and attach the picture with MIME type and file name.
        return self.make('album.mkv', '-f', 'lavfi', '-i', 'sine=d=2:r=48000', *extra, '-attach', picture,
                         '-metadata:s:t:0', f'mimetype={mime}', '-metadata:s:t:0', f'filename={filename}')

    # Exports the source to FLAC or OGG. approve=False models no agreement to losses.
    def export(self, source, extension, approve=True):
        # Output path in the scratch folder.
        output = self.folder / f'album{extension}'
        # Remove any leftover from an earlier run.
        output.unlink(missing_ok=True)
        # Replace the worker's approval record for the duration of the call; confirm agrees or is None.
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': (lambda names: True) if approve else None,
                                                 'predicted': None, 'shown': False, 'named': False}):
            # Run the real export with a do-nothing progress callback.
            worker.export_audio(source, output, lambda _: None)
        # Return the output path.
        return output

    # Returns (codec, bytes) of every attached picture in the file.
    def pictures(self, path):
        # For each picture stream, pair its codec with its raw bytes.
        return [(s['codec_name'], worker.picture_bytes(path, s['index'])) for s in worker.probe(path)['streams']
                if s['disposition'].get('attached_pic')]

    # Scenario: FLAC accepts JPEG and PNG pictures. Failure means they are altered or lost on export.
    def test_flac_keeps_a_jpeg_and_a_png_cover_as_they_are(self):
        # Try both file types.
        for name in ('c.jpg', 'c.png'):
            # Label failures by file name.
            with self.subTest(name):
                # Make a 600x600 picture.
                picture = pf.make(name, '600x600', folder=self.folder)
                # Pick the matching MIME type.
                mime = 'image/jpeg' if name.endswith('jpg') else 'image/png'
                # Export to FLAC without approval; it must succeed.
                output = self.export(self.source(picture, mime, 'cover' + picture.suffix), '.flac', approve=False)
                # Unpack the single picture.
                (_, data), = self.pictures(output)
                # It is byte-for-byte the original file.
                self.assertEqual(data, picture.read_bytes())

    # Scenario: OGG stores the cover as a comment, which ffprobe reads back as a picture. Failure means the cover is lost or changed.
    def test_ogg_keeps_the_cover_as_a_comment_that_ffprobe_reads_back_as_a_picture(self):
        # A JPEG cover.
        picture = pf.make('c.jpg', '700x700', folder=self.folder)
        # Export to OGG without approval.
        output = self.export(self.source(picture, 'image/jpeg', 'cover.jpg'), '.ogg', approve=False)
        # Unpack the single picture.
        (codec, data), = self.pictures(output)
        # It is JPEG and identical to the input.
        self.assertEqual((codec, data), ('mjpeg', picture.read_bytes()))

    # Scenario: a GIF cover cannot go in FLAC or OGG; it is converted only after approval. Failure means silent conversion or none.
    def test_a_gif_cover_is_converted_for_flac_and_ogg_and_needs_approval(self):
        # A 900x600 GIF.
        gif = pf.make('c.gif', '900x600', folder=self.folder)
        # Audio source with that cover.
        source = self.source(gif, 'image/gif', 'cover.gif')
        # Both formats must behave alike.
        for extension in ('.flac', '.ogg'):
            # Label failures by extension.
            with self.subTest(extension=extension):
                # Without approval the export must refuse.
                with self.assertRaises(worker.UnagreedLosses):
                    # Export with approval withheld.
                    self.export(source, extension, approve=False)
                # Nothing may be written.
                self.assertFalse((self.folder / f'album{extension}').exists())
                # Now export with approval.
                output = self.export(source, extension)
                # Unpack the single picture.
                (codec, data), = self.pictures(output)
                # It is JPEG: mjpeg and the JPEG start-of-image bytes FF D8 FF.
                self.assertEqual((codec, data[:3]), ('mjpeg', b'\xff\xd8\xff'))
                # The picture kept its 900 pixel width.
                self.assertEqual(chapter_pictures.jpeg_info(data)['width'], 900)

    # Scenario: an OGG cover over 1 MB is converted smaller. Failure means a cover too large for an OGG comment is written or the job fails.
    def test_an_ogg_cover_over_1_mb_is_converted_smaller(self):
        # Path of a noisy PNG, which compresses badly.
        noise = self.folder / 'noise.png'
        # Make a 1200x1200 random-noise PNG with ImageMagick; check=True raises if it fails.
        subprocess.run(['magick', '-size', '1200x1200', 'xc:gray50', '+noise', 'Random', str(noise)], check=True)
        # Confirm the fixture really is over 1 MB.
        self.assertGreater(noise.stat().st_size, 1_000_000)
        # Audio source with that cover.
        source = self.source(noise, 'image/png', 'cover.png')
        # Export needs approval first.
        with self.assertRaises(worker.UnagreedLosses):
            # Run without approval.
            self.export(source, '.ogg', approve=False)
        # Export with approval.
        output = self.export(source, '.ogg')
        # Unpack the single picture.
        (_, data), = self.pictures(output)
        # The stored picture is 1 MB or smaller.
        self.assertLessEqual(len(data), 1_000_000)

    # Scenario: an MP3 export of a source with a JPEG cover. MP3 holds the picture as it is, so it must come out byte for byte, with no approval (#557).
    def test_mp3_keeps_a_jpeg_cover_as_it_is(self):
        # A JPEG cover.
        picture = pf.make('c.jpg', '500x500', folder=self.folder)
        # An MP3 audio source with that cover attached.
        source = self.source(picture, 'image/jpeg', 'cover.jpg', codec='libmp3lame')
        # Export to MP3 without approval; it must succeed because nothing is lost.
        output = self.export(source, '.mp3', approve=False)
        # Unpack the single picture.
        (codec, data), = self.pictures(output)
        # It is the same JPEG, unchanged.
        self.assertEqual((codec, data), ('mjpeg', picture.read_bytes()))

    # Scenario: FLAC and OGG can hold covers, so the plan must not list 'cover art' as left out. Failure means a false warning is shown.
    def test_the_cover_art_left_out_line_is_gone_for_flac_and_ogg(self):
        # A small JPEG.
        picture = pf.make('c.jpg', '300x300', folder=self.folder)
        # Probe the source file.
        movie = worker.probe(self.source(picture, 'image/jpeg', 'cover.jpg'))
        # Check both formats.
        for extension in ('.flac', '.ogg'):
            # Ask the planner what it keeps and leaves out.
            _, left_out = worker.audio_export.plan(movie, extension)
            # 'cover art' must not be in the left-out list.
            self.assertNotIn('cover art', left_out)


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
