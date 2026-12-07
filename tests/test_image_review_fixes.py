# Review fixes for the picture rules: MKV and posters, carried covers that cannot be read, M4A covers, and the small items.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. Every test here failed on the code as it was before these fixes (measured against a scratch copy of
the old source) and passes now. Real FFmpeg and FFprobe; the picture helper is built from src/image_prepare.swift into a scratch
folder. No app is launched."""
# NOTE: base64 and shutil are imported but never used in this file (dead imports); left alone because only comments may change.
# Standard library imports come first, one per line; base64 is not used.
import base64
# io gives StringIO, used to capture what the worker prints.
import io
# os gives os.environ, patched so each run gets its own HOME folder.
import os
# Path is the object-style file path used for every folder and file here.
from pathlib import Path
# shutil is not used (see the NOTE above).
import shutil
# subprocess runs the real ffmpeg and magick programs that build the test media.
import subprocess
# sys lets the next lines put the project folders at the front of the import search path.
import sys
# tempfile makes scratch folders so no test touches the user's real files.
import tempfile
# unittest is the standard test framework: TestCase classes, skip decorators and the runner.
import unittest
# patch replaces a function or value for the length of a with-block, then puts it back.
from unittest.mock import patch

# Put the project src folder first so 'import remux_helper' finds the code under test.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put the tests folder on the path too so the helper modules beside this file can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# audio_export writes FLAC, OGG and M4A files, including the cover picture block.
import audio_export
# chapter_files reads and writes chapter data and runs the pre-job picture checks.
import chapter_files
# image_rules holds the picture rules (what a readable cover is, how a picture is prepared); imported as 'rules'.
import image_rules as rules
# picture_fixtures builds real small pictures with ImageMagick and compiles the Swift picture helper.
import picture_fixtures as pf
# remux_helper is the worker program; imported as 'worker', the name the other tests use.
import remux_helper as worker
# test_container_faults supplies GeneratedFileTests, the base class with a scratch folder and real media files.
import test_container_faults as base
# grey_png builds a small valid PNG of a given size; reused from the SVG security tests.
from test_svg_security_review import grey_png

# NEEDED skips a test class when FFmpeg, ImageMagick or the Swift compiler is missing, because these tests use the real programs.
NEEDED = unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
# SRC is the project src folder, used where a test reads Swift source as text.
SRC = Path(__file__).resolve().parents[1] / 'src'
# APPROVE is the detail-approval state of a user who agrees to every loss or conversion that is listed.
APPROVE = {'accepted': set(), 'confirm': lambda names: True, 'predicted': None, 'shown': False, 'named': False}
# REFUSE is the same state with no way to confirm, so any unagreed loss must stop the job.
REFUSE = dict(APPROVE, confirm=None)


# Tests for posters (picture files placed beside a video). They protect the rule that a poster beside an MKV is only a sidecar copy:
# it is not embedded, so it is never read as a cover or judged as one. A failure here means a poster is altered or reported on wrongly.
@NEEDED
class Posters(base.GeneratedFileTests):
    """A poster beside an MKV is a sidecar file: it is never embedded, so it is neither read as a cover nor judged as one."""

    # Build the picture helper (a Swift program) once for the whole class; compiling it per test would be slow.
    @classmethod
    def setUpClass(cls):
        # Compile the helper into a scratch folder, or reuse it if it is already built.
        pf.helper()

    # Helper: make a 2 second test video with the given extension and a poster beside it, run the packaging job, and return the output folder and the text printed.
    def package(self, extension, poster_name, poster_bytes):
        # A sub-folder named after the extension without its dot (for example 'mkv') so MKV and MP4 runs do not collide.
        folder = self.folder / extension[1:]
        # Create the 'in' folder (and any parents) that holds the source video and its poster.
        (folder / 'in').mkdir(parents=True)
        # Name the source in the 'Title (Year)' style the packager expects for movies.
        source = folder / 'in' / f'Movie (2020){extension}'
        # Run real ffmpeg: a 160x90 test-pattern video plus a sine-wave audio track, encoded as H.264 and AAC, stopping at the shorter input.
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-f', 'lavfi', '-i', 'testsrc=s=160x90:d=2:r=24', '-f', 'lavfi',
                        '-i', 'sine=d=2', '-c:v', 'libx264', '-c:a', 'aac', '-shortest', str(source)], check=True)
        # Write the poster bytes beside the source under the name the test chose; the name may deliberately lie about the real format.
        (source.parent / poster_name).write_bytes(poster_bytes)
        # The output folder is where the packaged copy and the poster copy should land.
        out = folder / 'out'
        # Create the output folder so the worker has somewhere to write.
        out.mkdir()
        # Describe the job as the app would: package mode on, no subtitles, no AAC conversion, no audio changes, no title overrides.
        job = {'source': str(source), 'destination': str(out / source.name), 'subtitles': False, 'aac': False,
               'audio_changes': False, 'titles': [], 'package': True}
        # Capture printed text, give the run a fresh HOME so no settings leak in, and skip the dependency check; one with-statement holds all three patches.
        with patch('sys.stdout', new_callable=io.StringIO) as printed, \
                patch.dict(os.environ, {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                patch.object(worker, 'check_dependencies', return_value=True):
            # Run the packaging job in batch mode, as the queue does.
            worker.run_native_job(job, batch=True)
        # Return the output folder and everything the worker printed, so tests can look for 'Cover picture:' lines.
        return out, printed.getvalue()

    # Scenario: an MKV with a poster that is really a TIFF named .jpg. A failure means the poster was converted or refused instead of copied byte for byte.
    def test_an_mkv_beside_a_poster_that_is_really_a_tiff_is_packaged_and_the_poster_is_copied_as_it_is(self):
        # Make a small blue TIFF picture and read its bytes.
        tiff = pf.make('poster.tiff', '64x48', 'rgb(10,20,200)', folder=self.folder).read_bytes()
        # Package an MKV with that TIFF stored under the name poster.jpg.
        out, printed = self.package('.mkv', 'poster.jpg', tiff)
        # The packaged MKV itself must exist.
        self.assertTrue((out / 'Movie (2020).mkv').is_file())
        # The poster copy must equal the original bytes, proving no conversion happened.
        self.assertEqual((out / 'Movie (2020)-poster.jpg').read_bytes(), tiff)
        # Nothing may print a 'Cover picture:' line, because an MKV poster is not a cover.
        self.assertNotIn('Cover picture:', printed)

    # Scenario: a very large (6000x4000) PNG poster beside an MKV. A failure means a big poster is wrongly shrunk or reported as a cover conversion.
    def test_an_mkv_beside_a_big_png_poster_prints_no_cover_conversion_and_copies_it_as_it_is(self):
        # Make the large green PNG and read its bytes.
        big = pf.make('big.png', '6000x4000', 'rgb(10,200,20)', folder=self.folder).read_bytes()
        # Package an MKV with that poster.
        out, printed = self.package('.mkv', 'poster.png', big)
        # The poster must be copied unchanged.
        self.assertEqual((out / 'Movie (2020)-poster.png').read_bytes(), big)
        # No cover conversion message may appear for an MKV.
        self.assertNotIn('Cover picture:', printed)

    # Scenario: the same big PNG beside an MP4, where the poster IS used as a cover. A failure means the MKV exemption leaked into MP4 or the conversion message went missing.
    def test_an_mp4_beside_a_big_png_poster_still_converts_the_cover_and_says_so(self):
        # Make the large green PNG.
        big = pf.make('big.png', '6000x4000', 'rgb(10,200,20)', folder=self.folder).read_bytes()
        # Package an MP4 with that poster.
        out, printed = self.package('.mp4', 'poster.png', big)
        # The conversion message must be printed for an MP4.
        self.assertIn('Cover picture: Converted', printed)
        # The sidecar poster copy is still byte for byte the original.
        self.assertEqual((out / 'Movie (2020)-poster.png').read_bytes(), big)


# Tests that the Swift app passes the picture settings to the queue inspection worker. They protect the link between app and worker;
# a failure means queue checks would run with default picture rules.
class QueueInspectLaunch(unittest.TestCase):
    # Scenario: read the app's Swift source as text and look at the code that starts the '--queue-inspect' worker. A failure means the settings are no longer handed over.
    def test_the_queue_inspection_worker_receives_the_picture_settings(self):
        # Read the whole Swift app file as text; this test pins source text, so keep comments out of the pinned Swift snippets.
        text = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # Cut the text so it starts at the '--queue-inspect' launch.
        launch = text[text.index('"--queue-inspect"'):]
        # Cut again so only the launch code up to the environment assignment is left.
        launch = launch[:launch.index('worker.environment = environment')]
        # The launch code must mention pictureEnvironment, the variable that carries the picture settings.
        self.assertIn('pictureEnvironment', launch)
        # The enclosing Swift Task block (found by searching backwards for 'Task {') must read PictureSettings.environment.
        self.assertIn('PictureSettings.environment', text[text.rindex('Task {', 0, text.index('"--queue-inspect"')):])


# Tests for covers carried inside audio files (FLAC, OGG, M4A). They protect the rules that a cover which cannot be read is left out and listed,
# and that an M4A cover is converted only after approval. Failures mean exports fail or covers vanish silently.
@NEEDED
class AudioCovers(base.GeneratedFileTests):
    # Build the picture helper once for the class.
    @classmethod
    def setUpClass(cls):
        # Compile or find the helper.
        pf.helper()
        # Make one real GIF cover and keep its bytes, shared by tests that need a valid picture.
        cls.gif = pf.make('real.gif', '300x200', 'rgb(1,2,3)').read_bytes()

    # Helper: make an MKV with a sine-wave audio track and one attached picture, with the given MIME type and file name.
    def source(self, picture_bytes, mime, filename, codec='flac'):
        # Scratch file that holds the picture bytes so ffmpeg can attach them.
        picture = self.folder / 'attached.bin'
        # Save the (possibly broken) picture bytes.
        picture.write_bytes(picture_bytes)
        # FLAC inside MKV needs the '-strict -2' flag in this FFmpeg; other codecs need nothing extra.
        extra = ['-c:a', codec] + (['-strict', '-2'] if codec == 'flac' else [])
        # Build and return the MKV with the picture attached and tagged with its MIME type and file name.
        return self.make('album.mkv', '-f', 'lavfi', '-i', 'sine=d=2:r=48000', *extra, '-attach', picture,
                         '-metadata:s:t:0', f'mimetype={mime}', '-metadata:s:t:0', f'filename={filename}')

    # Helper: export the source to an audio file with the given extension; approve=False means no agreement to any loss.
    def export(self, source, extension, approve=True, lines=None):
        # Name the output after the extension, in the scratch folder.
        output = self.folder / f'album{extension}'
        # Delete any earlier output so a failed export cannot look like a pass.
        output.unlink(missing_ok=True)
        # Use a fresh message list unless the caller passed one to inspect afterwards.
        lines = [] if lines is None else lines
        # Use APPROVE or REFUSE as the approval state for the call; patch.dict restores the original afterwards.
        with patch.dict(worker.detail_approval, APPROVE if approve else REFUSE):
            # Run the real export; its messages are appended to the lines list.
            worker.export_audio(source, output, lines.append)
        # Return the output path.
        return output

    # Helper: list (codec name, picture bytes) for every attached-picture stream in a file.
    def pictures(self, path):
        # Probe the file, keep the streams flagged as attached pictures, and extract each picture's bytes.
        return [(s['codec_name'], worker.picture_bytes(path, s['index'])) for s in worker.probe(path)['streams']
                if s['disposition'].get('attached_pic')]

    # ---- 7. a carried cover that cannot be read is left out and listed; it does not stop the export
    # Scenario: a cover that is empty or cut short is left out of FLAC, OGG and M4A exports and listed, and the export still succeeds. A failure means a broken cover stops the job or is dropped silently.
    def test_an_unreadable_carried_cover_is_left_out_of_a_flac_ogg_or_m4a_export_and_listed(self):
        # Try each of the three target formats.
        for extension, codec in (('.flac', 'flac'), ('.ogg', 'flac'), ('.m4a', 'aac')):
            # subTest reports each format separately when one fails.
            with self.subTest(extension=extension):
                # Try two kinds of damage: a GIF header with no image data, and a real GIF cut off after 60 bytes.
                for kind, junk in (('empty frame', b'GIF89a' + bytes(30)), ('cut short', self.gif[:60])):
                    # Report each kind of damage separately.
                    with self.subTest(kind=kind):
                        # Build a source with the damaged cover; FLAC audio for FLAC and OGG, AAC audio for M4A.
                        source = self.source(junk, 'image/gif', 'cover.gif', codec)
                        # Sanity check: the source really has exactly one attached picture before the export.
                        self.assertEqual(len([s for s in worker.probe(source)['streams'] if s['disposition'].get('attached_pic')]), 1)
                        # Collect the worker messages here.
                        lines = []
                        # Export without approval; an unreadable cover must not need any.
                        output = self.export(source, extension, approve=False, lines=lines)
                        # The output must hold no picture, because the cover was left out.
                        self.assertEqual(self.pictures(output), [])
                        # Join the messages so one search can find the wording.
                        said = ' '.join(lines)
                        # The message must name track 2 and say it could not be read.
                        self.assertIn('the cover picture on track 2 (it could not be read)', said)
                        # It must not tell the user to 'choose it again', which would be wrong for a damaged cover.
                        self.assertNotIn('choose it again', said.lower())

    # Scenario: the pre-job lists (what will be left out, what will be converted) agree with what the job later does. A failure means the user is told one thing before the job and another during it.
    def test_the_lists_before_the_job_say_the_same(self):
        # Source with a cover cut short.
        source = self.source(self.gif[:60], 'image/gif', 'cover.gif', 'flac')
        # Ask ffprobe what the file holds.
        movie = worker.probe(source)
        # Ask what each target container would leave out.
        errors, left_out = worker.audio_format_choices(movie, source)
        # Check both containers that cannot take a broken cover.
        for container in ('FLAC', 'OGG'):
            # Both lists must name the unreadable cover.
            self.assertIn('the cover picture on track 2 (it could not be read)', left_out[container])
        # An unreadable cover is left out, not converted, so no conversion may be predicted for any container.
        self.assertEqual(worker.predicted_cover_conversions(source, {'FLAC': {}, 'OGG': {}, 'M4A': {}}), {})

    # Scenario: a good GIF cover must not be called unreadable. A failure means false warnings on healthy files.
    def test_a_readable_cover_is_not_listed_as_unreadable(self):
        # Make a valid GIF cover and read its bytes.
        gif = pf.make('c.gif', '200x100', folder=self.folder).read_bytes()
        # Source with that GIF as its cover and FLAC audio.
        source = self.source(gif, 'image/gif', 'cover.gif', 'flac')
        # Ask what FLAC would leave out; the first result (the errors) is ignored.
        _, left_out = worker.audio_format_choices(worker.probe(source), source)
        # No entry may say 'could not be read'.
        self.assertEqual([x for x in left_out['FLAC'] if 'could not be read' in x], [])

    # ---- 8. an M4A export with a GIF cover is converted after approval, never a raw FFmpeg error
    # Scenario: a GIF cover in an M4A export is converted to JPEG only after approval, and the prediction names the same item. A failure means a raw FFmpeg error or a silent change.
    def test_a_gif_cover_is_converted_for_m4a_after_approval_and_the_prediction_names_the_same_item(self):
        # Make a valid 300x200 GIF cover.
        gif = pf.make('c.gif', '300x200', folder=self.folder).read_bytes()
        # Source with the GIF and AAC audio.
        source = self.source(gif, 'image/gif', 'cover.gif', 'aac')
        # Ask what the M4A export would convert.
        predicted = worker.predicted_cover_conversions(source, {'M4A': {}})
        # The prediction must say GIF becomes JPEG and why: M4A files only hold JPEG, PNG and BMP covers.
        self.assertIn('converted from GIF to JPEG, because M4A files hold JPEG, PNG and BMP cover pictures', predicted['M4A'][0])
        # Without approval the export must stop with UnagreedLosses.
        with self.assertRaises(worker.UnagreedLosses) as caught:
            # Run the export that must be refused.
            self.export(source, '.m4a', approve=False)
        # The refusal text must contain the same item the prediction named.
        self.assertIn(predicted['M4A'][0].split(' (')[0], str(caught.exception))
        # A refused export must leave no output file behind.
        self.assertFalse((self.folder / 'album.m4a').exists())
        # Now export with approval.
        output = self.export(source, '.m4a')
        # Exactly one picture must come out (the one-element tuple unpacking fails otherwise).
        (codec, data), = self.pictures(output)
        # It must be JPEG data (starts with FF D8 FF) in an mjpeg stream.
        self.assertEqual((codec, data[:3]), ('mjpeg', b'\xff\xd8\xff'))

    # Scenario: PNG and JPEG covers are already allowed in M4A, so nothing is predicted and the bytes stay identical. A failure means needless re-encoding of a good cover.
    def test_a_png_and_a_jpeg_cover_stay_as_they_are_in_m4a(self):
        # Try both allowed file types.
        for name in ('c.png', 'c.jpg'):
            # Report each type separately.
            with self.subTest(name):
                # Make a 300x200 picture of that type.
                picture = pf.make(name, '300x200', folder=self.folder)
                # Choose the matching MIME type.
                mime = 'image/png' if name.endswith('png') else 'image/jpeg'
                # Source holding that cover with AAC audio.
                source = self.source(picture.read_bytes(), mime, 'cover' + picture.suffix, 'aac')
                # Nothing may be predicted for M4A.
                self.assertEqual(worker.predicted_cover_conversions(source, {'M4A': {}}), {})
                # Export with no approval, because none is needed.
                output = self.export(source, '.m4a', approve=False)
                # Pick the single picture out (codec name ignored).
                (_, data), = self.pictures(output)
                # It must be byte for byte the original.
                self.assertEqual(data, picture.read_bytes())

    # ---- 9. small items
    # Scenario: a too-large cover for OGG (over 1 MB) is described as 'an OGG file', with correct grammar. A failure means the wording regressed or the size limit is not reported.
    def test_an_ogg_cover_over_the_limit_says_an_ogg_file(self):
        # Path of a 1200x1200 random-noise PNG, which compresses badly and so stays over 1 MB.
        noise = self.folder / 'noise.png'
        # Run ImageMagick to create the noise picture.
        subprocess.run(['magick', '-size', '1200x1200', 'xc:gray50', '+noise', 'Random', str(noise)], check=True)
        # Source with the noise picture as its cover.
        source = self.source(noise.read_bytes(), 'image/png', 'cover.png', 'flac')
        # Ask what OGG would convert.
        predicted = worker.predicted_cover_conversions(source, {'OGG': {}})
        # The message must state the 1 MB limit with 'an OGG file'.
        self.assertIn('because an OGG file holds a cover picture of at most 1 MB', predicted['OGG'][0])
        # It must not contain the wrong 'a OGG'.
        self.assertNotIn('a OGG', predicted['OGG'][0])

    # Scenario: the picture type (front, back, media and so on) is kept when exporting to OGG. A failure means a back cover turns into a front cover.
    def test_an_ogg_cover_keeps_the_picture_type_the_source_gave_it(self):
        # Make a back-cover picture.
        picture = pf.make('back.jpg', '200x200', folder=self.folder)
        # Make a short FLAC tone.
        tone = self.make('tone.flac', '-f', 'lavfi', '-i', 'sine=d=2:r=48000', '-c:a', 'flac')
        # Make a FLAC with the picture attached as a cover and the comment 'Cover (back)'.
        flac = self.make('back.flac', '-i', tone, '-i', picture, '-map', '0', '-map', '1', '-c', 'copy', '-disposition:v',
                         'attached_pic', '-metadata:s:v', 'comment=Cover (back)')
        # Find the attached-picture stream of that FLAC.
        original = [s for s in worker.probe(flac)['streams'] if s['disposition'].get('attached_pic')][0]
        # The picture type of a 'Cover (back)' comment must be 4 (back cover in the FLAC picture list).
        self.assertEqual(audio_export.picture_type(original), 4)
        # Export to OGG without approval.
        output = self.export(flac, '.ogg', approve=False)
        # Find the picture stream of the output.
        written = [s for s in worker.probe(output)['streams'] if s['disposition'].get('attached_pic')][0]
        # The comment text must survive, which carries the type.
        self.assertEqual(written['tags'].get('comment'), 'Cover (back)')

    # Scenario: the FLAC picture block records its type number in its first four bytes, and the type is derived from the comment text. A failure means wrong type numbers in written files.
    def test_the_picture_block_names_its_type(self):
        # Build a block with the explicit type 6.
        block = audio_export.flac_picture_block(b'x', 1, 1, 'image/jpeg', 6)
        # The first four bytes, read as a big-endian number, must be 6.
        self.assertEqual(int.from_bytes(block[:4], 'big'), 6)
        # Without a type the default is 3 (front cover).
        self.assertEqual(int.from_bytes(audio_export.flac_picture_block(b'x', 1, 1, 'image/jpeg')[:4], 'big'), 3)
        # A media comment must map to type 6.
        self.assertEqual(audio_export.picture_type({'tags': {'comment': 'Media (e.g. label side of CD)'}}), 6)
        # No comment gives the default 3.
        self.assertEqual(audio_export.picture_type({'tags': {}}), 3)
        # An unrecognised comment also gives the default 3.
        self.assertEqual(audio_export.picture_type({'tags': {'comment': 'something else'}}), 3)


# Small, separate checks of the picture rules. A failure in any one is a real regression of that single rule.
class SmallItems(unittest.TestCase):
    # Scenario: the checksum the helper reports must match the file it wrote. A failure means a corrupt prepared picture is accepted.
    def test_the_size_the_helper_reports_must_match_the_file_it_wrote(self):
        # Make a scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the test ends, pass or fail.
        self.addCleanup(folder.cleanup)
        # Path of a small PNG.
        path = Path(folder.name) / 'p.png'
        # Write a valid 10x10 grey PNG.
        path.write_bytes(grey_png(10))

        # Fake picture helper: answers the three commands the rules code sends it.
        def helper(request):
            # The formats command lists readable formats.
            if request['command'] == 'formats':
                # Say that PNG and JPEG are readable and SVG is supported.
                return {'read': ['public.png', 'public.jpeg'], 'svg': True}
            # The inspect command describes the picture.
            if request['command'] == 'inspect':
                # Report a 10x10 single-frame PNG.
                return {'type': 'public.png', 'width': 10, 'height': 10, 'frames': 1}
            # Any other command is prepare: write a tiny JPEG to the output path.
            Path(request['out']).write_bytes(b'\xff\xd8\xff\xd9')
            # Reply with a checksum that is deliberately wrong (all zeros).
            return {'width': 10, 'height': 10, 'sha256': '0' * 64}
        # Swap the real helper call for the fake and clear the cache of known formats.
        with patch.object(rules, '_call', side_effect=helper), patch.object(rules, '_FORMATS', {}):
            # The wrong checksum must make prepare refuse.
            with self.assertRaises(rules.PictureRefused):
                # Ask for a chapter-sized picture.
                rules.prepare(path, 'chapter')

            # A second fake that reports the true checksum.
            def honest(request):
                # Start from the dishonest reply.
                reply = helper(request)
                # Only the prepare command carries a checksum.
                if request['command'] == 'prepare':
                    # hashlib computes SHA-256, a checksum of the bytes.
                    import hashlib
                    # Replace the zero checksum with the real one of the written file.
                    reply['sha256'] = hashlib.sha256(Path(request['out']).read_bytes()).hexdigest()
                # Return the corrected reply.
                return reply
            # With the honest helper, prepare must succeed.
            with patch.object(rules, '_call', side_effect=honest):
                # The prepared data must be exactly the bytes the helper wrote.
                self.assertEqual(rules.prepare(path, 'chapter')['data'], b'\xff\xd8\xff\xd9')

    # Scenario: a zero-byte file is called damaged, not of unknown kind. A failure means a confusing message for the user.
    def test_an_empty_file_is_a_damaged_picture_not_an_unknown_kind(self):
        # Make a scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it afterwards.
        self.addCleanup(folder.cleanup)
        # Path of an empty PNG file.
        path = Path(folder.name) / 'empty.png'
        # Write zero bytes.
        path.write_bytes(b'')
        # Try both ways of reading it: sniffing the type and reading the header.
        for call in (lambda: rules.sniff(path), lambda: rules.read_header(path)):
            # Each must raise PictureRefused.
            with self.assertRaises(rules.PictureRefused) as caught:
                # Run the call.
                call()
            # The message must be the shared DAMAGED text.
            self.assertEqual(str(caught.exception), rules.DAMAGED)

    # Skipped when ImageMagick is not installed because the test makes a real JPEG.
    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    # Scenario: bytes appended after a JPEG ends are removed from the cover, and a clean JPEG gives no warning. A failure means hidden data stays inside the cover.
    def test_bytes_after_the_end_of_a_jpeg_cover_are_not_kept(self):
        # Make a normal JPEG and read its bytes.
        jpeg = pf.make('c.jpg', '200x100').read_bytes()
        # Find where the JPEG data ends.
        end = rules.jpeg_end(jpeg)
        # For a clean JPEG the end must equal its length.
        self.assertEqual(end, len(jpeg))
        # Append 1000 bytes of marker text after the end and ask for the front cover.
        kept, lines = rules.front_cover(jpeg + b'HIDDEN-TRAILING-DATA' * 50)
        # The kept bytes must be the clean JPEG.
        self.assertEqual(kept, jpeg)
        # The user must be told that trailing bytes were not kept.
        self.assertIn('Bytes stored after the end of the picture were not kept.', lines)
        # A clean JPEG goes in again.
        clean, lines = rules.front_cover(jpeg)
        # It comes back unchanged.
        self.assertEqual(clean, jpeg)
        # And with no message.
        self.assertEqual(lines, [])

    # Skipped when ImageMagick is not installed because the test makes a real JPEG.
    @unittest.skipUnless(pf.MAGICK, 'ImageMagick is needed')
    # Scenario: the JPEG end is found by walking the file part by part, not by searching for the FF D9 marker, which can also occur inside the data. A failure means truncation in the wrong place.
    def test_the_end_is_found_by_reading_the_parts_not_by_searching_for_the_marker(self):
        # Make a noisy progressive JPEG, whose data contains many marker-like byte pairs.
        jpeg = pf.make('p.jpg', '300x300', 'rgb(200,30,30)', '+noise', 'Random', '-interlace', 'Plane').read_bytes()
        # Even with extra FF D9 pairs appended, the end must be the true length.
        self.assertEqual(rules.jpeg_end(jpeg + b'\xff\xd9\xff\xd9'), len(jpeg))
        # A JPEG with its final marker cut off has no end, so the result is None.
        self.assertIsNone(rules.jpeg_end(jpeg[:-2]))

    # Scenario: chapter pictures that cannot be read from the source are reported as not carried. A failure means they vanish silently.
    def test_chapter_pictures_that_cannot_be_read_from_the_source_are_reported_as_not_carried(self):
        # Collect the messages.
        lines = []
        # Make the MP4 reader raise ValueError, as a damaged file would.
        with patch.object(chapter_files, 'read_mp4', side_effect=ValueError('damaged')):
            # Ask the worker to carry the pictures; the paths do not exist because the reader is faked.
            worker._carry_chapter_pictures(Path('/nonexistent.m4a'), Path('/nonexistent-out.m4a'), lines.append, '/nonexistent')
        # Exactly one message is expected.
        self.assertEqual(len(lines), 1)
        # It must say the pictures could not be read.
        self.assertIn('could not be read', lines[0])
        # And that they were not carried.
        self.assertIn('not carried', lines[0])

    # Scenario: with more chapters than the prediction limit the check says it did not try every frame; with few chapters it does not say so. A failure means a misleading claim about the check.
    def test_the_check_says_when_it_does_not_try_every_frame(self):
        # One more chapter than the limit.
        count = chapter_files.PREDICT_LIMIT + 1
        # Build a chapter document with that many chapters one second apart (times are in nanoseconds).
        document = {'editions': [{'uid': 1, 'names': [], 'extra': [], 'chapters': [
            {'start': n * 1_000_000_000, 'names': [{'name': f'C{n}', 'language': 'eng'}], 'children': [], 'extra': [],
             'enabled': True, 'hidden': False, 'uid': n + 1, 'end': None} for n in range(count)]}]}
        # A job asking for automatic chapter pictures from a video.
        job = {'automaticPictures': True, 'source': '/nonexistent.mp4', 'pictureFolder': ''}
        # Pretend automatic pictures are available (empty text means no reason against).
        with patch('chapter_pictures.automatic_unavailable', return_value=''):
            # Run the picture checks and keep the notes.
            _, notes = chapter_files._picture_checks(job, document, 'mp4', {'hasVideo': True}, [], [], None)
        # Some note must carry the limit warning.
        self.assertTrue(any('does not try every frame' in note for note in notes), notes)
        # A document with only the first three chapters.
        fewer = {'editions': [{**document['editions'][0], 'chapters': document['editions'][0]['chapters'][:3]}]}
        # Pretend availability again and replace the real frame prediction with an empty result.
        with patch('chapter_pictures.automatic_unavailable', return_value=''), \
                patch.object(chapter_files, '_predict_automatic', return_value=[]):
            # Run the checks on the short document.
            _, notes = chapter_files._picture_checks(job, fewer, 'mp4', {'hasVideo': True}, [], [], None)
        # No note may carry the limit warning.
        self.assertFalse(any('does not try every frame' in note for note in notes), notes)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the TestCase classes above.
    unittest.main()
